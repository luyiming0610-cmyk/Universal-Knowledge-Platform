import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from core import adaptive, knowledge_graph, wiki_engine, feedback
from core.wiki_evidence import EvidenceLookup


class CountingCollection:
    def __init__(self, rows):
        self.data = rows
        self.calls = []

    def get(self, *, ids=None, where=None, include):
        self.calls.append((ids, where))
        rows = [row for row in self.data if (ids is not None and row[0] in ids)
                or (where is not None and row[2].get('source') in
                    where['source'].get('$in', [where['source'].get('$eq')]))]
        return {key: [row[index] for row in rows]
                for index, key in enumerate(('ids', 'documents', 'metadatas'))}


class WikiBatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db_path = Path(folder.name) / 'wiki.sqlite3'
        # Patch the real storage path (same connect() used by adaptive).
        patcher = patch.object(wiki_engine, 'DB_PATH', self.db_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        with closing(wiki_engine.connect()) as db:
            knowledge_graph.init(db)
            feedback.init(db)
            db.execute("INSERT INTO revisions(id,knowledge_base,source,fingerprint,version,state,created_at) VALUES(1,'a','s.md','hash',1,'current','now'),(2,'b','s.md','hash',1,'current','now'),(3,'a','old.md','hash',1,'historical','now')")
            for i in range(1, 11):
                db.execute("INSERT INTO claims(id,revision_id,subject,predicate,value,evidence,chunk_id,review_status) VALUES(?,1,'payload','is','20 kg','payload is 20 kg',?,'approved')", (i, f'c{i:02}'))
            for i, revision, status, chunk in [(11, 1, 'pending', 'pending'), (12, 2, 'approved', 'cross'), (13, 3, 'approved', 'old'), (14, 1, 'approved', 'invalidated')]:
                db.execute("INSERT INTO claims(id,revision_id,subject,predicate,value,evidence,chunk_id,review_status) VALUES(?,?,'payload','is','20 kg','payload is 20 kg',?,?)", (i, revision, chunk, status))
            db.execute("INSERT INTO graph_impact(knowledge_base,claim_id,source,reason,status,created_at) VALUES('a',14,'s.md','updated','pending_revalidation','now')")
            for i in range(1, 5):
                db.execute("INSERT INTO curated_knowledge(id,knowledge_base,feedback_id,version,content,evidence_source,evidence_text,status,created_at) VALUES(?,'a',?,1,'payload is 20 kg','s.md','payload is 20 kg','approved','now')", (i, i))
            db.commit()
        rows = [(f'c{i:02}', 'payload is 20 kg', {'chunk_id': f'c{i:02}', 'source': 's.md', 'knowledge_base': 'a', 'category': 'spec'}) for i in range(1, 11)]
        # Missing, cross-KB, wrong source, stale evidence and wrong filter.
        rows = [row for row in rows if row[0] != 'c06']
        rows[6] = ('c08', 'payload is 20 kg', {'chunk_id': 'c08', 'source': 's.md', 'knowledge_base': 'b', 'category': 'spec'})
        rows[-2] = ('c09', 'payload is 25 kg', {'chunk_id': 'c09', 'source': 's.md', 'knowledge_base': 'a', 'category': 'spec'})
        rows[-1] = ('c10', 'payload is 20 kg', {'chunk_id': 'c10', 'source': 's.md', 'knowledge_base': 'a', 'category': 'other'})
        self.collection = CountingCollection(rows)

    def test_batch_reads_and_reuses_evidence_without_leaking_invalid_claims(self):
        filters = {'category': 'spec'}
        lookup = EvidenceLookup(self.collection, 'a', filters)
        with patch.object(adaptive, 'tokens', lambda text: text.lower().split()):
            wiki = adaptive.approved_wiki('payload', 'a', 100, filters, lookup)
            calls_after_candidates = len(self.collection.calls)
            mapped = adaptive.resolve_wiki_evidence('a', wiki, filters, lookup)
        self.assertEqual(calls_after_candidates, 2)
        self.assertEqual(len(self.collection.calls), 2)
        self.assertEqual(set(x['metadata']['chunk_id'] for x in mapped), {'c01', 'c02', 'c03', 'c04', 'c05', 'c07'})
        self.assertEqual(len(wiki), 10)  # six valid claims + four curated records
        self.assertEqual(sum(len(x['wiki_matches']) for x in mapped), 10)
        self.assertEqual(set(self.collection.calls[0][0]), {f'c{i:02}' for i in range(1, 11)})

    def test_missing_collection_returns_empty(self):
        lookup = EvidenceLookup(None, 'a', {})
        self.assertEqual(adaptive.approved_wiki('payload', 'a', 5, {}, lookup), [])
        self.assertEqual(adaptive.resolve_wiki_evidence('a', [], {}, lookup), [])

    def test_batch_bound_and_negative_cache(self):
        lookup = EvidenceLookup(self.collection, 'a', {})
        ids = [str(i) for i in range(600)]
        lookup.load_ids(ids + ids)
        lookup.load_ids(ids)
        self.assertEqual([len(call[0]) for call in self.collection.calls], [256, 256, 88])
