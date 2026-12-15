"""Cycle rejection and duplicate-free deterministic reciprocal-rank fusion."""
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from core import knowledge_graph as graph, wiki_engine
from core.retriever import fuse_ranked_lists


class GraphCycles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db_patch = patch.object(wiki_engine, "DB_PATH", Path(folder.name) / "knowledge.sqlite3")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        with closing(wiki_engine.connect()) as db:
            graph.init(db)
            for kb, n in (("a", 25), ("b", 1)):
                revision = db.execute("INSERT INTO revisions(knowledge_base,source,fingerprint,version,state,created_at) VALUES(?,?,?,1,'current',?)", (kb, "manual", "hash", wiki_engine.now())).lastrowid
                for i in range(n):
                    db.execute("INSERT INTO claims(revision_id,subject,predicate,value,evidence,chunk_id,review_status) VALUES(?,?,?,?,?,?,'approved')", (revision, f"claim-{i}", "is", "value", "quote", f"{kb}-{i}"))
            db.commit()

    def test_two_node_cycle_rejected_without_write(self):
        graph.add_dependency("a", 1, 2, "quote")
        with self.assertRaisesRegex(ValueError, "cycle"):
            graph.add_dependency("a", 2, 1, "quote")
        with closing(wiki_engine.connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM knowledge_dependencies").fetchone()[0], 1)

    def test_long_cycle_beyond_prior_depth_limit(self):
        for i in range(1, 25):
            graph.add_dependency("a", i, i + 1, "quote")
        with self.assertRaisesRegex(ValueError, "cycle"):
            graph.add_dependency("a", 25, 1, "quote")

    def test_self_and_cross_kb_rejected(self):
        for source, target in ((1, 1), (1, 26)):
            with self.assertRaises(ValueError):
                graph.add_dependency("a", source, target, "quote")

    def test_legacy_cycle_traversal_terminates(self):
        with closing(wiki_engine.connect()) as db:
            graph.init(db)
            db.executemany("INSERT INTO knowledge_dependencies(knowledge_base,from_kind,from_id,to_kind,to_id,evidence) VALUES('a','claim',?,'claim',?,'quote')", [("1", "2"), ("2", "1")])
            db.commit()
        self.assertEqual(set(graph.impact("a", "claim", "1", depth=20)["visited"]), {"1", "2"})


def item(chunk, distance=None, bm25=None):
    return {"metadata": {"chunk_id": chunk}, "content": chunk, "distance": distance, "bm25_score": bm25, "rrf_score": None}


class RankingInvariants(unittest.TestCase):
    def test_duplicate_within_list_does_not_increase_score_or_displace_unique_ranks(self):
        a, b = item("a"), item("b")
        self.assertEqual(fuse_ranked_lists([[a, a, b], [b]], [1, 1]), fuse_ranked_lists([[a, b], [b]], [1, 1]))

    def test_shared_chunk_combines_one_contribution_per_channel(self):
        result = fuse_ranked_lists([[item("a", distance=0.2)], [item("a", bm25=4.0)]], [1, 2])
        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(result[0]["rrf_score"], 3 / 61)
        self.assertEqual(result[0]["distance"], 0.2)
        self.assertEqual(result[0]["bm25_score"], 4.0)

    def test_tie_is_deterministic_by_chunk_id(self):
        result = fuse_ranked_lists([[item("z")], [item("a")]], [1, 1])
        self.assertEqual([x["metadata"]["chunk_id"] for x in result], ["a", "z"])
