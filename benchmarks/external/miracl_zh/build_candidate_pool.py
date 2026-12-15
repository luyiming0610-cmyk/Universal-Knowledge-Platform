#!/usr/bin/env python3
"""Build the frozen MIRACL-zh closed-pool candidate set without storing passages in Git.

The first pass streams the ten gzip JSONL shards, validates docids and row counts,
detects duplicate docids with a disk-backed SQLite table, and keeps only the
40,000 smallest SHA-256 sample keys in a fixed-size heap. The second pass exports
only selected passage records to a local-only JSONL file, sorted by docid.
"""

from __future__ import annotations

import argparse
from contextlib import closing
import gzip
import hashlib
import heapq
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Iterable

ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = Path(__file__).resolve().parent
SOURCE_LOCK_PATH = DATASET_DIR / "source-lock.json"
DATASET_MANIFEST_PATH = DATASET_DIR / "dataset-manifest.json"
POOL_DOCIDS_PATH = DATASET_DIR / "pool-docids.txt"
POOL_MANIFEST_PATH = DATASET_DIR / "pool-manifest.json"

SAMPLE_SEED = "ukp-v1.2-miracl-zh-random-pool-v1"
SAMPLE_SIZE = 40_000
BATCH_SIZE = 10_000
CHROMA_HNSW_METADATA = {
    "hnsw:space": "cosine",
    "hnsw:construction_ef": 400,
    "hnsw:search_ef": 400,
    "hnsw:M": 32,
}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="wb", prefix=path.name + ".", suffix=".tmp", dir=path.parent, delete=False
    ) as stream:
        temp_path = Path(stream.name)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp_path, path)


def sample_digest(docid: str, seed: str = SAMPLE_SEED) -> bytes:
    return hashlib.sha256(docid.encode("utf-8") + b"\0" + seed.encode("utf-8")).digest()


def _heap_entry(docid: str, seed: str) -> tuple[int, bytes, str]:
    score = int.from_bytes(sample_digest(docid, seed), "big")
    inverted_docid = bytes(255 - value for value in docid.encode("utf-8")) + b"\xff"
    # Min-heap root represents the largest (score, docid) pair currently retained.
    return -score, inverted_docid, docid


def offer_smallest_hash(heap: list, docid: str, seed: str, limit: int) -> None:
    if limit < 1:
        raise ValueError("sample size must be positive")
    entry = _heap_entry(docid, seed)
    if len(heap) < limit:
        heapq.heappush(heap, entry)
        return
    largest_pair = (-heap[0][0], heap[0][2])
    score = -entry[0]
    if (score, docid) < largest_pair:
        heapq.heapreplace(heap, entry)


def select_smallest_hash_sample(
    docids: Iterable[str], seed: str = SAMPLE_SEED, limit: int = SAMPLE_SIZE
) -> list[str]:
    heap: list[tuple[int, bytes, str]] = []
    seen: set[str] = set()
    for docid in docids:
        if not isinstance(docid, str) or not docid:
            raise ValueError("docid must be a non-empty string")
        if docid in seen:
            continue
        seen.add(docid)
        offer_smallest_hash(heap, docid, seed, limit)
    return sorted(entry[2] for entry in heap)


def union_pool_docids(sample_docids: Iterable[str], judged_docids: Iterable[str]) -> list[str]:
    return sorted(set(sample_docids) | set(judged_docids))


