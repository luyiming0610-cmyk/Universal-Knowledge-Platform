import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import adaptive, knowledge_graph, profiles, task_center

class PlatformCoreTests(unittest.TestCase):
    def test_adaptive_plan_and_profile_reject_secrets(self):
        self.assertEqual(adaptive.choose('AB-1234',5)['mode'],'keyword')
        self.assertEqual(adaptive.choose('what is the meaning of this process',5)['mode'],'hybrid')
        with self.assertRaises(ValueError):
            profiles.validate({'name':'general','api_key':'secret'})
        self.assertEqual(profiles.validate({'name':'general'}).retrieval.mode,'hybrid')

    def test_graph_impact_traversal_and_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'graph.sqlite3'
            def connect():
                db=sqlite3.connect(path);db.row_factory=sqlite3.Row;return db
            with patch.object(knowledge_graph,'connect',connect):
                db=connect();knowledge_graph.init(db)
                db.execute("INSERT INTO knowledge_dependencies(knowledge_base,from_kind,from_id,to_kind,to_id,evidence) VALUES('a','claim','2','document','file','quote')")
                db.execute("INSERT INTO knowledge_dependencies(knowledge_base,from_kind,from_id,to_kind,to_id,evidence) VALUES('a','claim','3','claim','2','quote')")
                db.commit();db.close()
                self.assertEqual(set(knowledge_graph.impact('a','document','file')['visited']),{'2','3'})
                self.assertEqual(knowledge_graph.impact('b','document','file')['visited'],[])

    def test_task_idempotency_and_restart_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(task_center,'DB',Path(directory)/'tasks.sqlite3'),patch.object(task_center,'start_worker',lambda:None):
                first=task_center.submit('a','impact_analysis',{'kind':'document','identifier':'x'},'same')
                second=task_center.submit('a','impact_analysis',{'kind':'document','identifier':'x'},'same')
                self.assertEqual(first['id'],second['id'])
                with task_center.connect() as db:
                    db.execute("UPDATE tasks SET status='running' WHERE id=?",(first['id'],))
                task_center.recover()
                self.assertEqual(task_center.get(first['id'],'a')['status'],'queued')

if __name__=='__main__':
    unittest.main()
