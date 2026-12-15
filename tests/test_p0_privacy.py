import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from core import privacy


class PrivacyTests(unittest.TestCase):
    def test_trace_migration_and_retention_preserve_legacy(self):
        with closing(sqlite3.connect(':memory:')) as db, patch.dict(os.environ, {
            'UKP_RETRIEVAL_LOG_RAW_QUERY': 'false', 'UKP_RETRIEVAL_LOG_RETENTION_DAYS': '30',
        }):
            db.execute('CREATE TABLE adaptive_events(id INTEGER PRIMARY KEY, knowledge_base TEXT NOT NULL, question TEXT NOT NULL, trace_json TEXT NOT NULL, created_at TEXT NOT NULL)')
            db.execute("INSERT INTO adaptive_events VALUES(1,'a','legacy','{}','2000-01-01')")
            db.commit()
            privacy.record_event(db, 'a', 'secret raw', {'mode': 'hybrid', 'question': 'secret', 'reason': 'secret', 'elapsed_ms': 3}, '2000-01-02')
            # Use fixed old dates and an independent future date; no dependency on wall-clock year.
            privacy.record_event(db, 'a', 'secret raw', {'mode': 'hybrid', 'question': 'secret', 'reason': 'secret', 'elapsed_ms': 3}, '9999-01-01')
            rows = db.execute('SELECT question, trace_json, retention_managed FROM adaptive_events ORDER BY id').fetchall()
            self.assertEqual(rows[0], ('legacy', '{}', 0))
            self.assertEqual(rows[-1][0], '')
            self.assertEqual(json.loads(rows[-1][1]), {'mode': 'hybrid', 'elapsed_ms': 3})
            self.assertEqual(rows[-1][2], 1)
            self.assertNotIn('secret', str(rows))
            self.assertEqual(privacy.prune_managed(db), 0)

    def test_raw_logging_explicit_opt_in(self):
        with closing(sqlite3.connect(':memory:')) as db, patch.dict(os.environ, {'UKP_RETRIEVAL_LOG_RAW_QUERY': 'true'}):
            privacy.record_event(db, 'a', 'raw question', {}, '9999-01-01')
            self.assertEqual(db.execute('SELECT question FROM adaptive_events').fetchone()[0], 'raw question')

    def test_purge_feedback_removes_dependent_copies(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            db_path = root / 'wiki_data' / 'knowledge.sqlite3'
            db_path.parent.mkdir()
            with closing(sqlite3.connect(db_path)) as db:
                db.executescript("""CREATE TABLE knowledge_feedback(id INTEGER PRIMARY KEY,updated_at TEXT);
                    CREATE TABLE feedback_reviews(id INTEGER PRIMARY KEY,feedback_id INTEGER,before_json TEXT);
                    CREATE TABLE curated_knowledge(id INTEGER PRIMARY KEY,feedback_id INTEGER);
                    INSERT INTO knowledge_feedback VALUES(1,'2000-01-01'),(2,'9999-01-01');
                    INSERT INTO feedback_reviews VALUES(1,1,'private'),(2,2,'retain');
                    INSERT INTO curated_knowledge VALUES(1,1),(2,2);""")
            before = '2020-01-01T00:00:00+00:00'
            expected = {'feedback_reviews': 1, 'curated_knowledge': 1, 'knowledge_feedback': 1}
            self.assertEqual(privacy.purge(root, 'feedback', before), expected)
            self.assertEqual(privacy.purge(root, 'feedback', before), expected)
            self.assertEqual(privacy.purge(root, 'feedback', before, execute=True), expected)
            self.assertEqual(privacy.purge(root, 'feedback', before, execute=True), dict.fromkeys(expected, 0))
            with closing(sqlite3.connect(db_path)) as db:
                self.assertEqual(db.execute('SELECT id FROM knowledge_feedback').fetchall(), [(2,)])
                self.assertEqual(db.execute('SELECT before_json FROM feedback_reviews').fetchall(), [('retain',)])

    def test_conversation_purge_removes_messages_and_preserves_other_sessions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with closing(sqlite3.connect(root / 'conversations.sqlite3')) as db:
                db.executescript("""CREATE TABLE sessions(id TEXT PRIMARY KEY,updated_at TEXT);
                    CREATE TABLE messages(id INTEGER PRIMARY KEY,session_id TEXT,content TEXT);
                    INSERT INTO sessions VALUES('old','2000-01-01'),('new','9999-01-01');
                    INSERT INTO messages VALUES(1,'old','secret'),(2,'new','keep');""")
            self.assertEqual(privacy.purge(root, 'conversations', '2020-01-01', execute=True), {'messages': 1, 'sessions': 1})
            with closing(sqlite3.connect(root / 'conversations.sqlite3')) as db:
                self.assertEqual(db.execute('SELECT content FROM messages').fetchall(), [('keep',)])

    def test_inventory_does_not_create_databases_and_attachment_cleanup_is_scoped(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(privacy.inventory(root)['adaptive-events'], {})
            self.assertEqual(list(root.iterdir()), [])
            temp = privacy.attachment_root(root)
            (temp / 'ukp-chat-old').mkdir()
            (temp / 'unrelated').mkdir()
            (temp / 'ukp-chat-old' / 'file.txt').write_text('secret')
            self.assertEqual(privacy.purge(root, 'chat-attachments'), {'attachment_directories': 1})
            self.assertEqual(privacy.purge(root, 'chat-attachments', execute=True), {'attachment_directories': 1})
            self.assertEqual(privacy.purge(root, 'chat-attachments', execute=True), {'attachment_directories': 0})
            self.assertTrue((temp / 'unrelated').exists())

    def test_evaluation_audit_and_terminal_task_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            wiki = root / 'wiki_data'
            wiki.mkdir()
            for file, sql in [
                (wiki / 'knowledge.sqlite3', "CREATE TABLE evaluation_datasets(id INTEGER PRIMARY KEY,created_at TEXT); INSERT INTO evaluation_datasets VALUES(1,'2000-01-01');"),
                (root / 'auth.sqlite3', "CREATE TABLE audit(id INTEGER PRIMARY KEY,created_at TEXT); INSERT INTO audit VALUES(1,'2000-01-01'); CREATE TABLE users(id INTEGER); INSERT INTO users VALUES(1);"),
                (root / 'tasks.sqlite3', "CREATE TABLE tasks(id TEXT PRIMARY KEY,finished_at TEXT,status TEXT); INSERT INTO tasks VALUES('done','2000-01-01','succeeded'),('active',NULL,'running');"),
            ]:
                with closing(sqlite3.connect(file)) as db:
                    db.executescript(sql)
            for scope, table in [('evaluation-datasets', 'evaluation_datasets'), ('audit-logs', 'audit'), ('terminal-tasks', 'tasks')]:
                self.assertEqual(privacy.purge(root, scope, execute=True), {table: 1})
                self.assertEqual(privacy.purge(root, scope, execute=True), {table: 0})
            with closing(sqlite3.connect(root / 'auth.sqlite3')) as db:
                self.assertEqual(db.execute('SELECT id FROM users').fetchall(), [(1,)])
            with closing(sqlite3.connect(root / 'tasks.sqlite3')) as db:
                self.assertEqual(db.execute('SELECT id FROM tasks').fetchall(), [('active',)])
