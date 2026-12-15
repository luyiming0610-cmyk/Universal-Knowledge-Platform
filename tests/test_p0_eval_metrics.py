import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from benchmark_metrics import bootstrap_ci, qa_metrics, retrieval_metrics
from reproduce_eval import validate_dataset


class BenchmarkMetricsTests(unittest.TestCase):
    def setUp(self):
        self.case = {'answerable': True, 'expected_sources': ['a','b'], 'expected_evidence': [
            {'source':'a','text':'50 kg'}, {'source':'b','text':'18个月'}]}

    def hit(self, source, text):
        return {'metadata':{'source':source},'content':text}

    def test_source_dedup_and_span_normalization(self):
        r = retrieval_metrics(self.case,[self.hit('a','５０\n kg'),self.hit('a','other'),self.hit('b','18 个月')],3)
        self.assertEqual(r['recall'],1)
        self.assertEqual(r['precision'],2/3)
        self.assertEqual(r['hit'],1)
        self.assertEqual(r['full_evidence'],1)
        self.assertLess(r['ndcg'],1)

    def test_partial_sources_and_wrong_evidence(self):
        r = retrieval_metrics(self.case,[self.hit('a','60 kg'),self.hit('x','18个月')],2)
        self.assertEqual(r['hit'],1)
        self.assertEqual(r['recall'],.5)
        self.assertEqual(r['full_evidence'],0)
        self.assertEqual(r['span_recall'],0)

    def test_unanswerable_not_in_retrieval_metrics(self):
        self.assertIsNone(retrieval_metrics({'answerable':False},[],5))

    def test_qa_status_denominators_and_no_semantic_claim(self):
        rows = [{'answerable':False,'qa_status':'no_evidence','citation_ids_valid':False},
                {'answerable':False,'qa_status':'invalid_citation','citation_ids_valid':False},
                {'answerable':True,'qa_status':'success','citation_ids_valid':True},
                {'answerable':True,'qa_status':'no_evidence','citation_ids_valid':False}]
        m = qa_metrics(rows)
        self.assertEqual(m['correct_refusal_rate'],.5)
        self.assertEqual(m['false_refusal_rate'],.5)
        self.assertEqual(m['citation_id_gate_pass_rate'],.5)
        self.assertEqual(m['invalid_citation_blocks'],1)
        self.assertEqual(m['unsupported_answer_rate'],'not_measured')

    def test_bootstrap_deterministic(self):
        self.assertEqual(bootstrap_ci([1,1,1]),[1,1])
        self.assertEqual(bootstrap_ci([0,1,.5]),bootstrap_ci([0,1,.5]))

    def test_frozen_dataset(self):
        d = validate_dataset()
        self.assertEqual([len(d[s]) for s in ('development','validation','holdout')],[40,12,28])
        self.assertEqual(sum(not c['answerable'] for s in ('development','validation','holdout') for c in d[s]),13)


if __name__ == '__main__':
    unittest.main()