def verify_locked_file(entry: dict, path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(path)
    actual_size = path.stat().st_size
    if actual_size != entry["size_bytes"]:
        raise ValueError(
            f"Locked file size mismatch for {entry['repo_id']}:{entry['path']}: "
            f"expected {entry['size_bytes']}, got {actual_size}"
        )
    actual_hash = sha256_file(path)
    if actual_hash != entry["sha256"]:
        raise ValueError(
            f"Locked file SHA-256 mismatch for {entry['repo_id']}:{entry['path']}"
        )


def download_locked_inputs(source_lock: dict, cache_dir: Path, offline: bool) -> dict:
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise RuntimeError("huggingface-hub is required; install the locked project environment") from exc

    resolved: dict[tuple[str, str], Path] = {}
    required_kinds = {"qrels_tsv", "corpus_jsonl_gzip"}
    entries = [entry for entry in source_lock["files"] if entry["kind"] in required_kinds]
    if not entries:
        raise ValueError("source-lock.json contains no qrels or corpus inputs")

    for entry in entries:
        local_path = Path(
            hf_hub_download(
                repo_id=entry["repo_id"],
                filename=entry["path"],
                repo_type="dataset",
                revision=entry["revision"],
                cache_dir=str(cache_dir),
                local_files_only=offline,
            )
        )
        verify_locked_file(entry, local_path)
        resolved[(entry["repo_id"], entry["path"])] = local_path
        print(f"LOCKED INPUT VERIFIED: {entry['repo_id']}:{entry['path']}", flush=True)
    return resolved


def load_judged_docids(source_lock: dict, files: dict) -> tuple[set[str], int]:
    judged: set[str] = set()
    total_rows = 0
    for entry in source_lock["files"]:
        if entry["kind"] != "qrels_tsv":
            continue
        path = files[(entry["repo_id"], entry["path"])]
        rows = 0
        with path.open("r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                parts = line.rstrip("\r\n").split("\t")
                if len(parts) != 4 or parts[1] != "Q0":
                    raise ValueError(f"Invalid qrels row: {path.name}:{line_number}")
                if not parts[0] or not parts[2]:
                    raise ValueError(f"Empty query/docid in qrels: {path.name}:{line_number}")
                try:
                    int(parts[3])
                except ValueError as exc:
                    raise ValueError(f"Invalid qrels relevance: {path.name}:{line_number}") from exc
                judged.add(parts[2])
                rows += 1
        if rows != entry["row_count"]:
            raise ValueError(
                f"Qrels row count mismatch for {path.name}: expected {entry['row_count']}, got {rows}"
            )
        total_rows += rows

    return judged, total_rows


def iter_corpus_rows(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL row: {path.name}:{line_number}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"Corpus row must be an object: {path.name}:{line_number}")
            docid = row.get("docid")
            title = row.get("title", "")
            text = row.get("text")
            if not isinstance(docid, str) or not docid.strip():
                raise ValueError(f"Missing/invalid docid: {path.name}:{line_number}")
            if not isinstance(title, str) or not isinstance(text, str):
                raise ValueError(f"Invalid title/text fields: {path.name}:{line_number}")
            yield row


def _flush_seen_batch(connection: sqlite3.Connection, batch: list[str]) -> int:
    if not batch:
        return 0
    before = connection.total_changes
    connection.executemany(
        "INSERT OR IGNORE INTO seen_docids(docid) VALUES (?)",
        ((docid,) for docid in batch),
    )
    inserted = connection.total_changes - before
    return len(batch) - inserted


def scan_corpus_for_sample(
    shard_paths: list[Path],
    judged_docids: set[str],
    sample_size: int,
    seed: str,
    sqlite_path: Path,
    expected_rows: list[int] | None = None,
    expected_total: int | None = None,
) -> tuple[list[str], dict]:
    if sample_size < 1:
        raise ValueError("sample_size must be positive")
    if expected_rows is not None and len(expected_rows) != len(shard_paths):
        raise ValueError("expected_rows must align with shard_paths")

    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    if sqlite_path.exists():
        sqlite_path.unlink()

    heap: list[tuple[int, bytes, str]] = []
    qrels_missing = set(judged_docids)
    total_rows = 0
    duplicate_rows = 0
    shard_stats = []

    with closing(sqlite3.connect(str(sqlite_path))) as connection:
        connection.execute("PRAGMA journal_mode=OFF")
        connection.execute("PRAGMA synchronous=OFF")
        connection.execute("PRAGMA temp_store=FILE")
        connection.execute("PRAGMA cache_size=-8192")
        connection.execute(
            "CREATE TABLE seen_docids (docid TEXT PRIMARY KEY) WITHOUT ROWID"
        )

        for index, shard_path in enumerate(shard_paths):
            print(
                f"PASS 1/2 — scanning shard {index + 1}/{len(shard_paths)}: {shard_path.name}",
                flush=True,
            )
            shard_rows = 0
            batch: list[str] = []
            for row in iter_corpus_rows(shard_path):
                docid = row["docid"]
                shard_rows += 1
                total_rows += 1
                qrels_missing.discard(docid)
                offer_smallest_hash(heap, docid, seed, sample_size)
                batch.append(docid)
                if len(batch) >= BATCH_SIZE:
                    duplicate_rows += _flush_seen_batch(connection, batch)
                    batch.clear()
            duplicate_rows += _flush_seen_batch(connection, batch)
            connection.commit()

            if expected_rows is not None and shard_rows != expected_rows[index]:
                raise ValueError(
                    f"Corpus row count mismatch for {shard_path.name}: "
                    f"expected {expected_rows[index]}, got {shard_rows}"
                )
            shard_stats.append({"file": shard_path.name, "rows": shard_rows})

        unique_rows = connection.execute(
            "SELECT COUNT(*) FROM seen_docids"
        ).fetchone()[0]

    if expected_total is not None and total_rows != expected_total:
        raise ValueError(f"Corpus total row count mismatch: expected {expected_total}, got {total_rows}")
    if duplicate_rows:
        raise ValueError(
            f"Duplicate corpus docids detected: {duplicate_rows} repeated rows; "
            "pool generation stopped"
        )
    if qrels_missing:
        examples = sorted(qrels_missing)[:10]
        raise ValueError(
            f"{len(qrels_missing)} judged docids are absent from the corpus; examples: {examples}"
        )
    if len(heap) != sample_size:
        raise ValueError(
            f"Could only select {len(heap)} unique sample docids; expected {sample_size}"
        )
    if unique_rows != total_rows:
        raise ValueError(
            f"Corpus uniqueness invariant failed: {unique_rows} unique / {total_rows} rows"
        )

    sample_docids = sorted(entry[2] for entry in heap)
    stats = {
        "rows_scanned": total_rows,
        "unique_docids": unique_rows,
        "duplicate_rows": duplicate_rows,
        "shards": shard_stats,
    }
    return sample_docids, stats


def export_pool_passages(
    shard_paths: list[Path],
    pool_docids: list[str],
    sqlite_path: Path,
    output_path: Path,
) -> tuple[int, str]:
    """Second pass: collect only pool passages in SQLite, then export sorted JSONL."""
    wanted = set(pool_docids)
    if len(wanted) != len(pool_docids):
        raise ValueError("pool_docids contains duplicates")

    with closing(sqlite3.connect(str(sqlite_path))) as connection:
        connection.execute(
            "CREATE TABLE pool_passages (docid TEXT PRIMARY KEY, title TEXT NOT NULL, "
            "text TEXT NOT NULL) WITHOUT ROWID"
        )
        for index, shard_path in enumerate(shard_paths):
            print(
                f"PASS 2/2 — extracting pool passages from shard {index + 1}/{len(shard_paths)}: "
                f"{shard_path.name}",
                flush=True,
            )
            batch = []
            for row in iter_corpus_rows(shard_path):
                docid = row["docid"]
                if docid in wanted:
                    batch.append((docid, row.get("title", ""), row["text"]))
                    wanted.remove(docid)
                    if len(batch) >= 2_000:
                        connection.executemany(
                            "INSERT INTO pool_passages(docid,title,text) VALUES (?,?,?)", batch
                        )
                        connection.commit()
                        batch.clear()
            if batch:
                connection.executemany(
                    "INSERT INTO pool_passages(docid,title,text) VALUES (?,?,?)", batch
                )
                connection.commit()

        if wanted:
            raise ValueError(
                f"{len(wanted)} candidate docids were not exported; examples: {sorted(wanted)[:10]}"
            )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = output_path.with_name(output_path.name + ".tmp")
        count = 0
        with temp_path.open("w", encoding="utf-8", newline="\n") as stream:
            cursor = connection.execute(
                "SELECT docid,title,text FROM pool_passages ORDER BY docid"
            )
            for docid, title, text in cursor:
                stream.write(
                    json.dumps(
                        {"docid": docid, "title": title, "text": text},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    + "\n"
                )
                count += 1
            stream.flush()
            os.fsync(stream.fileno())

    digest = sha256_file(temp_path)
    if output_path.exists():
        if sha256_file(output_path) != digest:
            temp_path.unlink(missing_ok=True)
            raise RuntimeError(
                "Existing local passage export differs from regenerated content; "
                "preserve it and create a new dataset version."
            )
        temp_path.unlink(missing_ok=True)
    else:
        os.replace(temp_path, output_path)

    if count != len(pool_docids):
        raise ValueError(f"Passage export count mismatch: expected {len(pool_docids)}, got {count}")
    return count, digest


def _write_frozen(path: Path, content: bytes, expected_existing_hash: str | None = None) -> str:
    digest = sha256_bytes(content)
    if path.exists():
        existing_hash = sha256_file(path)
        if existing_hash != digest:
            if expected_existing_hash is None or existing_hash != expected_existing_hash:
                raise RuntimeError(
                    f"Refusing to overwrite a different frozen artifact: {path}"
                )
            raise RuntimeError(
                f"Frozen artifact differs from regenerated content; create a new dataset version: {path}"
            )
        return digest
    atomic_write(path, content)
    return digest


def default_cache_dir() -> Path:
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "UKP" / "miracl-hf-cache"
    return Path.home() / ".cache" / "ukp" / "miracl-hf-cache"


def default_output_dir() -> Path:
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        base = Path(local_app_data) / "UKP"
    else:
        base = Path.home() / ".cache" / "ukp"
    return base / "miracl-derived" / "miracl-v1.0-zh-ukp-v1.2"


def build(args) -> None:
    repo_root = ROOT.resolve()
    cache_dir = args.cache_dir.resolve()
    output_dir = args.output_dir.resolve()
    if output_dir == repo_root or repo_root in output_dir.parents:
        raise ValueError("Passage output must stay outside the Git worktree")
    output_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    source_lock = read_json(SOURCE_LOCK_PATH)
    dataset_manifest = read_json(DATASET_MANIFEST_PATH)
    expected_corpus_rows = dataset_manifest["official_statistics"]["corpus_passages"]
    pool_plan = dataset_manifest["candidate_pool_plan"]
    sample_size = pool_plan["random_sample_target"]
    seed = pool_plan["random_sample_seed"]
    if sample_size != SAMPLE_SIZE or seed != SAMPLE_SEED:
        raise ValueError("Candidate-pool sampling parameters differ from the frozen protocol")

    files = download_locked_inputs(source_lock, cache_dir, args.offline)
    judged_docids, qrels_rows = load_judged_docids(source_lock, files)
    expected_judged = dataset_manifest["judged_passage_union"]
    if len(judged_docids) != expected_judged["unique_docids_train_plus_dev"]:
        raise ValueError("Unique judged docid count differs from dataset-manifest.json")
    if qrels_rows != expected_judged["judgment_rows_train_plus_dev"]:
        raise ValueError("Train+dev qrels row count differs from dataset-manifest.json")

    corpus_entries = [
        entry for entry in source_lock["files"] if entry["kind"] == "corpus_jsonl_gzip"
    ]
    corpus_entries.sort(key=lambda entry: entry["path"])
    shard_paths = [files[(entry["repo_id"], entry["path"])] for entry in corpus_entries]
    expected_shard_rows = [entry["row_count"] for entry in corpus_entries]
    if sum(expected_shard_rows) != expected_corpus_rows:
        raise ValueError("Locked shard row counts do not equal official corpus size")

    with tempfile.TemporaryDirectory(prefix="ukp-miracl-pool-") as temp_dir:
        sqlite_path = Path(temp_dir) / "pool-build.sqlite3"
        sample_docids, corpus_stats = scan_corpus_for_sample(
            shard_paths=shard_paths,
            judged_docids=judged_docids,
            sample_size=sample_size,
            seed=seed,
            sqlite_path=sqlite_path,
            expected_rows=expected_shard_rows,
            expected_total=expected_corpus_rows,
        )
        pool_docids = union_pool_docids(sample_docids, judged_docids)
        pool_text = ("\n".join(pool_docids) + "\n").encode("utf-8")
        pool_hash = sha256_bytes(pool_text)
        sample_hash = sha256_bytes(("\n".join(sample_docids) + "\n").encode("utf-8"))
        export_path = output_dir / "pool-passages.jsonl"
        export_count, export_hash = export_pool_passages(
            shard_paths, pool_docids, sqlite_path, export_path
        )

    pool_manifest = {
        "schema_version": 1,
        "dataset": "MIRACL v1.0 zh",
        "scope": "closed-pool subset; not an official MIRACL leaderboard result",
        "source_revisions": {
            "miracl/miracl": source_lock["repositories"]["miracl/miracl"]["resolved_revision"],
            "miracl/miracl-corpus": source_lock["repositories"]["miracl/miracl-corpus"]["resolved_revision"],
        },
        "sampling": {
            "algorithm": "stream gzip JSONL; SHA256(docid + NUL + seed); fixed-size min-hash sample via bounded max-heap",
            "seed": seed,
            "target": sample_size,
            "selected": len(sample_docids),
            "sample_docids_sha256": sample_hash,
        },
        "judged_passage_union": {
            "qrels_rows_train_plus_dev": qrels_rows,
            "unique_docids_train_plus_dev": len(judged_docids),
            "docids_sha256": sha256_bytes(
                ("\n".join(sorted(judged_docids)) + "\n").encode("utf-8")
            ),
        },
        "corpus_scan": corpus_stats,
        "pool": {
            "count": len(pool_docids),
            "docids_file": "pool-docids.txt",
            "docids_sha256": pool_hash,
            "sort_order": "lexicographic docid",
            "definition": "all unique train+dev qrels docids union deterministic 40,000-docid corpus sample",
        },
        "passage_export": {
            "file_name": "pool-passages.jsonl",
            "rows": export_count,
            "sha256": export_hash,
            "local_only": True,
            "stored_outside_repository": True,
            "sort_order": "lexicographic docid",
            "redistribution": "not committed; Wikipedia-derived text remains in the local cache",
        },
        "index_profile": {
            "backend": "ChromaDB HNSW",
            "metadata": CHROMA_HNSW_METADATA,
            "note": "These parameters are frozen for the isolated index; high ef values do not make HNSW exact.",
        },
    }

    old_pool_hash = pool_plan.get("pool_docids_sha256")
    if old_pool_hash and old_pool_hash != pool_hash:
        raise RuntimeError(
            "Existing frozen pool hash differs. Do not silently replace it; create a new dataset version."
        )
    if pool_plan.get("status", "").startswith("frozen") and old_pool_hash != pool_hash:
        raise RuntimeError("Frozen candidate-pool manifest mismatch")

    updated_dataset = dict(dataset_manifest)
    updated_plan = dict(pool_plan)
    updated_plan.update(
        {
            "actual_pool_size": len(pool_docids),
            "pool_docids_sha256": pool_hash,
            "random_sample_selected": len(sample_docids),
            "random_sample_docids_sha256": sample_hash,
            "status": "frozen; generated from locked MIRACL revisions",
        }
    )
    updated_dataset["candidate_pool_plan"] = updated_plan

    pool_docids_digest = _write_frozen(POOL_DOCIDS_PATH, pool_text, old_pool_hash)
    if pool_docids_digest != pool_hash:
        raise RuntimeError("pool-docids.txt hash verification failed")
    _write_frozen(POOL_MANIFEST_PATH, json_bytes(pool_manifest))
    atomic_write(DATASET_MANIFEST_PATH, json_bytes(updated_dataset))

    print("===== CANDIDATE POOL COMPLETE =====")
    print(f"Corpus rows: {corpus_stats['rows_scanned']:,}")
    print(f"Unique judged docids: {len(judged_docids):,}")
    print(f"Random sample: {len(sample_docids):,}")
    print(f"Pool union: {len(pool_docids):,}")
    print(f"Pool docids SHA-256: {pool_hash}")
    print(f"Local passage export: {export_path}")
    print(f"Local passage export SHA-256: {export_hash}")
    print("No passage text was written to the Git worktree.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=default_cache_dir())
    parser.add_argument("--output-dir", type=Path, default=default_output_dir())
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Use only the already cached files at the locked revisions; fail if any are missing.",
    )
    args = parser.parse_args()
    build(args)


if __name__ == "__main__":
    main()
