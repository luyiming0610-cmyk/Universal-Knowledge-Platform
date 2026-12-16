#!/usr/bin/env python3
"""Read-only repeatability diagnostics for existing UKP MIRACL Chroma indexes.

This script does not build, update, delete, or migrate an index. It runs the
production core.retriever.retrieve() vector path against existing index-a/index-b,
captures DocIDs and raw Chroma distances, and fingerprints vector_db before/after.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
KB_NAME = "miracl_zh_v12"
TOP_K = 100


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def json_safe(value: Any) -> Any:
    """Convert Chroma configuration objects into deterministic JSON-safe data."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]

    # Pydantic configuration models used by some Chroma versions.
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            return json_safe(model_dump())
        except Exception:
            pass

    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        try:
            return json_safe(to_dict())
        except Exception:
            pass

    # Embedding functions and other runtime objects are not configuration
    # primitives. Record their stable type instead of serializing the object.
    cls = type(value)
    return {
        "__runtime_object__": f"{cls.__module__}.{cls.__qualname__}",
        "serialized": False,
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(
        json.dumps(json_safe(value), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(temp, path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fingerprint_tree(root: Path) -> dict[str, Any]:
    if not root.is_dir():
        raise FileNotFoundError(f"Index directory does not exist: {root}")
    entries: list[dict[str, Any]] = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root).as_posix()
        entries.append({
            "path": relative,
            "size_bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    digest = hashlib.sha256()
    for entry in entries:
        digest.update(entry["path"].encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(entry["size_bytes"]).encode("ascii"))
        digest.update(b"\0")
        digest.update(entry["sha256"].encode("ascii"))
        digest.update(b"\n")
    return {
        "root_label": "vector_db",
        "file_count": len(entries),
        "total_bytes": sum(item["size_bytes"] for item in entries),
        "tree_sha256": digest.hexdigest(),
        "files": entries,
    }


def package_version(distribution: str) -> str | None:
    try:
        return metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return None


def worker_main(args: argparse.Namespace) -> None:
    index_dir = Path(args.index_dir).expanduser().resolve()
    queries_path = Path(args.queries_file).expanduser().resolve()
    output_path = Path(args.output).expanduser().resolve()

    marker_path = index_dir / "INDEX_READY.json"
    if not marker_path.is_file():
        raise FileNotFoundError(f"Missing index marker: {marker_path}")
    marker = read_json(marker_path)
    embedding_model = str(marker["embedding_model_path"])
    if not Path(embedding_model).exists():
        raise FileNotFoundError(f"Pinned embedding model is unavailable: {embedding_model}")

    # Set all data/model paths before importing UKP modules.
    os.environ["UKP_DATA_DIR"] = str(index_dir)
    os.environ["EMBEDDING_MODEL"] = embedding_model
    os.environ["UKP_RETRIEVAL_LOG_RAW_QUERY"] = "false"
    os.environ["UKP_RETRIEVAL_LOG_RETENTION_DAYS"] = "3650"
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

    import chromadb
    from config import DATA_DIR, VECTOR_DB_DIR, settings
    from core.retriever import retrieve
    from core.vector_store import collection_name_for, get_vector_store

    if DATA_DIR.resolve() != index_dir:
        raise RuntimeError(
            f"UKP_DATA_DIR mismatch: expected {index_dir}, got {DATA_DIR.resolve()}"
        )
    expected_vector_dir = index_dir / "vector_db"
    if VECTOR_DB_DIR.resolve() != expected_vector_dir.resolve():
        raise RuntimeError(
            f"Vector DB path mismatch: expected {expected_vector_dir}, got {VECTOR_DB_DIR}"
        )

    # Refuse to let the LangChain adapter create a missing collection.
    # First prove that the exact persistent collection already exists.
    collection_name = collection_name_for(KB_NAME)
    check_client = chromadb.PersistentClient(path=str(VECTOR_DB_DIR))
    try:
        checked_collection = check_client.get_collection(name=collection_name)
    except Exception as exc:
        raise RuntimeError(
            f"Expected existing collection is missing: {collection_name}"
        ) from exc
    checked_count = int(checked_collection.count())
    checked_metadata = checked_collection.metadata or {}
    if checked_count != int(marker["indexed_count"]):
        raise RuntimeError(
            f"Existing collection count mismatch: marker={marker['indexed_count']}, "
            f"actual={checked_count}; refusing to continue"
        )
    del checked_collection
    del check_client

    store = get_vector_store(KB_NAME)
    collection = store._collection
    collection_metadata = collection.metadata or {}
    collection_count = int(collection.count())

    if collection_count != int(marker["indexed_count"]):
        raise RuntimeError(
            f"Collection count mismatch: marker={marker['indexed_count']}, "
            f"actual={collection_count}"
        )
    metadata_match = marker.get("hnsw_metadata") == collection_metadata
    precheck_metadata_match = marker.get("hnsw_metadata") == checked_metadata

    queries = read_json(queries_path)
    if not isinstance(queries, list) or not queries:
        raise ValueError(f"Pilot query file is empty or invalid: {queries_path}")

    fingerprint_before = fingerprint_tree(VECTOR_DB_DIR)
    per_query: dict[str, dict[str, Any]] = {}
    started = time.perf_counter()

    for repeat_number in range(1, args.repeats + 1):
        for query in queries:
            query_id = str(query["query_id"])
            question = str(query["query"]).strip()
            if not question:
                raise ValueError(f"Empty query text for {query_id}")

            results = retrieve(
                question=question,
                knowledge_base=KB_NAME,
                top_k=TOP_K,
                mode="vector",
                rerank_enabled=False,
                candidate_count=TOP_K,
            )

            ranked: list[dict[str, Any]] = []
            for rank, item in enumerate(results, start=1):
                docid = (item.get("metadata") or {}).get("chunk_id")
                distance = item.get("distance")
                if docid is None:
                    raise ValueError(
                        f"Production retriever result has no metadata.chunk_id: {query_id}"
                    )
                if distance is None:
                    raise ValueError(
                        f"Production retriever result has no raw distance: {query_id}/{docid}"
                    )
                ranked.append({
                    "rank": rank,
                    "docid": str(docid),
                    "distance": float(distance),
                })

            if len(ranked) != TOP_K:
                raise RuntimeError(
                    f"{query_id} returned {len(ranked)} results; expected {TOP_K}"
                )

            entry = per_query.setdefault(query_id, {
                "query_id": query_id,
                "query": question,
                "repeats": [],
            })
            entry["repeats"].append({
                "repeat": repeat_number,
                "results": ranked,
            })
        print(
            f"[{args.label}] repeat {repeat_number}/{args.repeats} complete",
            flush=True,
        )

    fingerprint_after = fingerprint_tree(VECTOR_DB_DIR)

    intra_summary: dict[str, Any] = {}
    for query_id, entry in per_query.items():
        baseline = entry["repeats"][0]["results"]
        baseline_ids = [row["docid"] for row in baseline]
        baseline_distances = [row["distance"] for row in baseline]
        ranking_repeat_flags = []
        distance_repeat_flags = []
        max_abs_distance_delta = 0.0

        for repeat in entry["repeats"][1:]:
            current = repeat["results"]
            current_ids = [row["docid"] for row in current]
            current_distances = [row["distance"] for row in current]
            ranking_repeat_flags.append(current_ids == baseline_ids)
            distance_equal = (
                current_ids == baseline_ids
                and current_distances == baseline_distances
            )
            distance_repeat_flags.append(distance_equal)
            if current_ids == baseline_ids:
                deltas = [
                    abs(left - right)
                    for left, right in zip(baseline_distances, current_distances)
                ]
                if deltas:
                    max_abs_distance_delta = max(max_abs_distance_delta, max(deltas))

        intra_summary[query_id] = {
            "ranking_identical_across_repeats": all(ranking_repeat_flags),
            "distance_and_ranking_exactly_identical_across_repeats": all(
                distance_repeat_flags
            ),
            "ranking_repeat_checks": ranking_repeat_flags,
            "distance_repeat_checks": distance_repeat_flags,
            "max_abs_distance_delta_when_ranking_matches": max_abs_distance_delta,
            "common_prefix_length_by_repeat": [
                common_prefix_length(
                    baseline_ids,
                    [row["docid"] for row in repeat["results"]],
                )
                for repeat in entry["repeats"][1:]
            ],
        }

    report = {
        "schema_version": 1,
        "label": args.label,
        "created_at_utc": utc_now(),
        "index_dir": str(index_dir),
        "vector_db_dir": str(VECTOR_DB_DIR.resolve()),
        "knowledge_base": KB_NAME,
        "collection_name": collection_name,
        "collection_count": collection_count,
        "collection_metadata": collection_metadata,
        "collection_configuration": json_safe(getattr(collection, "configuration", None)),
        "marker_hnsw_metadata": marker.get("hnsw_metadata"),
        "marker_collection_metadata_exact_match": metadata_match,
        "precheck_collection_metadata_exact_match": precheck_metadata_match,
        "pool_docids_sha256": marker.get("pool_docids_sha256"),
        "embedding_model_path": embedding_model,
        "settings_embedding_model": str(settings.embedding_model),
        "top_k": TOP_K,
        "query_count": len(queries),
        "repeats_per_query": args.repeats,
        "retrieval_path": "core.retriever.retrieve(mode='vector', rerank_enabled=False)",
        "distance_source": "production retrieve() result['distance'] from Chroma similarity_search_with_score",
        "runtime": {
            "python": sys.version,
            "platform": platform.platform(),
            "chromadb": package_version("chromadb"),
            "chroma_hnswlib": package_version("chroma-hnswlib"),
            "hnswlib": package_version("hnswlib"),
            "langchain_chroma": package_version("langchain-chroma"),
        },
        "fingerprint_before_queries": fingerprint_before,
        "fingerprint_after_queries": fingerprint_after,
        "vector_db_unchanged_during_queries": (
            fingerprint_before["tree_sha256"] == fingerprint_after["tree_sha256"]
        ),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "intra_index_summary": intra_summary,
        "queries": list(per_query.values()),
    }
    write_json(output_path, report)

    stable_rankings = sum(
        bool(item["ranking_identical_across_repeats"])
        for item in intra_summary.values()
    )
    stable_distances = sum(
        bool(item["distance_and_ranking_exactly_identical_across_repeats"])
        for item in intra_summary.values()
    )
    print(
        f"[{args.label}] ranking stable: {stable_rankings}/{len(queries)}; "
        f"ranking+distance exact: {stable_distances}/{len(queries)}",
        flush=True,
    )
    print(
        f"[{args.label}] vector_db unchanged: "
        f"{report['vector_db_unchanged_during_queries']}",
        flush=True,
    )
    print(f"[{args.label}] output: {output_path}", flush=True)


def common_prefix_length(left: list[str], right: list[str]) -> int:
    count = 0
    for a, b in zip(left, right):
        if a != b:
            break
        count += 1
    return count


def compare_indexes(index_a: dict[str, Any], index_b: dict[str, Any]) -> dict[str, Any]:
    by_a = {item["query_id"]: item for item in index_a["queries"]}
    by_b = {item["query_id"]: item for item in index_b["queries"]}
    if set(by_a) != set(by_b):
        raise ValueError("Index A and B diagnostic query IDs differ")

    comparisons = []
    for query_id in sorted(by_a):
        a_rows = by_a[query_id]["repeats"][0]["results"]
        b_rows = by_b[query_id]["repeats"][0]["results"]
        a_ids = [row["docid"] for row in a_rows]
        b_ids = [row["docid"] for row in b_rows]
        a_distance = {row["docid"]: row["distance"] for row in a_rows}
        b_distance = {row["docid"]: row["distance"] for row in b_rows}
        common_ids = set(a_distance) & set(b_distance)
        distance_deltas = [
            abs(a_distance[docid] - b_distance[docid])
            for docid in common_ids
        ]
        comparisons.append({
            "query_id": query_id,
            "top100_identical": a_ids == b_ids,
            "same_rank_positions": sum(a == b for a, b in zip(a_ids, b_ids)),
            "common_prefix_length": common_prefix_length(a_ids, b_ids),
            "top100_overlap_count": len(common_ids),
            "top100_overlap_ratio": len(common_ids) / TOP_K,
            "common_docids_distance_exact_match_count": sum(
                a_distance[docid] == b_distance[docid] for docid in common_ids
            ),
            "common_docids_distance_comparison_count": len(common_ids),
            "max_abs_distance_delta_for_common_docids": (
                max(distance_deltas) if distance_deltas else None
            ),
            "mean_abs_distance_delta_for_common_docids": (
                sum(distance_deltas) / len(distance_deltas) if distance_deltas else None
            ),
            "first_divergence_rank": (
                next(
                    (rank for rank, (a, b) in enumerate(zip(a_ids, b_ids), 1) if a != b),
                    None,
                )
                if a_ids != b_ids else None
            ),
            "index_a_top100": a_rows,
            "index_b_top100": b_rows,
        })

    return {
        "created_at_utc": utc_now(),
        "index_a_label": index_a["label"],
        "index_b_label": index_b["label"],
        "query_count": len(comparisons),
        "top100_identical_query_count": sum(item["top100_identical"] for item in comparisons),
        "mean_top100_overlap_ratio": (
            sum(item["top100_overlap_ratio"] for item in comparisons) / len(comparisons)
        ),
        "minimum_common_prefix_length": min(
            item["common_prefix_length"] for item in comparisons
        ),
        "comparisons": comparisons,
    }


def build_markdown_report(
    index_a: dict[str, Any],
    index_b: dict[str, Any],
    cross: dict[str, Any],
) -> str:
    lines = [
        "# UKP MIRACL-zh index repeatability diagnostics",
        "",
        f"- Created: `{utc_now()}`",
        f"- Query count: `{cross['query_count']}`",
        f"- Repeats per query per index: `{index_a['repeats_per_query']}`",
        f"- Retrieval path: `{index_a['retrieval_path']}`",
        f"- Index A vector DB unchanged during queries: `{index_a['vector_db_unchanged_during_queries']}`",
        f"- Index B vector DB unchanged during queries: `{index_b['vector_db_unchanged_during_queries']}`",
        "",
        "## Intra-index repeatability",
        "",
        "| Index | Exact ranking stable | Exact ranking + distance stable |",
        "|---|---:|---:|",
    ]
    for label, report in (("A", index_a), ("B", index_b)):
        summary = report["intra_index_summary"]
        stable_rank = sum(
            item["ranking_identical_across_repeats"] for item in summary.values()
        )
        stable_distance = sum(
            item["distance_and_ranking_exactly_identical_across_repeats"]
            for item in summary.values()
        )
        lines.append(
            f"| {label} | {stable_rank}/{len(summary)} | {stable_distance}/{len(summary)} |"
        )

    lines.extend([
        "",
        "## Cross-index comparison (first repeat)",
        "",
        f"- Identical top-100 rankings: `{cross['top100_identical_query_count']}/{cross['query_count']}`",
        f"- Mean top-100 overlap: `{cross['mean_top100_overlap_ratio']:.4f}`",
        f"- Minimum common-prefix length: `{cross['minimum_common_prefix_length']}`",
        "",
        "| Query ID | Same top-100 | Same-rank positions | Common prefix | Top-100 overlap | First divergence |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for item in cross["comparisons"]:
        lines.append(
            f"| {item['query_id']} | {item['top100_identical']} | "
            f"{item['same_rank_positions']}/100 | {item['common_prefix_length']} | "
            f"{item['top100_overlap_count']}/100 | {item['first_divergence_rank']} |"
        )

    lines.extend([
        "",
        "## Interpretation",
        "",
        "- Intra-index checks compare repeated production vector queries against the same already-built persistent index.",
        "- Cross-index checks compare the first repeated query result from independently built Index A and Index B.",
        "- Distance values are the raw values returned by the production retriever's Chroma `similarity_search_with_score` path; lower values are closer for the configured cosine distance.",
        "- This diagnostic does not rebuild or modify the indexes intentionally. Fingerprint equality before/after is checked to detect persistent-file changes.",
        "- A cross-index mismatch does not by itself prove a `search_ef` problem. Interpret it together with repeatability, distance deltas, actual collection metadata, and runtime versions.",
        "- This is a diagnostic artifact, not a benchmark result and not permission to start the 1,200-case experiment.",
        "",
    ])
    return "\n".join(lines)


def parent_main(args: argparse.Namespace) -> None:
    derived_root = Path(args.derived_root).expanduser().resolve()
    run_dir = derived_root / "runs" / "miracl-zh-v1.2-240x5"
    queries_path = run_dir / "pilot-queries.json"
    diagnostics_dir = derived_root / "diagnostics"
    diagnostics_dir.mkdir(parents=True, exist_ok=True)

    if not queries_path.is_file():
        raise FileNotFoundError(
            f"Missing pilot query file from the prior benchmark preparation: {queries_path}"
        )

    markers = {}
    for label in ("A", "B"):
        index_dir = derived_root / f"index-{label.lower()}"
        marker_path = index_dir / "INDEX_READY.json"
        if not marker_path.is_file():
            raise FileNotFoundError(f"Missing existing Index {label}: {marker_path}")
        markers[label] = read_json(marker_path)

    for key in ("pool_docids_sha256", "indexed_count", "embedding_model_path", "hnsw_metadata"):
        if markers["A"].get(key) != markers["B"].get(key):
            raise RuntimeError(f"Index A/B marker mismatch for {key}")

    for label in ("A", "B"):
        index_dir = derived_root / f"index-{label.lower()}"
        output_path = diagnostics_dir / f"index-{label.lower()}-repeatability.json"
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--worker",
            "--label",
            label,
            "--index-dir",
            str(index_dir),
            "--queries-file",
            str(queries_path),
            "--output",
            str(output_path),
            "--repeats",
            str(args.repeats),
        ]
        env = os.environ.copy()
        existing_pythonpath = env.get("PYTHONPATH")
        env["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT), existing_pythonpath) if part
        )
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
        env["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
        print("+ " + subprocess.list2cmdline(command), flush=True)
        completed = subprocess.run(command, cwd=ROOT, env=env)
        if completed.returncode != 0:
            raise RuntimeError(
                f"Index {label} diagnostic worker failed: exit {completed.returncode}"
            )

    index_a = read_json(diagnostics_dir / "index-a-repeatability.json")
    index_b = read_json(diagnostics_dir / "index-b-repeatability.json")
    cross = compare_indexes(index_a, index_b)

    fingerprints = {
        "created_at_utc": utc_now(),
        "index_a": {
            "before": index_a["fingerprint_before_queries"],
            "after": index_a["fingerprint_after_queries"],
            "unchanged_during_queries": index_a["vector_db_unchanged_during_queries"],
        },
        "index_b": {
            "before": index_b["fingerprint_before_queries"],
            "after": index_b["fingerprint_after_queries"],
            "unchanged_during_queries": index_b["vector_db_unchanged_during_queries"],
        },
    }
    write_json(diagnostics_dir / "index-fingerprints.json", fingerprints)
    write_json(diagnostics_dir / "distance-comparison.json", cross)
    report = build_markdown_report(index_a, index_b, cross)
    (diagnostics_dir / "stability-report.md").write_text(
        report, encoding="utf-8", newline="\n"
    )

    print("\n===== DIAGNOSTICS COMPLETE =====")
    print(f"Index A output: {diagnostics_dir / 'index-a-repeatability.json'}")
    print(f"Index B output: {diagnostics_dir / 'index-b-repeatability.json'}")
    print(f"Distance comparison: {diagnostics_dir / 'distance-comparison.json'}")
    print(f"Fingerprints: {diagnostics_dir / 'index-fingerprints.json'}")
    print(f"Report: {diagnostics_dir / 'stability-report.md'}")
    print(
        "Cross-index identical top-100: "
        f"{cross['top100_identical_query_count']}/{cross['query_count']}"
    )
    print(
        "Mean cross-index top-100 overlap: "
        f"{cross['mean_top100_overlap_ratio']:.4f}"
    )
    print("No index rebuild, migration, or production retriever modification was requested.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--derived-root", default=r"D:\UKP-MIRACL-External")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--label", choices=("A", "B"))
    parser.add_argument("--index-dir")
    parser.add_argument("--queries-file")
    parser.add_argument("--output")
    args = parser.parse_args()

    if args.repeats < 2 or args.repeats > 10:
        parser.error("--repeats must be between 2 and 10")
    if args.worker:
        if not all((args.label, args.index_dir, args.queries_file, args.output)):
            parser.error("worker mode requires --label, --index-dir, --queries-file, and --output")
        worker_main(args)
    else:
        parent_main(args)


if __name__ == "__main__":
    main()
