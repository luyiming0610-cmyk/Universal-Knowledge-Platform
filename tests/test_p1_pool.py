from __future__ import annotations

import gzip
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import chromadb

BENCHMARK_DIR = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "external"
    / "miracl_zh"
)
sys.path.insert(0, str(BENCHMARK_DIR))
import build_candidate_pool as pool


class CandidatePoolTests(unittest.TestCase):
    def test_fixed_heap_matches_full_sort_and_is_deterministic(self):
        docids = [f"doc-{index:04d}" for index in range(200)]
        docids.extend(docids[:10])
        expected = sorted(
            set(docids),
            key=lambda value: (pool.sample_digest(value, pool.SAMPLE_SEED), value),
        )[:17]
        first = pool.select_smallest_hash_sample(docids, pool.SAMPLE_SEED, 17)
        second = pool.select_smallest_hash_sample(reversed(docids), pool.SAMPLE_SEED, 17)
        self.assertEqual(first, sorted(expected))
        self.assertEqual(first, second)

    def test_qrels_union_keeps_all_judged_docids_and_deduplicates(self):
        result = pool.union_pool_docids(
            ["sample-a", "sample-b", "shared"],
            ["judged-a", "shared", "judged-b"],
        )
        self.assertEqual(
            result,
            ["judged-a", "judged-b", "sample-a", "sample-b", "shared"],
        )

    def _write_shard(self, path: Path, rows: list[dict]) -> Path:
        with gzip.open(path, "wt", encoding="utf-8", newline="\n") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        return path

    def test_stream_scan_and_sorted_passage_export(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            rows = [
                {"docid": f"d-{index:03d}", "title": f"title-{index}", "text": f"passage-{index}"}
                for index in range(20)
            ]
            shards = [
                self._write_shard(root / "docs-0.jsonl.gz", rows[:10]),
                self._write_shard(root / "docs-1.jsonl.gz", rows[10:]),
            ]
            judged = {"d-000", "d-007", "d-019"}
            sample, stats = pool.scan_corpus_for_sample(
                shard_paths=shards,
                judged_docids=judged,
                sample_size=5,
                seed="fixture-seed",
                sqlite_path=root / "scan.sqlite3",
                expected_rows=[10, 10],
                expected_total=20,
            )
            pool_ids = pool.union_pool_docids(sample, judged)
            count, digest = pool.export_pool_passages(
                shards, pool_ids, root / "scan.sqlite3", root / "pool-passages.jsonl"
            )
            exported = [
                json.loads(line)
                for line in (root / "pool-passages.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(stats["rows_scanned"], 20)
            self.assertEqual(stats["unique_docids"], 20)
            self.assertEqual(stats["duplicate_rows"], 0)
            self.assertEqual(count, len(pool_ids))
            self.assertEqual([row["docid"] for row in exported], sorted(pool_ids))
            self.assertEqual(digest, pool.sha256_file(root / "pool-passages.jsonl"))

    def test_duplicate_corpus_docids_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            rows = [
                {"docid": "same", "title": "a", "text": "first"},
                {"docid": "same", "title": "b", "text": "second"},
            ]
            shard = self._write_shard(root / "docs.jsonl.gz", rows)
            with self.assertRaisesRegex(ValueError, "Duplicate corpus docids"):
                pool.scan_corpus_for_sample(
                    [shard],
                    set(),
                    1,
                    "fixture-seed",
                    root / "scan.sqlite3",
                    expected_rows=[2],
                    expected_total=2,
                )

    def test_missing_judged_docid_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            shard = self._write_shard(
                root / "docs.jsonl.gz",
                [{"docid": "present", "title": "title", "text": "body"}],
            )
            with self.assertRaisesRegex(ValueError, "judged docids are absent"):
                pool.scan_corpus_for_sample(
                    [shard],
                    {"missing"},
                    1,
                    "fixture-seed",
                    root / "scan.sqlite3",
                    expected_rows=[1],
                    expected_total=1,
                )

    def test_invalid_docid_or_text_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            shard = self._write_shard(
                root / "docs.jsonl.gz",
                [{"title": "missing docid", "text": "body"}],
            )
            with self.assertRaisesRegex(ValueError, "Missing/invalid docid"):
                pool.scan_corpus_for_sample(
                    [shard], set(), 1, "fixture-seed", root / "scan.sqlite3"
                )

    def test_qrels_parser_uses_all_judgments_not_only_positive(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            qrels_path = root / "qrels.tsv"
            qrels_path.write_text(
                "q1\tQ0\tdoc-a\t0\nq1\tQ0\tdoc-b\t1\nq2\tQ0\tdoc-a\t0\n",
                encoding="utf-8",
            )
            source_lock = {
                "files": [
                    {
                        "kind": "qrels_tsv",
                        "repo_id": "fixture/repo",
                        "path": "qrels.tsv",
                        "row_count": 3,
                    }
                ]
            }
            judged, row_count = pool.load_judged_docids(
                source_lock, {("fixture/repo", "qrels.tsv"): qrels_path}
            )
            self.assertEqual(judged, {"doc-a", "doc-b"})
            self.assertEqual(row_count, 3)

    def test_chroma_hnsw_rebuild_has_identical_fixture_top_k(self):
        documents = [
            (f"doc-{index:03d}", f"MIRACL deterministic fixture passage {index}")
            for index in range(20)
        ]
        documents.sort(key=lambda item: item[0])
        queries = [f"fixture query {index}" for index in range(10)]

        def vector(text: str) -> list[float]:
            raw = hashlib.sha256(text.encode("utf-8")).digest()
            values = [(value / 127.5) - 1.0 for value in raw[:16]]
            norm = sum(value * value for value in values) ** 0.5
            return [value / norm for value in values]

        def build(path: Path) -> list[list[str]]:
            client = chromadb.PersistentClient(path=str(path))
            try:
                collection = client.create_collection(
                    name="miracl_tiny_fixture",
                    metadata=dict(pool.CHROMA_HNSW_METADATA),
                )
                ids = [item[0] for item in documents]
                texts = [item[1] for item in documents]
                collection.add(
                    ids=ids,
                    documents=texts,
                    embeddings=[vector(text) for text in texts],
                )
                result = collection.query(
                    query_embeddings=[vector(query) for query in queries],
                    n_results=min(100, len(documents)),
                )
                self.assertEqual(
                    collection.metadata["hnsw:construction_ef"],
                    pool.CHROMA_HNSW_METADATA["hnsw:construction_ef"],
                )
                self.assertEqual(
                    collection.metadata["hnsw:search_ef"],
                    pool.CHROMA_HNSW_METADATA["hnsw:search_ef"],
                )
                return result["ids"]
            finally:
                client.close()

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            root = Path(temp_dir)
            first = build(root / "index-a")
            second = build(root / "index-b")
        self.assertEqual(first, second)
        self.assertEqual(len(first), len(queries))
        self.assertTrue(all(len(ranking) == len(documents) for ranking in first))


if __name__ == "__main__":
    unittest.main()
