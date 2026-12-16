#!/usr/bin/env python3
r"""Offline safety tests for the P104-R2 frozen MIRACL benchmark entry point.

Run from this directory:
  .\.venv\Scripts\python.exe .\test_p104_hardening.py --derived-root D:\UKP-MIRACL-External

These tests validate existing evidence and file hashes only. They do not run retrieval,
re-ranking, Chroma clients, or the 1,200-case experiment.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

import run_external_benchmark as benchmark


parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--derived-root", default=r"D:\UKP-MIRACL-External")
parser.add_argument("--diagnostics-dir", default=None)
_cli_args, _unknown = parser.parse_known_args()

DERIVED_ROOT = Path(_cli_args.derived_root)
DIAGNOSTICS_DIR = Path(_cli_args.diagnostics_dir) if _cli_args.diagnostics_dir else (
    DERIVED_ROOT / "diagnostics"
)


class P104HardeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.evidence = benchmark.validate_p104_evidence(
            DERIVED_ROOT, DIAGNOSTICS_DIR
        )

    def test_01_p104_artifacts_pass_without_rerunning_smoke_tests(self) -> None:
        self.assertEqual(len(self.evidence["sha256"]), 4)
        self.assertEqual(
            set(self.evidence["sha256"]),
            {
                "p104-final-acceptance-r2.json",
                "p104-five-strategy-regression.json",
                "p104-bm25-pagination-followup.json",
                "index-a-repeatability.json",
            },
        )
        self.assertEqual(self.evidence["acceptance"]["status"], "PASS")
        self.assertEqual(self.evidence["regression"]["status"], "PASS")
        self.assertEqual(self.evidence["bm25"]["status"], "PASS")

    def test_02_source_and_snapshot_full_tree_hashes_match(self) -> None:
        acceptance = self.evidence["acceptance"]
        source_hash, source_files = benchmark.assert_tree_matches_manifest(
            DERIVED_ROOT / "index-a",
            acceptance["source_files_initial"],
            "Test Source Index A",
        )
        snapshot_hash, snapshot_files = benchmark.assert_tree_matches_manifest(
            self.evidence["snapshot_dir"],
            acceptance["snapshot_files_initial"],
            "Test Frozen Snapshot",
        )
        self.assertEqual(source_hash, snapshot_hash)
        self.assertEqual(source_files, snapshot_files)
        self.assertIn("vector_db/chroma.sqlite3", source_files)
        self.assertIn("vector_db/chroma.sqlite3", snapshot_files)

    def test_03_runtime_locks_only_seven_non_sqlite_files(self) -> None:
        result = benchmark.validate_runtime_locked_files(
            self.evidence["runtime_data_dir"], self.evidence
        )
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(len(result["locked_files"]), 7)
        self.assertEqual(result["sqlite_integrity_check"], ["ok"])
        self.assertFalse(result["runtime_chroma_sqlite_sha256_checked"])
        self.assertFalse(
            any("chroma.sqlite3" in path for path in result["locked_files"])
        )

    def test_04_resume_manifest_accepts_same_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest_path = Path(temp_dir) / "run-manifest.json"
            expected = {
                "schema_version": 1,
                "run_id": "miracl-zh-v1.2-240x5-frozen-a-unit-test",
                "run_dir": str(Path(temp_dir) / "run"),
                "runtime_data_dir": str(
                    DERIVED_ROOT
                    / "runs"
                    / "miracl-zh-v1.2-240x5"
                    / "formal-runtime-data-p104-r2"
                ),
                "source_index_dir": str(DERIVED_ROOT / "index-a"),
                "frozen_snapshot_dir": str(self.evidence["snapshot_dir"]),
                "results_file": str(Path(temp_dir) / "run" / "per_case_results.jsonl"),
                "p104_evidence": {
                    name: {
                        "path": str(self.evidence["paths"][name]),
                        "sha256": self.evidence["sha256"][name],
                    }
                    for name in sorted(self.evidence["paths"])
                },
                "p104_evidence_sha256": self.evidence["sha256"],
                "source_tree_sha256": "source-tree-hash",
                "snapshot_tree_sha256": "snapshot-tree-hash",
                "pool_docids_sha256": "pool-hash",
                "passage_export_sha256": "passage-hash",
                "query_ids_sha256": "query-id-hash",
                "qrels_subset_sha256": "qrels-hash",
                "queries_sha256": "queries-hash",
                "qrels_json_sha256": "qrels-json-hash",
                "pilot_queries_sha256": "pilot-hash",
                "model_lock_sha256": "model-lock-hash",
                "index_selection_sha256": "index-selection-hash",
                "provenance_fingerprint": "complete-run-fingerprint",
            }
            manifest = {
                **expected,
                "status": "INTERRUPTED",
                "created_at_utc": "2026-12-16T00:00:00+00:00",
            }
            benchmark.write_json(manifest_path, manifest)
            loaded = benchmark.validate_resume_manifest(manifest_path, expected)
            self.assertEqual(loaded["run_id"], expected["run_id"])

            tampered = dict(manifest)
            tampered["runtime_data_dir"] = str(
                DERIVED_ROOT / "runs" / "old-experiment" / "formal-runtime-data"
            )
            benchmark.write_json(manifest_path, tampered)
            with self.assertRaisesRegex(ValueError, "runtime_data_dir"):
                benchmark.validate_resume_manifest(manifest_path, expected)

            tampered = dict(manifest)
            tampered["p104_evidence_sha256"] = {
                **self.evidence["sha256"],
                "p104-final-acceptance-r2.json": "0" * 64,
            }
            benchmark.write_json(manifest_path, tampered)
            with self.assertRaisesRegex(ValueError, "p104_evidence_sha256"):
                benchmark.validate_resume_manifest(manifest_path, expected)

    def test_05_synthetic_runtime_file_gate_excludes_sqlite_hash(self) -> None:
        import copy
        import hashlib

        evidence = copy.deepcopy(self.evidence)
        acceptance = evidence["acceptance"]
        regression = evidence["regression"]
        bm25 = evidence["bm25"]

        with tempfile.TemporaryDirectory() as temp_dir:
            runtime = Path(temp_dir) / "formal-runtime-data-p104-r2"
            runtime.mkdir()
            locked = list(acceptance["runtime_locked_file_checks"])
            expected_by_path = {}
            for relative in locked:
                path = runtime.joinpath(*Path(relative).parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                content = ("fixture:" + relative).encode("utf-8")
                path.write_bytes(content)
                expected_by_path[relative] = {
                    "bytes": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                }

            db_path = runtime / "vector_db" / "chroma.sqlite3"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(db_path)
            try:
                connection.execute("CREATE TABLE probe (value INTEGER)")
                connection.commit()
            finally:
                connection.close()

            manifests = [
                acceptance["runtime_files_initial"],
                acceptance["runtime_files_after_regression"],
                acceptance["runtime_files_final"],
                regression["runtime_files_after"],
                bm25["runtime_files_initial"],
                acceptance["snapshot_files_final"],
            ]
            for manifest in manifests:
                for relative, metadata in expected_by_path.items():
                    manifest[relative] = dict(metadata)

            result = benchmark.validate_runtime_locked_files(runtime, evidence)
            self.assertEqual(len(result["locked_files"]), 7)
            self.assertEqual(result["sqlite_integrity_check"], ["ok"])
            self.assertFalse(result["runtime_chroma_sqlite_sha256_checked"])

            changed_path = runtime.joinpath(*Path(locked[0]).parts)
            changed_path.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "Runtime locked-file hash mismatch"):
                benchmark.validate_runtime_locked_files(runtime, evidence)

    def test_06_immutable_sqlite_integrity_check_is_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "read only probe.sqlite3"
            connection = sqlite3.connect(database_path)
            try:
                connection.execute("CREATE TABLE probe (value INTEGER NOT NULL)")
                connection.execute("INSERT INTO probe(value) VALUES (1)")
                connection.commit()
            finally:
                connection.close()

            self.assertEqual(
                benchmark.readonly_sqlite_integrity_check(database_path),
                ["ok"],
            )
            uri_path = quote(database_path.resolve().as_posix(), safe="/:")
            readonly = sqlite3.connect(
                f"file:{uri_path}?mode=ro&immutable=1", uri=True
            )
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    readonly.execute("INSERT INTO probe(value) VALUES (2)")
            finally:
                readonly.close()

    def test_07_tree_manifest_detects_added_or_changed_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "tree"
            root.mkdir()
            file_path = root / "one.bin"
            file_path.write_bytes(b"baseline")
            _, entries = benchmark.sha256_tree(root)
            expected = benchmark.tree_file_map(entries)
            benchmark.assert_tree_matches_manifest(root, expected, "Synthetic tree")
            file_path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "manifest mismatch"):
                benchmark.assert_tree_matches_manifest(root, expected, "Synthetic tree")


if __name__ == "__main__":
    unittest.main(argv=["test_p104_hardening.py"], verbosity=2)
