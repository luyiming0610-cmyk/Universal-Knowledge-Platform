"""Document-ranked and evidence-span metrics, without model dependencies."""
import math
import random
import re
import unicodedata
from statistics import mean


def normalize(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text)).casefold()


def retrieval_metrics(case, results, k):
    if not case['answerable']:
        return None
    expected = set(case['expected_sources'])
    spans = case['expected_evidence']
    if not expected or not spans or k < 1:
        raise ValueError('Answerable case requires sources and evidence')
    seen = set()
    relevance = []
    ranks = []
    texts = {}
    for rank, result in enumerate(results[:k], 1):
        source = result['metadata']['source']
        texts.setdefault(source, []).append(normalize(result['content']))
        relevant = source in expected and source not in seen
        relevance.append(int(relevant))
        if relevant:
            ranks.append(rank)
        seen.add(source)
    covered = sum(any(normalize(span['text']) in t for t in texts.get(span['source'], [])) for span in spans)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(expected), k)))
    return {'hit': float(bool(ranks)), 'recall': len(ranks) / len(expected),
            'precision': len(ranks) / k, 'mrr': 1 / ranks[0] if ranks else 0.0,
            'ndcg': sum(v / math.log2(i + 2) for i, v in enumerate(relevance)) / ideal,
            'full_evidence': float(covered == len(spans)), 'span_recall': covered / len(spans)}


def percentile(values, p):
    values = sorted(values)
    return values[max(0, math.ceil(len(values) * p) - 1)]


def bootstrap_ci(values, seed=20261215, repetitions=1000):
    if not values:
        return None
    rng = random.Random(seed)
    samples = [mean(rng.choices(values, k=len(values))) for _ in range(repetitions)]
    return [percentile(samples, .025), percentile(samples, .975)]


def qa_metrics(rows):
    """No semantic claims: exact application statuses and syntactic citation gate."""
    if not rows:
        return None
    answerable = [r for r in rows if r['answerable']]
    unknown = [r for r in rows if not r['answerable']]
    nonrefusals = [r for r in rows if r['qa_status'] != 'no_evidence']
    def rate(group, predicate):
        return sum(predicate(r) for r in group) / len(group) if group else None
    return {'qa_cases': len(rows), 'answerable_cases': len(answerable), 'unanswerable_cases': len(unknown),
            'correct_refusal_rate': rate(unknown, lambda r: r['qa_status'] == 'no_evidence'),
            'false_refusal_rate': rate(answerable, lambda r: r['qa_status'] == 'no_evidence'),
            'citation_id_gate_pass_rate': rate(nonrefusals, lambda r: r['qa_status'] == 'success' and r['citation_ids_valid']),
            'invalid_citation_blocks': sum(r['qa_status'] == 'invalid_citation' for r in rows),
            'citation_gate_denominator': len(nonrefusals),
            'semantic_correctness': 'not_measured', 'unsupported_answer_rate': 'not_measured'}
