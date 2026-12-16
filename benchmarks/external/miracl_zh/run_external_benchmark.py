#!/usr/bin/env python3
"""Reproducible MIRACL-zh closed-pool benchmark using UKP's production retrieve() path.

This script is intentionally isolated from the normal UKP_DATA_DIR. It builds two
independent Chroma indexes from the same frozen passage export, checks pilot
rankings for determinism, then runs 240 queries across five production retrieval
modes. It never calls an LLM and never writes passage text into the repository.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import platform
import re
import statistics
import sqlite3
import subprocess
import sys
import time
from importlib import metadata as package_metadata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = Path(__file__).resolve().parent
SOURCE_LOCK = DATASET_DIR / "source-lock.json"
DATASET_MANIFEST = DATASET_DIR / "dataset-manifest.json"
SPLIT_MANIFEST = DATASET_DIR / "split-manifest.json"
QUERY_IDS = DATASET_DIR / "query_ids.json"
QRELS_SUBSET = DATASET_DIR / "qrels_subset.tsv"
POOL_DOCIDS = DATASET_DIR / "pool-docids.txt"
POOL_MANIFEST = DATASET_DIR / "pool-manifest.json"

KB_NAME = "miracl_zh_v12"
TOP_K = 100
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261215
MODES = {
    "vector": {"mode": "vector", "rerank": False},
    "bm25": {"mode": "keyword", "rerank": False},
    "hybrid_rrf": {"mode": "hybrid", "rerank": False},
    "hybrid_rerank": {"mode": "hybrid", "rerank": True},
    "query_aware_rule_routing": {"mode": "adaptive", "rerank": False},
}
HNSW_METADATA = {
    "hnsw:space": "cosine",
    "hnsw:construction_ef": 400,
    "hnsw:search_ef": 400,
    "hnsw:M": 32,
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(temporary, path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_tree(root: Path) -> tuple[str, list[dict[str, Any]]]:
    entries: list[dict[str, Any]] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        relative = path.relative_to(root).as_posix()
        before = path.stat()
        file_hash = sha256_file(path)
        after = path.stat()
        if (
            before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
        ):
            raise RuntimeError(f"File changed while hashing protected tree: {path}")
        entries.append({
            "path": relative,
            "size_bytes": before.st_size,
            "sha256": file_hash,
        })
    digest = hashlib.sha256()
    for entry in entries:
        digest.update(entry["path"].encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(entry["size_bytes"]).encode("ascii"))
        digest.update(b"\0")
        digest.update(entry["sha256"].encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest(), entries


def installed_version(name: str) -> str | None:
    try:
        return package_metadata.version(name)
    except package_metadata.PackageNotFoundError:
        return None



def path_key(value: str | Path) -> str:
    """Normalize Windows/POSIX path text for stable cross-platform comparisons."""
    text = str(value).strip().replace("\\", "/")
    while "//" in text[2:]:
        prefix, rest = text[:2], text[2:]
        rest = re.sub(r"/{2,}", "/", rest)
        text = prefix + rest
        break
    return text.rstrip("/").casefold()


def json_file_sha256(value: Any) -> str:
    """SHA-256 of the exact deterministic JSON bytes written by write_json()."""
    payload = json.dumps(
        value, ensure_ascii=False, indent=2, sort_keys=True
    ) + "\n"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def assert_no_symlinks_tree(root: Path) -> None:
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f"Expected a physical directory, got: {root}")
    is_junction = getattr(os.path, "isjunction", None)
    for path in root.rglob("*"):
        if path.is_symlink() or (is_junction and is_junction(path)):
            raise ValueError(f"Symlink/junction is forbidden in frozen data: {path}")


def tree_file_map(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        item["path"]: {
            "bytes": item["size_bytes"],
            "sha256": item["sha256"],
        }
        for item in entries
    }


def assert_tree_matches_manifest(
    root: Path, expected_files: dict[str, dict[str, Any]], label: str
) -> tuple[str, dict[str, dict[str, Any]]]:
    """Hash every file in a protected tree and require an exact path/size/hash match."""
    assert_no_symlinks_tree(root)
    digest, entries = sha256_tree(root)
    actual = tree_file_map(entries)
    expected = {
        name: {"bytes": value["bytes"], "sha256": value["sha256"]}
        for name, value in expected_files.items()
    }
    if actual != expected:
        actual_names, expected_names = set(actual), set(expected)
        missing = sorted(expected_names - actual_names)
        extra = sorted(actual_names - expected_names)
        changed = sorted(
            name for name in actual_names & expected_names
            if actual[name] != expected[name]
        )
        raise ValueError(
            f"{label} full-tree SHA-256 manifest mismatch; "
            f"missing={missing[:5]}, extra={extra[:5]}, changed={changed[:5]}"
        )
    return digest, actual


def readonly_sqlite_integrity_check(database_path: Path) -> list[str]:
    """Run SQLite integrity_check through immutable read-only URI; never opens Chroma."""
    if not database_path.is_file():
        raise FileNotFoundError(f"Runtime SQLite database is missing: {database_path}")
    uri_path = quote(database_path.resolve().as_posix(), safe="/:")
    connection = sqlite3.connect(
        f"file:{uri_path}?mode=ro&immutable=1",
        uri=True,
        timeout=5,
    )
    try:
        rows = connection.execute("PRAGMA integrity_check").fetchall()
        result = [str(row[0]) for row in rows]
    finally:
        connection.close()
    if result != ["ok"]:
        raise ValueError(f"Runtime SQLite integrity_check failed: {result[:10]}")
    return result


def validate_p104_evidence(
    derived_root: Path, diagnostics_dir: Path | None = None
) -> dict[str, Any]:
    """Validate P104-R2 artifacts only; never reruns retrieval/reranking smoke tests."""
    diagnostics = diagnostics_dir or (derived_root / "diagnostics")
    acceptance_path = diagnostics / "p104-final-acceptance-r2.json"
    regression_path = diagnostics / "p104-five-strategy-regression.json"
    bm25_path = diagnostics / "p104-bm25-pagination-followup.json"
    repeatability_path = diagnostics / "index-a-repeatability.json"

    for path in (acceptance_path, regression_path, bm25_path, repeatability_path):
        if not path.is_file():
            raise FileNotFoundError(f"Required P104-R2 evidence is missing: {path}")
        if path.is_symlink():
            raise ValueError(f"P104-R2 evidence must be a physical file, not a symlink: {path}")

    acceptance = read_json(acceptance_path)
    regression = read_json(regression_path)
    bm25 = read_json(bm25_path)
    repeatability = read_json(repeatability_path)

    required_checks = {
        "BM25 DATA SOURCE",
        "BM25 EXECUTION",
        "BM25 FULL CORPUS LOAD",
        "CORPUS INTEGRITY",
        "FROZEN BASELINE",
        "HNSW IMMUTABILITY",
        "HYBRID RERANK",
        "HYBRID RRF",
        "METADATA INTEGRITY",
        "QUERY AWARE RULE ROUTING",
        "RETRIEVAL REPEATABILITY",
        "RUNTIME COPY",
        "SNAPSHOT IMMUTABILITY",
        "SOURCE INDEX IMMUTABILITY",
        "VECTOR INTEGRITY",
    }
    checks = acceptance.get("checks")
    if acceptance.get("status") != "PASS":
        raise ValueError("P104 final acceptance status is not PASS")
    if not isinstance(checks, dict) or set(checks) != required_checks:
        raise ValueError("P104 final acceptance does not contain the exact 15 required checks")
    if any(value != "PASS" for value in checks.values()):
        raise ValueError("One or more P104 final acceptance checks are not PASS")
    if acceptance.get("formal_experiment") != "READY FOR HUMAN APPROVAL":
        raise ValueError("P104 final acceptance is not ready for human approval")
    if acceptance.get("formal_1200_case_experiment_started") is not False:
        raise ValueError("P104 evidence indicates the formal experiment has already started")
    gate = acceptance.get("entry_gate") or {}
    if gate.get("formal_experiment_blocked") is not True:
        raise ValueError("P104 human-approval entry gate is missing or unexpectedly open")
    if gate.get("runtime_path_r2_present") is not True:
        raise ValueError("P104 R2 runtime path was not confirmed")
    if acceptance.get("five_strategy_regression") != regression_path.name:
        raise ValueError("P104 acceptance references a different five-strategy regression")
    if acceptance.get("bm25_followup") != bm25_path.name:
        raise ValueError("P104 acceptance references a different BM25 follow-up")

    expected_source = derived_root / "index-a"
    expected_snapshot = derived_root / "frozen-baselines" / "index-a-2026-12-16"
    expected_runtime = (
        derived_root / "runs" / "miracl-zh-v1.2-240x5" / "formal-runtime-data-p104-r2"
    )
    for label, recorded, expected in (
        ("source Index A", acceptance.get("source_index"), expected_source),
        ("frozen snapshot", acceptance.get("frozen_snapshot"), expected_snapshot),
        ("P104-R2 runtime copy", acceptance.get("runtime_copy"), expected_runtime),
        ("five-strategy runtime copy", regression.get("runtime_data_dir"), expected_runtime),
        ("BM25 runtime copy", bm25.get("runtime_data_dir"), expected_runtime),
    ):
        if not recorded or path_key(recorded) != path_key(expected):
            raise ValueError(
                f"{label} path mismatch: recorded={recorded!r}, expected={str(expected)!r}"
            )

    if regression.get("status") != "PASS":
        raise ValueError("Five-strategy regression status is not PASS")
    if regression.get("all_success_and_stable") is not True:
        raise ValueError("Five-strategy regression did not report all-success-and-stable")
    if regression.get("pilot_query_count") != 10:
        raise ValueError("Five-strategy regression did not cover exactly 10 pilot queries")
    if regression.get("runtime_locked_files_unchanged") is not True:
        raise ValueError("Five-strategy regression reports changed locked runtime files")
    if regression.get("source_unchanged") is not True or regression.get("snapshot_unchanged") is not True:
        raise ValueError("Five-strategy regression reports source/snapshot mutation")
    if regression.get("runtime_sqlite_integrity") != ["ok"]:
        raise ValueError("Five-strategy regression SQLite integrity result is not ['ok']")
    if regression.get("source_files_after") != acceptance.get("source_files_initial"):
        raise ValueError("Five-strategy source-file manifest differs from final acceptance")
    if regression.get("snapshot_files_after") != acceptance.get("snapshot_files_initial"):
        raise ValueError("Five-strategy snapshot-file manifest differs from final acceptance")
    if bm25.get("source_files_before") != acceptance.get("source_files_initial"):
        raise ValueError("BM25 source-file manifest differs from final acceptance")
    if bm25.get("snapshot_files_before") != acceptance.get("snapshot_files_initial"):
        raise ValueError("BM25 snapshot-file manifest differs from final acceptance")

    if path_key(repeatability.get("index_dir", "")) != path_key(expected_source):
        raise ValueError("Index A repeatability artifact belongs to a different index")
    if (
        repeatability.get("collection_count") != 55129
        or repeatability.get("collection_metadata") != HNSW_METADATA
        or repeatability.get("marker_hnsw_metadata") != HNSW_METADATA
        or repeatability.get("marker_collection_metadata_exact_match") is not True
        or repeatability.get("precheck_collection_metadata_exact_match") is not True
        or repeatability.get("vector_db_unchanged_during_queries") is not True
        or repeatability.get("repeats_per_query") != 3
        or repeatability.get("query_count") != 10
        or len(repeatability.get("queries", [])) != 10
    ):
        raise ValueError("Index A repeatability artifact failed its baseline checks")
    before_fingerprint = (repeatability.get("fingerprint_before_queries") or {}).get("tree_sha256")
    after_fingerprint = (repeatability.get("fingerprint_after_queries") or {}).get("tree_sha256")
    if not before_fingerprint or before_fingerprint != after_fingerprint:
        raise ValueError("Index A repeatability artifact reports a changed vector_db")
    summaries = repeatability.get("intra_index_summary") or {}
    if len(summaries) != 10 or any(
        item.get("ranking_identical_across_repeats") is not True
        or item.get("distance_and_ranking_exactly_identical_across_repeats") is not True
        for item in summaries.values()
    ):
        raise ValueError("Index A three-repeat ranking/distance evidence is incomplete")

    expected_modes = {
        name: [spec["mode"], spec["rerank"]] for name, spec in MODES.items()
    }
    if regression.get("modes") != expected_modes:
        raise ValueError("Five-strategy regression modes do not match production benchmark modes")
    regression_results = regression.get("results")
    if not isinstance(regression_results, dict) or len(regression_results) != 10:
        raise ValueError("Five-strategy regression must contain 10 pilot-query result groups")
    for query_id, mode_results in regression_results.items():
        if not isinstance(mode_results, dict) or set(mode_results) != set(MODES):
            raise ValueError(f"Five-strategy regression mode coverage mismatch for {query_id}")
        for mode_name, mode_result in mode_results.items():
            attempts = mode_result.get("attempts")
            if mode_result.get("stable") is not True or not isinstance(attempts, list) or len(attempts) != 2:
                raise ValueError(f"Five-strategy regression is not stable for {query_id}/{mode_name}")
            for attempt in attempts:
                docids = attempt.get("docids")
                if (
                    attempt.get("status") != "success"
                    or attempt.get("count") != TOP_K
                    or attempt.get("all_ids_in_pool") is not True
                    or attempt.get("content_metadata_aligned") is not True
                    or attempt.get("knowledge_base_consistent") is not True
                    or not isinstance(docids, list)
                    or len(docids) != TOP_K
                    or len(set(docids)) != TOP_K
                ):
                    raise ValueError(
                        f"Five-strategy attempt failed integrity checks for {query_id}/{mode_name}"
                    )

    if bm25.get("status") != "PASS" or bm25.get("bm25_built") is not True:
        raise ValueError("P104 BM25 full-corpus follow-up did not pass")
    if bm25.get("collection_count") != 55129 or bm25.get("documents") != 55129:
        raise ValueError("P104 BM25 collection/document count is not 55,129")
    if bm25.get("content_match") != 55129 or bm25.get("metadata_match") != 55129:
        raise ValueError("P104 BM25 content/metadata match is incomplete")
    if bm25.get("unique_document_ids") != 55129 or bm25.get("pool_ids_match") is not True:
        raise ValueError("P104 BM25 unique document IDs/pool coverage check failed")
    if bm25.get("keyword_result_count") != TOP_K or bm25.get("keyword_results_stable") is not True:
        raise ValueError("P104 BM25 keyword retrieval stability check failed")
    pagination = bm25.get("pagination") or {}
    if (
        pagination.get("records") != 55129
        or pagination.get("pages") != 216
        or pagination.get("page_size") != 256
        or pagination.get("downgrades") != 0
    ):
        raise ValueError("P104 BM25 pagination completeness check failed")

    vector_check = acceptance.get("vector_check") or {}
    if (
        vector_check.get("count") != 55129
        or vector_check.get("unique_internal_ids") != 55129
        or vector_check.get("dimension_counts") != {"384": 55129}
        or vector_check.get("nonfinite_values") != 0
        or vector_check.get("zero_vectors") != 0
    ):
        raise ValueError("P104 vector integrity evidence is incomplete")
    if acceptance.get("runtime_sqlite_integrity_check") != ["ok"]:
        raise ValueError("P104 acceptance SQLite integrity result is not ['ok']")

    evidence_paths = {
        acceptance_path.name: acceptance_path.resolve(),
        regression_path.name: regression_path.resolve(),
        bm25_path.name: bm25_path.resolve(),
        repeatability_path.name: repeatability_path.resolve(),
    }
    evidence_hashes = {
        name: sha256_file(path) for name, path in evidence_paths.items()
    }
    return {
        "paths": evidence_paths,
        "sha256": evidence_hashes,
        "acceptance": acceptance,
        "regression": regression,
        "bm25": bm25,
        "repeatability": repeatability,
        "source_index_dir": expected_source,
        "snapshot_dir": expected_snapshot,
        "runtime_data_dir": expected_runtime,
    }


def validate_runtime_locked_files(
    runtime_copy: Path, evidence: dict[str, Any]
) -> dict[str, Any]:
    """Verify seven immutable runtime files; deliberately never hash runtime chroma.sqlite3."""
    assert_no_symlinks_tree(runtime_copy)
    acceptance = evidence["acceptance"]
    regression = evidence["regression"]
    bm25 = evidence["bm25"]

    locked_checks = acceptance.get("runtime_locked_file_checks") or {}
    if len(locked_checks) != 7 or any(value is not True for value in locked_checks.values()):
        raise ValueError("P104 runtime locked-file checks must contain exactly seven PASS values")

    locked_paths = set(locked_checks)
    hnsw_names = {
        "data_level0.bin",
        "header.bin",
        "index_metadata.pickle",
        "length.bin",
        "link_lists.bin",
    }
    hnsw_paths = {
        path for path in locked_paths
        if path.startswith("vector_db/") and PurePosixPath(path).name in hnsw_names
    }
    if len(hnsw_paths) != 5:
        raise ValueError("P104 runtime must lock exactly five HNSW binary files")
    if "INDEX_READY.json" not in locked_paths:
        raise ValueError("P104 runtime locked-file set omits INDEX_READY.json")
    if "knowledge_bases/_rules/miracl_zh_v12.json" not in locked_paths:
        raise ValueError("P104 runtime locked-file set omits miracl_zh_v12.json")
    if any("chroma.sqlite3" in path.casefold() for path in locked_paths):
        raise ValueError("Runtime chroma.sqlite3 must never be file-hash locked")

    manifests = [
        acceptance.get("runtime_files_initial") or {},
        acceptance.get("runtime_files_after_regression") or {},
        acceptance.get("runtime_files_final") or {},
        regression.get("runtime_files_after") or {},
        bm25.get("runtime_files_initial") or {},
    ]
    verified: dict[str, dict[str, Any]] = {}
    for relative in sorted(locked_paths):
        if PurePosixPath(relative).is_absolute() or ".." in PurePosixPath(relative).parts:
            raise ValueError(f"Unsafe runtime locked-file path: {relative}")
        snapshot_reference = (acceptance.get("snapshot_files_final") or {}).get(relative)
        if not isinstance(snapshot_reference, dict):
            raise ValueError(f"Locked runtime file is absent from frozen snapshot manifest: {relative}")
        snapshot_expected = {
            "bytes": snapshot_reference.get("bytes"),
            "sha256": snapshot_reference.get("sha256"),
        }
        reference = None
        for manifest in manifests:
            item = manifest.get(relative)
            if not isinstance(item, dict) or "bytes" not in item or "sha256" not in item:
                raise ValueError(f"P104 evidence is missing locked runtime file metadata: {relative}")
            current = {"bytes": item["bytes"], "sha256": item["sha256"]}
            if reference is None:
                reference = current
            elif current != reference:
                raise ValueError(f"P104 evidence disagrees on locked runtime file: {relative}")
        if reference != snapshot_expected:
            raise ValueError(
                f"Runtime locked file does not match frozen snapshot: {relative}"
            )

        actual_path = runtime_copy.joinpath(*PurePosixPath(relative).parts)
        if not actual_path.is_file() or actual_path.is_symlink():
            raise FileNotFoundError(f"Runtime locked file is missing or linked: {actual_path}")
        actual = {
            "bytes": actual_path.stat().st_size,
            "sha256": sha256_file(actual_path),
        }
        if actual != reference:
            raise ValueError(f"Runtime locked-file hash mismatch: {relative}")
        verified[relative] = actual

    sqlite_result = readonly_sqlite_integrity_check(
        runtime_copy / "vector_db" / "chroma.sqlite3"
    )
    return {
        "status": "PASS",
        "locked_files": verified,
        "sqlite_integrity_check": sqlite_result,
        "runtime_chroma_sqlite_sha256_checked": False,
    }


def assert_formal_runtime_data_dir(data_dir: Path, frozen_index_dir: Path) -> None:
    frozen_source = frozen_index_dir.resolve()
    expected = (
        frozen_source.parent
        / "runs"
        / "miracl-zh-v1.2-240x5"
        / "formal-runtime-data-p104-r2"
    )
    if path_key(data_dir.resolve()) != path_key(expected.resolve()):
        raise ValueError(
            "Frozen worker must use formal-runtime-data-p104-r2, not the source or snapshot"
        )
    if data_dir.is_symlink() or (data_dir / "vector_db").is_symlink():
        raise ValueError("Frozen runtime must use independent physical files")
    if not (data_dir / "vector_db" / "chroma.sqlite3").is_file():
        raise FileNotFoundError("Formal runtime Chroma database is missing")


def frozen_acceptance(
    index_dir: Path,
    pool_manifest: dict,
    embedding_path: Path,
    derived_root: Path,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    """Verify frozen source/snapshot trees and the isolated P104-R2 runtime without reruns."""
    acceptance = evidence["acceptance"]
    source_index = derived_root / "index-a"
    snapshot_dir = evidence["snapshot_dir"]
    runtime_copy = evidence["runtime_data_dir"]

    if path_key(index_dir.resolve()) != path_key(source_index.resolve()):
        raise ValueError("Frozen mode must select the original Index A source directory")
    assert_formal_runtime_data_dir(runtime_copy, index_dir)

    source_initial = acceptance.get("source_files_initial") or {}
    source_final = acceptance.get("source_files_final") or {}
    snapshot_initial = acceptance.get("snapshot_files_initial") or {}
    snapshot_final = acceptance.get("snapshot_files_final") or {}
    if not source_initial or source_initial != source_final:
        raise ValueError("P104 source Index A initial/final file manifests differ")
    if not snapshot_initial or snapshot_initial != snapshot_final:
        raise ValueError("P104 frozen snapshot initial/final file manifests differ")
    if source_initial != snapshot_initial:
        raise ValueError("P104 source Index A and frozen snapshot file manifests differ")

    source_tree_sha, source_files = assert_tree_matches_manifest(
        source_index, source_initial, "Source Index A"
    )
    snapshot_tree_sha, snapshot_files = assert_tree_matches_manifest(
        snapshot_dir, snapshot_initial, "Frozen snapshot"
    )
    if source_tree_sha != snapshot_tree_sha or source_files != snapshot_files:
        raise ValueError("Source Index A and frozen snapshot are not byte-identical")

    marker_path = source_index / "INDEX_READY.json"
    marker = read_json(marker_path)
    expected_marker = {
        "indexed_count": 55129,
        "pool_docids_sha256": pool_manifest["pool"]["docids_sha256"],
        "embedding_model_path": str(embedding_path),
        "hnsw_metadata": HNSW_METADATA,
    }
    for key, value in expected_marker.items():
        if marker.get(key) != value:
            raise ValueError(f"Frozen Index A {key} mismatch: {marker.get(key)!r}")
    repeatability = evidence["repeatability"]
    if repeatability.get("pool_docids_sha256") != pool_manifest["pool"]["docids_sha256"]:
        raise ValueError("Index A repeatability artifact pool hash differs from current pool")
    if repeatability.get("embedding_model_path") != str(embedding_path):
        raise ValueError("Index A repeatability artifact embedding snapshot differs")
    hnsw = (repeatability.get("collection_configuration") or {}).get("hnsw") or {}
    if {
        key: hnsw.get(key)
        for key in ("space", "ef_construction", "ef_search", "max_neighbors")
    } != {
        "space": "cosine",
        "ef_construction": 400,
        "ef_search": 400,
        "max_neighbors": 32,
    }:
        raise ValueError("Index A repeatability artifact HNSW configuration mismatch")

    runtime_check = validate_runtime_locked_files(runtime_copy, evidence)
    return {
        "status": "PASS",
        "selected_index": str(source_index.resolve()),
        "frozen_snapshot": str(snapshot_dir.resolve()),
        "runtime_data_dir": str(runtime_copy.resolve()),
        "reason": (
            "P104-R2 acceptance and five-strategy regression artifacts passed; "
            "source and snapshot full-tree SHA-256 verified; runtime HNSW files "
            "and rules verified without hashing runtime chroma.sqlite3."
        ),
        "source_tree_sha256_before": source_tree_sha,
        "snapshot_tree_sha256_before": snapshot_tree_sha,
        "source_files": source_files,
        "snapshot_files": snapshot_files,
        "runtime_locked_files": runtime_check["locked_files"],
        "runtime_sqlite_integrity_check": runtime_check["sqlite_integrity_check"],
        "runtime_chroma_sqlite_sha256_checked": False,
        "p104_evidence_sha256": evidence["sha256"],
        "pool_docids_sha256": marker["pool_docids_sha256"],
        "indexed_count": marker["indexed_count"],
        "embedding_snapshot": marker["embedding_model_path"],
        "hnsw_metadata": marker["hnsw_metadata"],
        "formal_experiment_gate": "HUMAN_APPROVAL_REQUIRED",
    }


def validate_resume_manifest(
    manifest_path: Path,
    expected: dict[str, Any],
    allow_complete_without_final_manifest: bool = False,
) -> dict[str, Any]:
    if not manifest_path.is_file():
        raise FileNotFoundError(
            "Cannot resume: run-manifest.json is missing; refusing to adopt legacy output"
        )
    if manifest_path.is_symlink():
        raise ValueError("Cannot resume through a symlinked run-manifest.json")
    current = read_json(manifest_path)
    if current.get("schema_version") != 1:
        raise ValueError("Cannot resume: unsupported run-manifest schema")
    if current.get("status") == "COMPLETE" and not allow_complete_without_final_manifest:
        raise ValueError("Cannot resume a run already marked COMPLETE")
    allowed_statuses = {"RUNNING", "INTERRUPTED", "FAILED", "RETRIEVAL_COMPLETE"}
    if allow_complete_without_final_manifest:
        allowed_statuses.add("COMPLETE")
    if current.get("status") not in allowed_statuses:
        raise ValueError(f"Cannot resume from run-manifest status: {current.get('status')!r}")

    path_fields = {
        "run_dir",
        "runtime_data_dir",
        "source_index_dir",
        "frozen_snapshot_dir",
        "results_file",
    }
    immutable_fields = (
        "run_id",
        "run_dir",
        "runtime_data_dir",
        "source_index_dir",
        "frozen_snapshot_dir",
        "results_file",
        "p104_evidence",
        "p104_evidence_sha256",
        "source_tree_sha256",
        "snapshot_tree_sha256",
        "pool_docids_sha256",
        "passage_export_sha256",
        "query_ids_sha256",
        "qrels_subset_sha256",
        "queries_sha256",
        "qrels_json_sha256",
        "pilot_queries_sha256",
        "model_lock_sha256",
        "index_selection_sha256",
        "provenance_fingerprint",
    )
    for field in immutable_fields:
        actual_value = current.get(field)
        expected_value = expected.get(field)
        if field in path_fields:
            matches = bool(actual_value and expected_value) and (
                path_key(actual_value) == path_key(expected_value)
            )
        else:
            matches = actual_value == expected_value
        if not matches:
            raise ValueError(
                f"Cannot resume: run baseline provenance mismatch for {field}; "
                f"recorded={actual_value!r}, expected={expected_value!r}"
            )
    return current


def update_run_manifest(path: Path, updates: dict[str, Any]) -> dict[str, Any]:
    manifest = read_json(path)
    manifest.update(updates)
    manifest["updated_at_utc"] = utc_now()
    write_json(path, manifest)
    return manifest


def load_query_splits() -> tuple[list[dict[str, str]], dict[str, str]]:
    selected = read_json(QUERY_IDS)
    split_manifest = read_json(SPLIT_MANIFEST)
    rows: list[dict[str, str]] = []
    split_by_id: dict[str, str] = {}
    for split_name, split_data in selected["splits"].items():
        for query_id in split_data["query_ids"]:
            if query_id in split_by_id:
                raise ValueError(f"Query appears in more than one split: {query_id}")
            split_by_id[query_id] = split_name
            rows.append({"query_id": query_id, "split": split_name})
    if len(rows) != 240 or len(split_by_id) != 240:
        raise ValueError(f"Expected 240 unique queries, got {len(split_by_id)}")
    if split_manifest["invariants"]["total_unique_query_ids"] != 240:
        raise ValueError("Split manifest query count is inconsistent")
    if split_manifest["invariants"]["holdout_source"] != "official dev only":
        raise ValueError("Holdout is not pinned to the official MIRACL dev split")
    expected_source_splits = {
        "development": "train",
        "validation": "train",
        "holdout": "dev",
    }
    actual_source_splits = {
        name: split_data.get("source_split")
        for name, split_data in selected["splits"].items()
    }
    if actual_source_splits != expected_source_splits:
        raise ValueError(
            f"Unexpected official MIRACL source splits: {actual_source_splits}"
        )
    return rows, split_by_id


def parse_topics_file(path: Path, expected_rows: int) -> dict[str, str]:
    parsed: dict[str, str] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter="\t")
        first = next(reader, None)
        if first is None:
            raise ValueError(f"Empty topics file: {path}")
        header_names = [value.strip().lower() for value in first]
        has_header = (
            len(header_names) >= 2
            and header_names[0] in {"query_id", "qid", "id"}
            and header_names[1] in {"query", "question", "text"}
        )
        data_rows = reader if has_header else iter([first, *reader])
        count = 0
        for row in data_rows:
            if len(row) < 2:
                raise ValueError(f"Malformed topics row in {path}: {row!r}")
            query_id = row[0].strip()
            query_text = row[1].strip()
            if not query_id or not query_text:
                raise ValueError(f"Empty query id/text in {path}: {row!r}")
            if query_id in parsed:
                raise ValueError(f"Duplicate query id in {path.name}: {query_id}")
            parsed[query_id] = query_text
            if "#" not in query_id:
                canonical_id = query_id + "#0"
                if canonical_id in parsed and canonical_id != query_id:
                    raise ValueError(f"Duplicate canonical query id in {path.name}: {canonical_id}")
                parsed.setdefault(canonical_id, query_text)
            count += 1
    if count != expected_rows:
        raise ValueError(f"Topic row count mismatch for {path.name}: {count} != {expected_rows}")
    return parsed


def download_topics(cache_dir: Path, offline: bool) -> dict[str, str]:
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise RuntimeError("huggingface-hub is required in the locked environment") from exc

    lock = read_json(SOURCE_LOCK)
    combined: dict[str, str] = {}
    topic_entries = [item for item in lock["files"] if item["kind"] == "topics_tsv"]
    if len(topic_entries) != 2:
        raise ValueError(f"Expected train/dev topic files, found {len(topic_entries)}")
    for entry in topic_entries:
        local = Path(hf_hub_download(
            repo_id=entry["repo_id"],
            filename=entry["path"],
            repo_type="dataset",
            revision=entry["revision"],
            cache_dir=str(cache_dir),
            local_files_only=offline,
        ))
        if local.stat().st_size != entry["size_bytes"] or sha256_file(local) != entry["sha256"]:
            raise ValueError(f"Locked topics file hash/size mismatch: {entry['path']}")
        topic_rows = parse_topics_file(local, entry["row_count"])
        overlap = set(combined) & set(topic_rows)
        if overlap:
            raise ValueError(f"Duplicate query IDs across topic files: {sorted(overlap)[:5]}")
        combined.update(topic_rows)
        print(f"LOCKED TOPICS VERIFIED: {entry['path']} ({len(topic_rows)} rows)", flush=True)
    return combined


def load_qrels(pool_ids: set[str], selected_ids: set[str]) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = defaultdict(dict)
    with QRELS_SUBSET.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) != 4 or parts[1] != "Q0":
                raise ValueError(f"Malformed qrels row {line_number}")
            query_id, _, docid, raw_relevance = parts
            if query_id not in selected_ids:
                raise ValueError(f"Unexpected qrels query id: {query_id}")
            if docid not in pool_ids:
                raise ValueError(f"Judged docid missing from frozen pool: {docid}")
            relevance = int(raw_relevance)
            if relevance < 0:
                raise ValueError(f"Negative relevance at qrels row {line_number}")
            if docid in result[query_id]:
                raise ValueError(f"Duplicate qrels pair: {query_id}/{docid}")
            result[query_id][docid] = relevance
    missing = selected_ids - set(result)
    if missing:
        raise ValueError(f"Selected queries missing qrels: {sorted(missing)[:10]}")
    no_positive = [qid for qid in selected_ids if not any(v > 0 for v in result[qid].values())]
    if no_positive:
        raise ValueError(f"Queries have no positive qrels: {no_positive[:10]}")
    return dict(result)


def verify_local_pool(passages_path: Path) -> tuple[list[str], dict[str, Any]]:
    pool = read_json(POOL_MANIFEST)
    ids = [line.strip() for line in POOL_DOCIDS.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(ids) != pool["pool"]["count"] or len(set(ids)) != len(ids):
        raise ValueError("pool-docids count/uniqueness does not match pool-manifest")
    if sha256_file(POOL_DOCIDS) != pool["pool"]["docids_sha256"]:
        raise ValueError("pool-docids SHA-256 mismatch")
    if not passages_path.is_file():
        raise FileNotFoundError(f"Local passage export not found: {passages_path}")
    if sha256_file(passages_path) != pool["passage_export"]["sha256"]:
        raise ValueError("Local passage export SHA-256 mismatch")
    if pool["passage_export"]["rows"] != len(ids):
        raise ValueError("Passage export row count differs from pool size")
    return ids, pool


def resolve_models(model_cache: Path, offline: bool) -> tuple[Path, Path, dict[str, Any]]:
    try:
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise RuntimeError("huggingface-hub is required in the locked environment") from exc

    production = read_json(SOURCE_LOCK).get("production_models")
    if not production:
        production = read_json(DATASET_MANIFEST).get("production_models")
    if not production:
        raise ValueError("No pinned production model revisions found in source lock/dataset manifest")

    snapshots: dict[str, Path] = {}
    model_entries: dict[str, Any] = {}
    for key in ("embedding", "reranker"):
        spec = production[key]
        path = Path(snapshot_download(
            repo_id=spec["repo_id"],
            revision=spec["revision"],
            cache_dir=str(model_cache),
            local_files_only=offline,
        ))
        if path.name != spec["revision"]:
            raise ValueError(f"{key} snapshot path does not match pinned revision: {path}")
        tree_hash, files = sha256_tree(path)
        snapshots[key] = path
        model_entries[key] = {
            "repo_id": spec["repo_id"],
            "revision": spec["revision"],
            "snapshot_location": "local Hugging Face cache; absolute path intentionally omitted",
            "tree_sha256": tree_hash,
            "files": files,
        }
        print(f"MODEL LOCK VERIFIED: {key} {spec['revision']}", flush=True)
    return snapshots["embedding"], snapshots["reranker"], model_entries


def subprocess_env(data_dir: Path, embedding_model: Path, offline: bool) -> dict[str, str]:
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )
    env["UKP_DATA_DIR"] = str(data_dir)
    env["EMBEDDING_MODEL"] = str(embedding_model)
    env["UKP_RETRIEVAL_LOG_RAW_QUERY"] = "false"
    env["UKP_RETRIEVAL_LOG_RETENTION_DAYS"] = "3650"
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    env["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    if offline:
        env["HF_HUB_OFFLINE"] = "1"
    return env


def run_worker(
    worker: str,
    data_dir: Path,
    embedding_model: Path,
    offline: bool,
    extra: list[str],
) -> None:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker",
        worker,
        "--data-dir",
        str(data_dir),
        "--embedding-model",
        str(embedding_model),
        *extra,
    ]
    print("+ " + subprocess.list2cmdline(command), flush=True)
    completed = subprocess.run(command, cwd=ROOT, env=subprocess_env(data_dir, embedding_model, offline))
    if completed.returncode != 0:
        raise RuntimeError(f"Worker {worker} failed with exit code {completed.returncode}")


def worker_build(args: argparse.Namespace) -> None:
    os.environ["UKP_DATA_DIR"] = str(args.data_dir)
    os.environ["EMBEDDING_MODEL"] = str(args.embedding_model)
    os.environ["UKP_RETRIEVAL_LOG_RAW_QUERY"] = "false"

    import chromadb
    from langchain_core.documents import Document
    from config import DATA_DIR, VECTOR_DB_DIR
    from core.rules import save_rules
    from core.vector_store import collection_name_for, get_vector_store
    from core.retriever import retrieve

    data_dir = Path(args.data_dir).resolve()
    passages_path = Path(args.pool_passages)
    ids_path = Path(args.pool_docids)
    expected_ids = [line.strip() for line in ids_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    expected_set = set(expected_ids)
    pool_manifest = read_json(Path(args.pool_manifest))
    pool_hash = pool_manifest["pool"]["docids_sha256"]
    if len(expected_ids) != pool_manifest["pool"]["count"] or len(expected_set) != len(expected_ids):
        raise ValueError("Pool docids count/uniqueness failure")

    kb_dir = DATA_DIR / "knowledge_bases" / KB_NAME
    kb_dir.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "documents").mkdir(parents=True, exist_ok=True)
    save_rules(KB_NAME, {"retrieval": {
        "mode": "vector",
        "top_k": TOP_K,
        "candidate_count": TOP_K,
        "rerank_enabled": False,
        "rerank_model": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
    }})

    client = chromadb.PersistentClient(path=str(VECTOR_DB_DIR))
    collection_name = collection_name_for(KB_NAME)
    try:
        collection = client.get_collection(collection_name)
        actual_metadata = collection.metadata or {}
        if any(actual_metadata.get(key) != value for key, value in HNSW_METADATA.items()):
            raise ValueError(f"Existing collection metadata mismatch: {actual_metadata}")
    except chromadb.errors.NotFoundError:
        collection = client.create_collection(collection_name, metadata=HNSW_METADATA)

    existing_ids = set(collection.get(include=[])["ids"])
    store = get_vector_store(KB_NAME)
    batch_docs: list[Document] = []
    batch_ids: list[str] = []
    seen: set[str] = set()
    started = time.perf_counter()
    rows = 0
    with passages_path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            item = json.loads(line)
            docid = item.get("docid")
            title = item.get("title", "")
            body = item.get("text")
            if not isinstance(docid, str) or not isinstance(title, str) or not isinstance(body, str):
                raise ValueError(f"Invalid passage export row {line_number}")
            if docid not in expected_set or docid in seen:
                raise ValueError(f"Unexpected/duplicate passage docid: {docid}")
            seen.add(docid)
            rows += 1
            if docid in existing_ids:
                continue
            page_content = f"{title}\n{body}".strip() if title else body
            metadata = {
                "knowledge_base": KB_NAME,
                "source": "miracl-v1.0-zh",
                "filename": "miracl-v1.0-zh",
                "file_type": "miracl",
                "document_id": docid,
                "chunk_id": docid,
                "origin": "external_corpus",
                "title": title,
            }
            batch_docs.append(Document(page_content=page_content, metadata=metadata))
            batch_ids.append(docid)
            if len(batch_docs) >= 128:
                store.add_documents(batch_docs, ids=batch_ids)
                batch_docs.clear()
                batch_ids.clear()
                if rows % 2048 < 128:
                    print(f"INDEXED/SCANNED: {rows}/{len(expected_ids)}", flush=True)
    if batch_docs:
        store.add_documents(batch_docs, ids=batch_ids)

    if seen != expected_set:
        missing = sorted(expected_set - seen)[:10]
        raise ValueError(f"Passage export does not cover frozen pool; missing={missing}")
    actual_ids = set(client.get_collection(collection_name).get(include=[])["ids"])
    if actual_ids != expected_set:
        raise ValueError(
            f"Indexed ID set mismatch: actual={len(actual_ids)}, expected={len(expected_set)}"
        )

    pilot_queries = read_json(Path(args.queries_file))
    get_vector_store.cache_clear()
    pilot_results = []
    for item in pilot_queries:
        results = retrieve(
            question=item["query"],
            knowledge_base=KB_NAME,
            top_k=TOP_K,
            mode="vector",
            rerank_enabled=False,
            candidate_count=TOP_K,
        )
        pilot_results.append({
            "query_id": item["query_id"],
            "docids": [result["metadata"]["chunk_id"] for result in results],
        })

    index_bytes = sum(
        path.stat().st_size for path in VECTOR_DB_DIR.rglob("*") if path.is_file()
    )
    try:
        import psutil
        build_rss_bytes = psutil.Process().memory_info().rss
    except ImportError:
        build_rss_bytes = None
    marker = {
        "schema_version": 1,
        "created_at_utc": utc_now(),
        "knowledge_base": KB_NAME,
        "pool_docids_sha256": pool_hash,
        "pool_count": len(expected_ids),
        "indexed_count": len(actual_ids),
        "embedding_model_path": str(args.embedding_model),
        "hnsw_metadata": HNSW_METADATA,
        "index_bytes": index_bytes,
        "build_process_rss_bytes": build_rss_bytes,
        "build_seconds": round(time.perf_counter() - started, 3),
        "pilot_query_count": len(pilot_results),
    }
    write_json(data_dir / "INDEX_READY.json", marker)
    write_json(Path(args.pilot_out), {
        "pool_docids_sha256": pool_hash,
        "pilot_results": pilot_results,
    })
    print(
        f"INDEX READY: {len(actual_ids)} passages; {index_bytes:,} bytes; "
        f"{marker['build_seconds']:.1f}s",
        flush=True,
    )



def worker_run(args: argparse.Namespace) -> None:
    os.environ["UKP_DATA_DIR"] = str(args.data_dir)
    os.environ["EMBEDDING_MODEL"] = str(args.embedding_model)
    os.environ["UKP_RETRIEVAL_LOG_RAW_QUERY"] = "false"
    os.environ["UKP_RETRIEVAL_LOG_RETENTION_DAYS"] = "3650"

    from config import DATA_DIR
    from core.rules import save_rules, load_rules
    from core.retriever import retrieve

    kb_dir = DATA_DIR / "knowledge_bases" / KB_NAME
    if args.frozen_index_dir:
        assert_formal_runtime_data_dir(DATA_DIR, Path(args.frozen_index_dir))
        if not args.run_manifest:
            raise ValueError("Frozen worker requires a provenance-locked --run-manifest")
        run_manifest_path = Path(args.run_manifest).resolve()
        run_manifest = read_json(run_manifest_path)
        if path_key(run_manifest.get("runtime_data_dir", "")) != path_key(DATA_DIR.resolve()):
            raise ValueError("Worker runtime_data_dir differs from run-manifest provenance")
        if run_manifest.get("status") not in {
            "RUNNING", "INTERRUPTED", "FAILED", "RETRIEVAL_COMPLETE"
        }:
            raise ValueError("Worker run-manifest status does not permit execution/resume")
        if not (run_manifest.get("p104_evidence_sha256") or {}).get(
            "p104-final-acceptance-r2.json"
        ):
            raise ValueError("Worker run-manifest is missing P104-R2 acceptance hash")
        if not run_manifest.get("provenance_fingerprint"):
            raise ValueError("Worker run-manifest is missing its provenance fingerprint")
        for evidence_name, evidence_item in (run_manifest.get("p104_evidence") or {}).items():
            evidence_path = Path(evidence_item.get("path", ""))
            if (
                not evidence_path.is_file()
                or sha256_file(evidence_path) != evidence_item.get("sha256")
                or (run_manifest.get("p104_evidence_sha256") or {}).get(evidence_name)
                    != evidence_item.get("sha256")
            ):
                raise ValueError(f"Worker P104 evidence hash mismatch: {evidence_name}")
        if not kb_dir.is_dir():
            raise ValueError("Frozen worker knowledge base is missing")
        rules = load_rules(KB_NAME)["retrieval"]
        if rules["candidate_count"] != TOP_K or rules["top_k"] != TOP_K:
            raise ValueError("Frozen Index A retrieval rules mismatch")
    else:
        run_manifest = None
        run_manifest_path = None
        kb_dir.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "documents").mkdir(parents=True, exist_ok=True)
        save_rules(KB_NAME, {"retrieval": {
            "mode": "vector", "top_k": TOP_K, "candidate_count": TOP_K,
            "rerank_enabled": False, "rerank_model": str(args.reranker_model),
        }})

    queries = read_json(Path(args.queries_file))
    qrels = read_json(Path(args.qrels_file))
    result_path = Path(args.results_file)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    if result_path.is_symlink():
        raise ValueError("Result journal must not be a symlink")

    if run_manifest is not None:
        if sha256_file(Path(args.queries_file)) != run_manifest.get("queries_sha256"):
            raise ValueError("Resume query file hash differs from run-manifest")
        if sha256_file(Path(args.qrels_file)) != run_manifest.get("qrels_json_sha256"):
            raise ValueError("Resume qrels file hash differs from run-manifest")
        if path_key(result_path.resolve()) != path_key(run_manifest.get("results_file", "")):
            raise ValueError("Resume result journal path differs from run-manifest")
        if result_path.exists() and not args.resume:
            raise FileExistsError(
                "Result journal already exists; use parent --resume with the same --run-id"
            )

    query_by_id = {item["query_id"]: item for item in queries}
    latest_existing: dict[tuple[str, str], dict[str, Any]] = {}
    if result_path.exists():
        with result_path.open("r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                record = json.loads(line)
                query_id = record.get("query_id")
                mode = record.get("mode")
                if query_id not in query_by_id or mode not in MODES:
                    raise ValueError(
                        f"Resume journal contains an unexpected query/mode at line {line_number}"
                    )
                if record.get("split") != query_by_id[query_id]["split"]:
                    raise ValueError(
                        f"Resume journal split mismatch at line {line_number}: {query_id}"
                    )
                if record.get("status") not in {"success", "failed"}:
                    raise ValueError(
                        f"Resume journal has an unknown status at line {line_number}"
                    )
                if record.get("status") == "success":
                    ranked_docids = record.get("ranked_docids")
                    latency = record.get("latency_ms")
                    if (
                        not isinstance(ranked_docids, list)
                        or len(ranked_docids) != TOP_K
                        or len(set(ranked_docids)) != TOP_K
                        or not all(isinstance(docid, str) for docid in ranked_docids)
                        or not isinstance(latency, (int, float))
                        or not math.isfinite(float(latency))
                        or float(latency) < 0
                    ):
                        raise ValueError(
                            f"Resume journal success record is malformed at line {line_number}"
                        )
                if run_manifest is not None and (
                    record.get("run_id") != run_manifest.get("run_id")
                    or record.get("provenance_fingerprint")
                        != run_manifest.get("provenance_fingerprint")
                ):
                    raise ValueError(
                        f"Resume journal provenance mismatch at line {line_number}; "
                        "refusing to mix records from another run/baseline"
                    )
                key = (query_id, mode)
                latest_existing[key] = record

    existing = {
        key: record
        for key, record in latest_existing.items()
        if record.get("status") == "success"
    }

    first_query = queries[0]["query"]
    warmup: dict[str, Any] = {}
    for label, spec in MODES.items():
        started = time.perf_counter()
        retrieve(
            question=first_query,
            knowledge_base=KB_NAME,
            top_k=TOP_K,
            mode=spec["mode"],
            rerank_enabled=spec["rerank"],
            candidate_count=TOP_K,
            rerank_model=str(args.reranker_model),
        )
        warmup[label] = round((time.perf_counter() - started) * 1000, 3)
        print(f"WARMUP {label}: {warmup[label]} ms", flush=True)

    append_mode = "a" if result_path.exists() else "w"
    failures = 0
    completed = len(existing)
    with result_path.open(append_mode, encoding="utf-8", newline="\n") as stream:
        for query in queries:
            query_id = query["query_id"]
            for label, spec in MODES.items():
                key = (query_id, label)
                if key in existing:
                    continue
                started = time.perf_counter()
                try:
                    results = retrieve(
                        question=query["query"],
                        knowledge_base=KB_NAME,
                        top_k=TOP_K,
                        mode=spec["mode"],
                        rerank_enabled=spec["rerank"],
                        candidate_count=TOP_K,
                        rerank_model=str(args.reranker_model),
                    )
                    docids = [item["metadata"]["chunk_id"] for item in results]
                    if len(docids) != len(set(docids)):
                        raise ValueError("Production retriever returned duplicate chunk IDs")
                    record = {
                        "query_id": query_id,
                        "split": query["split"],
                        "mode": label,
                        "status": "success",
                        "ranked_docids": docids[:TOP_K],
                        "latency_ms": round((time.perf_counter() - started) * 1000, 3),
                    }
                    if run_manifest is not None:
                        record["run_id"] = run_manifest["run_id"]
                        record["provenance_fingerprint"] = run_manifest["provenance_fingerprint"]
                    existing[key] = record
                except Exception as exc:  # Preserve explicit failures; never treat as success.
                    failures += 1
                    record = {
                        "query_id": query_id,
                        "split": query["split"],
                        "mode": label,
                        "status": "failed",
                        "error_type": type(exc).__name__,
                        "error": str(exc)[:1000],
                        "latency_ms": round((time.perf_counter() - started) * 1000, 3),
                    }
                    if run_manifest is not None:
                        record["run_id"] = run_manifest["run_id"]
                        record["provenance_fingerprint"] = run_manifest["provenance_fingerprint"]
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
                stream.flush()
                completed += 1
                if completed % 20 == 0:
                    print(
                        f"RUN PROGRESS: {completed}/1200; failures this pass={failures}",
                        flush=True,
                    )

    # Canonicalize the append-only resume journal into exactly one row per pair.
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    expected_pairs = {(item["query_id"], mode) for item in queries for mode in MODES}
    with result_path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if line.strip():
                record = json.loads(line)
                key = (record["query_id"], record["mode"])
                if run_manifest is not None and (
                    record.get("run_id") != run_manifest.get("run_id")
                    or record.get("provenance_fingerprint")
                        != run_manifest.get("provenance_fingerprint")
                ):
                    raise ValueError("Result journal contains mixed run provenance")
                if key not in expected_pairs:
                    raise ValueError(f"Unexpected result pair during canonicalization: {key}")
                latest[key] = record
    ordered = []
    for query in queries:
        for label in MODES:
            key = (query["query_id"], label)
            missing_record = {
                "query_id": query["query_id"],
                "split": query["split"],
                "mode": label,
                "status": "failed",
                "error_type": "MissingRecord",
                "error": "No result record was written",
                "latency_ms": None,
            }
            if run_manifest is not None:
                missing_record["run_id"] = run_manifest["run_id"]
                missing_record["provenance_fingerprint"] = run_manifest["provenance_fingerprint"]
            ordered.append(latest.get(key, missing_record))
    temporary = result_path.with_suffix(".canonical.tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        for record in ordered:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    os.replace(temporary, result_path)

    final_failures = sum(record["status"] != "success" for record in ordered)
    try:
        import psutil
        process_rss_bytes = psutil.Process().memory_info().rss
    except ImportError:
        process_rss_bytes = None
    write_json(Path(args.worker_meta), {
        "started_at_utc": args.started_at_utc or utc_now(),
        "warmup_ms": warmup,
        "process_rss_bytes": process_rss_bytes,
        "records": len(ordered),
        "successes": len(ordered) - final_failures,
        "failures": final_failures,
        "completed_at_utc": utc_now(),
        "concurrency": 1,
        "latency_cache_state": "warm after one mode-specific warm-up query",
        "llm_calls": 0,
    })
    print(
        f"RETRIEVAL RUN COMPLETE: {len(ordered)} records; "
        f"{len(ordered) - final_failures} success; {final_failures} failed",
        flush=True,
    )
    if final_failures:
        raise RuntimeError(f"{final_failures} query/mode records failed; rerun with --resume")


def dcg(relevances: list[int], k: int) -> float:
    return sum((2**rel - 1) / math.log2(rank + 1) for rank, rel in enumerate(relevances[:k], 1))


def query_metrics(ranked_docids: list[str], judgments: dict[str, int]) -> dict[str, float]:
    relevant = {docid for docid, rel in judgments.items() if rel > 0}
    if not relevant:
        raise ValueError("Query has no positive qrels")
    ranked = ranked_docids[:TOP_K]
    top10 = ranked[:10]
    top5 = ranked[:5]
    rel10 = [judgments.get(docid, 0) for docid in top10]
    ideal = sorted((rel for rel in judgments.values() if rel > 0), reverse=True)[:10]
    ideal_dcg = dcg(ideal, 10)
    first_rank = next((rank for rank, docid in enumerate(top10, 1) if docid in relevant), None)
    hits5 = len(set(top5) & relevant)
    hits100 = len(set(ranked) & relevant)
    return {
        "nDCG@10": dcg(rel10, 10) / ideal_dcg if ideal_dcg else 0.0,
        "MRR@10": 1.0 / first_rank if first_rank else 0.0,
        "Recall@100": hits100 / len(relevant),
        "Hit@1": 1.0 if ranked and ranked[0] in relevant else 0.0,
        "Recall@5": hits5 / len(relevant),
        "Precision@5": hits5 / 5.0,
        "Full-Evidence@100": 1.0 if relevant.issubset(set(ranked)) else 0.0,
    }


def paired_bootstrap(
    values_by_mode: dict[str, list[float]],
    indices: Any,
) -> dict[str, Any]:
    import numpy as np

    names = list(values_by_mode)
    arrays = {name: np.asarray(values_by_mode[name], dtype=float) for name in names}
    result: dict[str, Any] = {"per_mode": {}, "delta_vs_vector": {}}
    for name, values in arrays.items():
        distribution = values[indices].mean(axis=1)
        result["per_mode"][name] = {
            "mean": float(values.mean()),
            "ci95_low": float(np.quantile(distribution, 0.025)),
            "ci95_high": float(np.quantile(distribution, 0.975)),
        }
    baseline = arrays["vector"]
    for name, values in arrays.items():
        if name == "vector":
            continue
        distribution = (values - baseline)[indices].mean(axis=1)
        result["delta_vs_vector"][name] = {
            "mean_delta": float((values - baseline).mean()),
            "ci95_low": float(np.quantile(distribution, 0.025)),
            "ci95_high": float(np.quantile(distribution, 0.975)),
        }
    return result


def calculate_metrics(
    records: list[dict[str, Any]],
    queries: list[dict[str, str]],
    qrels: dict[str, dict[str, int]],
) -> dict[str, Any]:
    import numpy as np

    query_by_id = {item["query_id"]: item for item in queries}
    per_query: dict[str, dict[str, dict[str, float]]] = defaultdict(dict)
    latency_by_mode: dict[str, list[float]] = defaultdict(list)
    for record in records:
        if record["status"] != "success":
            continue
        query_id, mode = record["query_id"], record["mode"]
        per_query[query_id][mode] = query_metrics(record["ranked_docids"], qrels[query_id])
        latency_by_mode[mode].append(float(record["latency_ms"]))

    if len(per_query) != 240 or any(set(per_query[qid]) != set(MODES) for qid in query_by_id):
        raise ValueError("Not all 240 queries have five successful mode results")

    split_names = ["all", "development", "validation", "holdout"]
    metrics: dict[str, Any] = {
        "aggregation": "per-query macro average",
        "bootstrap": {
            "method": "paired query-level bootstrap",
            "resamples": BOOTSTRAP_RESAMPLES,
            "seed": BOOTSTRAP_SEED,
            "confidence": 0.95,
        },
        "splits": {},
        "latency_ms": {},
    }
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    for split_name in split_names:
        ids = [
            item["query_id"] for item in queries
            if split_name == "all" or item["split"] == split_name
        ]
        n = len(ids)
        if n == 0:
            raise ValueError(f"Empty split: {split_name}")
        indices = rng.integers(0, n, size=(BOOTSTRAP_RESAMPLES, n))
        split_result: dict[str, Any] = {"query_count": n, "metrics": {}}
        metric_names = list(next(iter(per_query[ids[0]].values())).keys())
        for metric_name in metric_names:
            values = {
                mode: [per_query[qid][mode][metric_name] for qid in ids]
                for mode in MODES
            }
            split_result["metrics"][metric_name] = paired_bootstrap(values, indices)
        metrics["splits"][split_name] = split_result

    for mode, values in latency_by_mode.items():
        metrics["latency_ms"][mode] = {
            "count": len(values),
            "p50": float(np.percentile(values, 50)),
            "p95": float(np.percentile(values, 95)),
            "mean": float(statistics.fmean(values)),
        }
    return metrics


def hardware_info() -> dict[str, Any]:
    result: dict[str, Any] = {
        "platform": platform.platform(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "python": sys.version,
    }
    try:
        import psutil
        result["physical_memory_bytes"] = psutil.virtual_memory().total
        result["process_rss_bytes"] = psutil.Process().memory_info().rss
    except ImportError:
        result["memory_probe"] = "psutil unavailable; RSS not measured"
    return result


def build_report(metrics: dict[str, Any], manifest: dict[str, Any]) -> str:
    lines = [
        "# UKP MIRACL-zh external retrieval benchmark",
        "",
        f"- Run: `{manifest['run_id']}`",
        f"- Commit: `{manifest['git_commit']}`",
        "- Scope: 240-query closed-pool subset; not an official MIRACL leaderboard result.",
        "- Retrieval implementation: production `core.retriever.retrieve()`.",
        "- No LLM calls; all five modes use the same frozen 55,129-passage pool.",
        "- Latency: warm-cache, single-process, concurrency=1; machine-specific.",
        "",
        "## Primary metrics",
        "",
        "| Split | Mode | nDCG@10 (95% CI) | MRR@10 (95% CI) | Recall@100 (95% CI) |",
        "|---|---|---:|---:|---:|",
    ]
    for split in ("all", "holdout"):
        split_data = metrics["splits"][split]["metrics"]
        for mode in MODES:
            cells = []
            for metric_name in ("nDCG@10", "MRR@10", "Recall@100"):
                value = split_data[metric_name]["per_mode"][mode]
                cells.append(
                    f"{value['mean']:.4f} "
                    f"({value['ci95_low']:.4f}–{value['ci95_high']:.4f})"
                )
            lines.append(f"| {split} | {mode} | " + " | ".join(cells) + " |")
    lines.extend([
        "",
        "## Latency",
        "",
        "| Mode | P50 ms | P95 ms | Mean ms |",
        "|---|---:|---:|---:|",
    ])
    for mode in MODES:
        latency = metrics["latency_ms"][mode]
        lines.append(
            f"| {mode} | {latency['p50']:.2f} | {latency['p95']:.2f} | {latency['mean']:.2f} |"
        )
    lines.extend([
        "",
        "## Paired differences versus vector",
        "",
        "The intervals below are paired query-level bootstrap intervals for the mean metric difference.",
        "",
        "| Split | Mode | Δ nDCG@10 (95% CI) | Δ MRR@10 (95% CI) | Δ Recall@100 (95% CI) |",
        "|---|---|---:|---:|---:|",
    ])
    for split in ("all", "holdout"):
        split_data = metrics["splits"][split]["metrics"]
        for mode in MODES:
            if mode == "vector":
                continue
            cells = []
            for metric_name in ("nDCG@10", "MRR@10", "Recall@100"):
                delta = split_data[metric_name]["delta_vs_vector"][mode]
                cells.append(
                    f"{delta['mean_delta']:+.4f} "
                    f"({delta['ci95_low']:+.4f}–{delta['ci95_high']:+.4f})"
                )
            lines.append(f"| {split} | {mode} | " + " | ".join(cells) + " |")
    anchor = manifest["full_corpus_bm25_anchor"]
    lines.extend([
        "",
        "## Full-corpus BM25 anchor",
        "",
        f"- Status: `{anchor['status']}`.",
        f"- MIRACL paper reference: nDCG@10={anchor['paper_reference']['nDCG@10']:.3f}, "
        f"Recall@100={anchor['paper_reference']['Recall@100']:.3f}.",
        "- These paper values are context only and are not compared numerically with this closed-pool subset.",
        "",
        "## Interpretation limits",
        "",
        "- The candidate pool contains the union of official train+dev judged docids plus a deterministic random corpus sample.",
        "- The 60-query holdout is selected from official dev and is not used for parameter tuning. However, the shared candidate pool includes all train+dev judged docids (including holdout qrels) to guarantee judged-passage coverage; this is not a blind full-corpus holdout.",
        "- The random sample adds background noise but does not reproduce retrieval over all 4,934,368 passages.",
        ("- Frozen Index A was the sole vector index; Index B was retained only for diagnostics. See `index-selection.json`." if manifest.get("frozen_index") else
         "- HNSW is approximate. Two independently built indexes were compared on the fixed pilot query set; see `index-stability.json`."),
        "- This is a MIRACL-zh 240-query closed-pool subset, not an official MIRACL Leaderboard score or a retrieval result over all 4,934,368 passages.",
        "- No statistical superiority claim is made from this benchmark alone.",
        "",
    ])
    return "\n".join(lines)



def parent_run(args: argparse.Namespace) -> None:
    pool_passages = Path(args.pool_passages).expanduser().resolve()
    derived_root = Path(args.derived_root).expanduser().resolve()
    model_cache = derived_root / "model-cache"
    frozen = Path(args.frozen_index_dir).expanduser().resolve() if args.frozen_index_dir else None

    if frozen and path_key(frozen) != path_key(derived_root / "index-a"):
        raise ValueError("Frozen mode requires Index A under --derived-root")
    if args.resume and not frozen:
        raise ValueError("Parent --resume is supported only for frozen Index A formal runs")
    if args.resume and not args.run_id:
        raise ValueError("--resume requires the original --run-id")
    if args.preflight_only and args.resume:
        raise ValueError("--preflight-only cannot be combined with --resume")
    if args.run_id and not frozen:
        raise ValueError("--run-id is only supported for frozen Index A formal runs")
    if args.run_id and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", args.run_id):
        raise ValueError("--run-id must be a safe path component (letters, digits, dot, _ or -)")
    if frozen and not args.preflight_only and not args.confirm_human_approval:
        raise RuntimeError(
            "Formal frozen execution remains blocked. Run --preflight-only first, "
            "then explicitly pass --confirm-human-approval after human review."
        )
    if args.preflight_only and not frozen:
        raise ValueError("--preflight-only is currently defined for frozen Index A/P104-R2 mode")

    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_name = (
        f"miracl-zh-v1.2-240x5-frozen-a-{run_id}"
        if frozen else "miracl-zh-v1.2-240x5"
    )
    run_dir = derived_root / "runs" / run_name
    run_manifest_path = run_dir / "run-manifest.json"

    # Validate the P104-R2 evidence first. This reads existing JSON artifacts only;
    # it never reruns the five-strategy regression or CPU Hybrid Rerank smoke test.
    evidence = validate_p104_evidence(derived_root) if frozen else None

    pool_ids, pool_manifest = verify_local_pool(pool_passages)
    dataset_manifest = read_json(DATASET_MANIFEST)
    split_manifest = read_json(SPLIT_MANIFEST)
    if sha256_file(QUERY_IDS) != dataset_manifest["selected_queries"]["query_ids_sha256"]:
        raise ValueError("query_ids.json SHA-256 differs from dataset-manifest")
    if sha256_file(QRELS_SUBSET) != dataset_manifest["selected_queries"]["selected_qrels_sha256"]:
        raise ValueError("qrels_subset.tsv SHA-256 differs from dataset-manifest")
    if sha256_file(QUERY_IDS) != split_manifest["query_ids_sha256"]:
        raise ValueError("query_ids.json SHA-256 differs from split-manifest")
    if sha256_file(QRELS_SUBSET) != split_manifest["qrels_subset_sha256"]:
        raise ValueError("qrels_subset.tsv SHA-256 differs from split-manifest")
    selected, split_by_id = load_query_splits()
    selected_ids = set(split_by_id)
    qrels = load_qrels(set(pool_ids), selected_ids)
    topics = download_topics(model_cache / "datasets", args.offline)
    queries = []
    missing_queries = []
    for item in selected:
        query_id = item["query_id"]
        query_text = topics.get(query_id)
        if not query_text:
            missing_queries.append(query_id)
            continue
        queries.append({"query_id": query_id, "split": item["split"], "query": query_text})
    if missing_queries or len(queries) != 240:
        raise ValueError(f"Could not resolve all selected query texts: {missing_queries[:10]}")

    qrels_rows = sum(len(items) for items in qrels.values())
    if qrels_rows != read_json(DATASET_MANIFEST)["selected_queries"]["selected_qrels_rows"]:
        raise ValueError("Selected qrels row count differs from dataset manifest")

    embedding_path, reranker_path, model_lock = resolve_models(model_cache / "models", args.offline)
    acceptance = None
    runtime_copy = (
        derived_root / "runs" / "miracl-zh-v1.2-240x5" / "formal-runtime-data-p104-r2"
    )
    if frozen:
        acceptance = frozen_acceptance(
            frozen, pool_manifest, embedding_path, derived_root, evidence
        )

    queries_path = run_dir / "queries.json"
    qrels_path = run_dir / "qrels.json"
    pilot_queries = queries[:10]
    pilot_queries_path = run_dir / "pilot-queries.json"
    index_a = derived_root / "index-a"
    index_b = derived_root / "index-b"

    if frozen:
        if args.preflight_only:
            print("P104 EVIDENCE GATE: PASS (15/15 checks; five-strategy and BM25 artifacts verified)")
            print("SOURCE INDEX A FULL-TREE SHA-256: PASS (including chroma.sqlite3)")
            print("FROZEN SNAPSHOT FULL-TREE SHA-256: PASS (including chroma.sqlite3)")
            print("RUNTIME LOCKED FILES: PASS (5 HNSW + INDEX_READY + rules)")
            print("RUNTIME SQLITE: PASS (mode=ro&immutable=1; PRAGMA integrity_check=ok)")
            print("CPU rerank smoke test was not rerun.")
            print("FORMAL EXPERIMENT: NOT STARTED; human approval remains required.")
            return

        expected_provenance = {
            "schema_version": 1,
            "run_id": run_name,
            "run_dir": str(run_dir.resolve()),
            "runtime_data_dir": str(runtime_copy.resolve()),
            "source_index_dir": str(index_a.resolve()),
            "frozen_snapshot_dir": str(evidence["snapshot_dir"].resolve()),
            "results_file": str((run_dir / "per_case_results.jsonl").resolve()),
            "p104_evidence": {
                name: {"path": str(evidence["paths"][name]), "sha256": evidence["sha256"][name]}
                for name in sorted(evidence["paths"])
            },
            "p104_evidence_sha256": evidence["sha256"],
            "source_tree_sha256": acceptance["source_tree_sha256_before"],
            "snapshot_tree_sha256": acceptance["snapshot_tree_sha256_before"],
            "pool_docids_sha256": pool_manifest["pool"]["docids_sha256"],
            "passage_export_sha256": pool_manifest["passage_export"]["sha256"],
            "query_ids_sha256": sha256_file(QUERY_IDS),
            "qrels_subset_sha256": sha256_file(QRELS_SUBSET),
            "queries_sha256": json_file_sha256(queries),
            "qrels_json_sha256": json_file_sha256(qrels),
            "pilot_queries_sha256": json_file_sha256(pilot_queries),
            "model_lock_sha256": json_file_sha256(model_lock),
            "index_selection_sha256": json_file_sha256(acceptance),
        }
        expected_provenance["provenance_fingerprint"] = json_file_sha256(expected_provenance)

        if args.resume:
            if run_dir.is_symlink() or not run_dir.is_dir():
                raise FileNotFoundError(f"Resume run directory is missing or linked: {run_dir}")
            if run_manifest_path.is_symlink():
                raise ValueError("Resume run-manifest.json must not be a symlink")
            if (run_dir / "manifest.json").exists():
                raise ValueError("This run already has a final manifest; refusing to resume it")
            run_manifest = validate_resume_manifest(
                run_manifest_path,
                expected_provenance,
                allow_complete_without_final_manifest=True,
            )
            for path, expected_hash, label in (
                (queries_path, expected_provenance["queries_sha256"], "queries.json"),
                (qrels_path, expected_provenance["qrels_json_sha256"], "qrels.json"),
                (pilot_queries_path, expected_provenance["pilot_queries_sha256"], "pilot-queries.json"),
                (run_dir / "index-selection.json", expected_provenance["index_selection_sha256"], "index-selection.json"),
            ):
                if path.is_symlink() or not path.is_file() or sha256_file(path) != expected_hash:
                    raise ValueError(f"Resume {label} is missing, linked, or differs from run baseline")
            if run_manifest.get("resume_count", 0) >= 100:
                raise ValueError("Resume count exceeded the safety limit")
            run_manifest["status"] = "RUNNING"
            run_manifest["resume_count"] = run_manifest.get("resume_count", 0) + 1
            run_manifest.setdefault("resumed_at_utc", []).append(utc_now())
            run_manifest["updated_at_utc"] = utc_now()
            write_json(run_manifest_path, run_manifest)
            experiment_started_at = run_manifest["created_at_utc"]
            print(f"RESUME PROVENANCE: PASS ({run_name})", flush=True)
            print(f"RUN_ID: {run_id}", flush=True)
            print(f"RUN_DIR: {run_dir}", flush=True)
        else:
            if run_dir.exists():
                raise FileExistsError(
                    f"Run directory already exists. Use --resume --run-id {run_id} "
                    "only if it was created by this hardened entry point."
                )
            run_dir.mkdir(parents=True, exist_ok=False)
            write_json(queries_path, queries)
            write_json(qrels_path, qrels)
            write_json(pilot_queries_path, pilot_queries)
            write_json(run_dir / "index-selection.json", acceptance)
            run_manifest = {
                **expected_provenance,
                "status": "RUNNING",
                "created_at_utc": utc_now(),
                "updated_at_utc": utc_now(),
                "resume_count": 0,
                "result_journal_policy": (
                    "append-only; latest record per query/mode wins; unexpected pairs are rejected"
                ),
            }
            write_json(run_manifest_path, run_manifest)
            experiment_started_at = run_manifest["created_at_utc"]
            print(f"RUN_ID: {run_id}", flush=True)
            print(f"RUN_DIR: {run_dir}", flush=True)
    else:
        run_dir.mkdir(parents=True, exist_ok=True)
        write_json(queries_path, queries)
        write_json(qrels_path, qrels)
        write_json(pilot_queries_path, pilot_queries)
        experiment_started_at = utc_now()

    pilot_a = run_dir / "pilot-index-a.json"
    pilot_b = run_dir / "pilot-index-b.json"
    for label, index_dir, pilot_path in (() if frozen else (
        ("A", index_a, pilot_a),
        ("B", index_b, pilot_b),
    )):
        ready = index_dir / "INDEX_READY.json"
        if not ready.is_file() or not pilot_path.is_file():
            run_worker(
                "build",
                index_dir,
                embedding_path,
                args.offline,
                [
                    "--pool-passages", str(pool_passages),
                    "--pool-docids", str(POOL_DOCIDS),
                    "--pool-manifest", str(POOL_MANIFEST),
                    "--queries-file", str(pilot_queries_path),
                    "--pilot-out", str(pilot_path),
                ],
            )
        marker = read_json(ready)
        if marker["pool_docids_sha256"] != pool_manifest["pool"]["docids_sha256"]:
            raise ValueError(f"Index {label} was built from a different pool")
        if marker["indexed_count"] != len(pool_ids):
            raise ValueError(f"Index {label} has the wrong document count")
        if marker.get("embedding_model_path") != str(embedding_path):
            raise ValueError(f"Index {label} was built with a different embedding snapshot")
        if marker.get("hnsw_metadata") != HNSW_METADATA:
            raise ValueError(f"Index {label} HNSW metadata differs from the frozen profile")
        print(f"INDEX {label} VERIFIED: {marker['indexed_count']} docs", flush=True)

    if frozen:
        stability = {
            "status": "PASS",
            "type": "frozen_index_a_precheck",
            "index_b": "diagnostics_only",
            "source_tree_sha256": acceptance["source_tree_sha256_before"],
            "snapshot_tree_sha256": acceptance["snapshot_tree_sha256_before"],
        }
    else:
        result_a, result_b = read_json(pilot_a), read_json(pilot_b)
        if result_a["pool_docids_sha256"] != result_b["pool_docids_sha256"]:
            raise ValueError("Index stability check pool hashes differ")
        if result_a["pilot_results"] != result_b["pilot_results"]:
            write_json(run_dir / "index-stability-failure.json", {
                "index_a": result_a,
                "index_b": result_b,
                "status": "mismatch",
            })
            raise RuntimeError("Independent Chroma indexes returned different pilot top-100 rankings")
        stability = {
            "status": "PASS",
            "pilot_query_count": len(pilot_queries),
            "ranking_depth": TOP_K,
            "identical_top100_for_all_pilot_queries": True,
            "pool_docids_sha256": pool_manifest["pool"]["docids_sha256"],
            "index_a": "isolated local index A (path omitted)",
            "index_b": "isolated local index B (path omitted)",
        }
        write_json(run_dir / "index-stability.json", stability)
        print("INDEX DETERMINISM: PASS (10 queries × top-100)", flush=True)

    results_path = run_dir / "per_case_results.jsonl"
    worker_meta_path = run_dir / "worker-meta.json"
    try:
        worker_extra = [
            "--queries-file", str(queries_path),
            "--qrels-file", str(qrels_path),
            "--results-file", str(results_path),
            "--worker-meta", str(worker_meta_path),
            "--started-at-utc", experiment_started_at,
            "--reranker-model", str(reranker_path),
        ]
        if frozen:
            worker_extra.extend([
                "--frozen-index-dir", str(frozen),
                "--run-manifest", str(run_manifest_path),
            ])
        if args.resume:
            worker_extra.append("--resume")
        run_worker(
            "run",
            runtime_copy if frozen else index_b,
            embedding_path,
            args.offline,
            worker_extra,
        )
    except Exception as exc:
        if frozen and run_manifest_path.is_file():
            update_run_manifest(run_manifest_path, {
                "status": "INTERRUPTED",
                "last_error": f"{type(exc).__name__}: {str(exc)[:1000]}",
            })
        if results_path.exists():
            with results_path.open("r", encoding="utf-8") as stream:
                failed = [
                    item for line in stream if line.strip()
                    if (item := json.loads(line)).get("status") != "success"
                ]
            write_json(run_dir / "failed_cases.json", failed)
        raise

    post_run_protection: dict[str, Any] = {}
    if frozen:
        source_after_sha, source_after_files = assert_tree_matches_manifest(
            index_a, evidence["acceptance"]["source_files_final"], "Source Index A post-run"
        )
        snapshot_after_sha, snapshot_after_files = assert_tree_matches_manifest(
            evidence["snapshot_dir"],
            evidence["acceptance"]["snapshot_files_final"],
            "Frozen snapshot post-run",
        )
        if (
            source_after_sha != acceptance["source_tree_sha256_before"]
            or snapshot_after_sha != acceptance["snapshot_tree_sha256_before"]
            or source_after_files != acceptance["source_files"]
            or snapshot_after_files != acceptance["snapshot_files"]
        ):
            update_run_manifest(run_manifest_path, {
                "status": "FAILED",
                "post_run_integrity": "FAIL",
            })
            write_json(run_dir / "failed_cases.json", [{
                "status": "failed",
                "error": "Source Index A or frozen snapshot full-tree SHA-256 changed",
            }])
            raise RuntimeError("Protected source Index A or frozen snapshot changed during experiment")

        runtime_after = validate_runtime_locked_files(runtime_copy, evidence)
        post_run_protection = {
            "source_tree_sha256_after": source_after_sha,
            "snapshot_tree_sha256_after": snapshot_after_sha,
            "runtime_locked_files_after": runtime_after["locked_files"],
            "runtime_sqlite_integrity_check_after": runtime_after["sqlite_integrity_check"],
            "runtime_chroma_sqlite_sha256_checked": False,
        }
        update_run_manifest(run_manifest_path, {
            "status": "RETRIEVAL_COMPLETE",
            "post_run_protection": post_run_protection,
        })

    records = []
    with results_path.open("r", encoding="utf-8") as stream:
        records = [json.loads(line) for line in stream if line.strip()]
    expected_pairs = {(item["query_id"], mode) for item in queries for mode in MODES}
    actual_pairs = {(item["query_id"], item["mode"]) for item in records}
    if len(records) != 1200 or actual_pairs != expected_pairs:
        raise ValueError(f"Expected 1,200 unique query/mode records, got {len(records)}")
    failures = [item for item in records if item["status"] != "success"]
    if failures:
        write_json(run_dir / "failed_cases.json", failures)
        if frozen:
            update_run_manifest(run_manifest_path, {
                "status": "FAILED",
                "failure_count": len(failures),
            })
        raise RuntimeError(f"{len(failures)} failed query/mode records; no Commit 3 will be created")

    metrics = calculate_metrics(records, queries, qrels)
    metrics_path = run_dir / "metrics.json"
    write_json(metrics_path, metrics)
    model_lock_path = run_dir / "model-lock.json"
    write_json(model_lock_path, model_lock)

    index_marker = read_json((index_a if frozen else index_b) / "INDEX_READY.json")
    if frozen:
        update_run_manifest(run_manifest_path, {
            "status": "COMPLETE",
            "completed_at_utc": utc_now(),
            "records": len(records),
            "failures": 0,
            "post_run_protection": post_run_protection,
        })

    artifact_hashes = {
        "per_case_results.jsonl": sha256_file(results_path),
        "metrics.json": sha256_file(metrics_path),
        "model-lock.json": sha256_file(model_lock_path),
        **(
            {
                "index-selection.json": sha256_file(run_dir / "index-selection.json"),
                "run-manifest.json": sha256_file(run_manifest_path),
            }
            if frozen else
            {"index-stability.json": sha256_file(run_dir / "index-stability.json")}
        ),
    }
    try:
        import psutil
        memory_total = psutil.virtual_memory().total
    except ImportError:
        memory_total = None
    source_lock = read_json(SOURCE_LOCK)
    full_anchor = dataset_manifest["full_corpus_bm25_anchor"]
    manifest = {
        "schema_version": 2 if frozen else 1,
        "run_id": run_name,
        "started_at_utc": experiment_started_at,
        "completed_at_utc": utc_now(),
        "git_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "dataset": "MIRACL v1.0 zh",
        "dataset_revisions": pool_manifest["source_revisions"],
        "source_lock_sha256": sha256_file(SOURCE_LOCK),
        "query_ids_sha256": dataset_manifest["selected_queries"]["query_ids_sha256"],
        "qrels_subset_sha256": dataset_manifest["selected_queries"]["selected_qrels_sha256"],
        "pool_docids_sha256": pool_manifest["pool"]["docids_sha256"],
        "passage_export_sha256": pool_manifest["passage_export"]["sha256"],
        "pool_count": len(pool_ids),
        "corpus_rows": pool_manifest["corpus_scan"]["rows_scanned"],
        "query_count": len(queries),
        "split_counts": {
            name: sum(item["split"] == name for item in queries)
            for name in ("development", "validation", "holdout")
        },
        "qrels_rows": qrels_rows,
        "retrieval_modes": MODES,
        "retrieval_implementation": "core.retriever.retrieve",
        "ranking_depth": TOP_K,
        "chunking": {
            "unit": "one MIRACL passage per Chroma document",
            "chunk_size": None,
            "chunk_overlap": None,
        },
        "index": {
            "backend": "ChromaDB HNSW",
            "metadata": HNSW_METADATA,
            "index_bytes": index_marker["index_bytes"],
            "build_process_rss_bytes": index_marker.get("build_process_rss_bytes"),
            "build_seconds": index_marker["build_seconds"],
            "determinism": stability,
        },
        "latency_protocol": {
            "cache_state": "warm after one mode-specific warm-up query",
            "concurrency": 1,
            "processes": 1,
            "device": "cpu",
            "warmup_ms": read_json(worker_meta_path)["warmup_ms"],
            "measurement": "per-query production retrieve() call only",
        },
        "hardware": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "physical_memory_bytes": memory_total,
            "benchmark_process_rss_bytes": read_json(worker_meta_path).get("process_rss_bytes"),
        },
        "runtime": {
            "python": sys.version,
            "packages": source_lock["runtime"]["packages"],
        },
        "bootstrap": {
            "method": "paired query-level bootstrap",
            "resamples": BOOTSTRAP_RESAMPLES,
            "seed": BOOTSTRAP_SEED,
            "confidence": 0.95,
        },
        "full_corpus_bm25_anchor": {
            "status": "paper_reference_only_not_reproduced",
            "paper_reference": full_anchor["paper_reference"],
            "note": "Pyserini is not part of the locked Windows runtime. These values are not measurements from this run and are not compared with closed-pool metrics.",
        },
        "scope": "MIRACL-zh 240-query closed-pool subset; not an official MIRACL leaderboard result or full 4,934,368-passage retrieval result",
        "frozen_index": acceptance if frozen else None,
        "frozen_index_post_run": post_run_protection if frozen else None,
        "p104_evidence_sha256": evidence["sha256"] if frozen else None,
        "run_manifest": str(run_manifest_path) if frozen else None,
        "llm_calls": 0,
        "records": len(records),
        "failures": 0,
        "artifact_sha256": artifact_hashes,
    }
    write_json(run_dir / "manifest.json", manifest)
    report = build_report(metrics, manifest)
    (run_dir / "report.md").write_text(report, encoding="utf-8", newline="\n")
    write_json(run_dir / "failed_cases.json", [])
    print(f"RESULT_DIR: {run_dir}", flush=True)
    print("PRIMARY EXPERIMENT COMPLETE: 240 queries × 5 modes = 1,200/1,200", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool-passages", default=None)
    parser.add_argument("--derived-root", default=None)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--frozen-index-dir")
    parser.add_argument("--worker", choices=("build", "run"))
    parser.add_argument("--data-dir")
    parser.add_argument("--embedding-model")
    parser.add_argument("--reranker-model")
    parser.add_argument("--pool-docids")
    parser.add_argument("--pool-manifest")
    parser.add_argument("--queries-file")
    parser.add_argument("--qrels-file")
    parser.add_argument("--pilot-out")
    parser.add_argument("--results-file")
    parser.add_argument("--worker-meta")
    parser.add_argument("--started-at-utc")
    parser.add_argument("--resume", action="store_true", help="Resume a frozen formal run using the same --run-id")
    parser.add_argument("--run-id", help="Stable run ID suffix; required together with --resume")
    parser.add_argument("--preflight-only", action="store_true", help="Run all P104-R2 gates but do not start the 1,200-case experiment")
    parser.add_argument("--confirm-human-approval", action="store_true", help="Explicitly authorize starting the formal frozen experiment after review")
    parser.add_argument("--run-manifest", help="Internal frozen-worker provenance manifest")
    args = parser.parse_args()

    if args.worker == "build":
        if args.frozen_index_dir:
            parser.error("build worker is forbidden in frozen-index mode")
        required = (args.data_dir, args.embedding_model, args.pool_passages,
                    args.pool_docids, args.pool_manifest, args.queries_file, args.pilot_out)
        if not all(required):
            parser.error("build worker is missing required paths")
        worker_build(args)
        return
    if args.worker == "run":
        required = (args.data_dir, args.embedding_model, args.reranker_model,
                    args.queries_file, args.qrels_file, args.results_file, args.worker_meta)
        if not all(required):
            parser.error("run worker is missing required paths")
        if args.frozen_index_dir and not args.run_manifest:
            parser.error("frozen run worker requires --run-manifest")
        worker_run(args)
        return

    if args.data_dir or args.embedding_model or args.reranker_model:
        parser.error("worker-only arguments require --worker")
    local_app = os.getenv("LOCALAPPDATA")
    if args.pool_passages:
        passages = Path(args.pool_passages)
    elif local_app:
        passages = Path(local_app) / "UKP" / "miracl-derived" / "miracl-v1.0-zh-ukp-v1.2" / "pool-passages.jsonl"
    else:
        passages = Path.home() / ".cache" / "ukp" / "miracl-v1.0-zh-ukp-v1.2" / "pool-passages.jsonl"
    if args.derived_root:
        derived = Path(args.derived_root)
    elif local_app:
        derived = Path(local_app) / "UKP" / "miracl-derived" / "miracl-v1.0-zh-ukp-v1.2"
    else:
        derived = Path.home() / ".cache" / "ukp" / "miracl-v1.0-zh-ukp-v1.2"
    parent_args = argparse.Namespace(
        pool_passages=str(passages),
        derived_root=str(derived),
        offline=args.offline,
        frozen_index_dir=args.frozen_index_dir,
        resume=args.resume,
        run_id=args.run_id,
        preflight_only=args.preflight_only,
        confirm_human_approval=args.confirm_human_approval,
    )
    parent_run(parent_args)


if __name__ == "__main__":
    main()
