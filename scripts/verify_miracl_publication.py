#!/usr/bin/env python3
"""Verify archived MIRACL rankings, metrics and confidence intervals without retrieval."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
RESULTS = Path('benchmarks/results/v1.2.0-miracl-zh-p104r2')
MODES = {'vector','bm25','hybrid_rrf','hybrid_rerank','query_aware_rule_routing'}

def read(p):
    return json.loads(p.read_text(encoding='utf-8'))

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def require(ok, message):
    if not ok:
        raise ValueError(message)

def verify(root, run, check_pool=True):
    import numpy as np
    sys.path.insert(0, str(root / 'benchmarks/external/miracl_zh'))
    from analyze_existing_run import query_metrics, original_bootstrap, max_numeric_difference
    publication = read(run / 'publication-manifest.json')
    files = publication['files']
    require({p.relative_to(run).as_posix() for p in run.rglob('*') if p.is_file()} == set(files) | {'publication-manifest.json'}, 'Unexpected/missing publication file')
    for name, info in files.items():
        p = run / name
        require(p.stat().st_size == info['published_bytes'] and digest(p) == info['published_sha256'], f'Public file hash mismatch: {name}')
    manifest = read(run / 'manifest.json')
    rm = read(run / 'run-manifest.json')
    queries = read(run / 'queries.json')
    qrels = read(run / 'qrels.json')
    metrics = read(run / 'metrics.json')
    rows = [json.loads(l) for l in (run / 'per_case_results.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
    ids = {q['query_id']: q['split'] for q in queries}
    require(len(queries)==len(ids)==240 and Counter(ids.values())=={'development':120,'validation':60,'holdout':60}, 'Query splits differ')
    require(set(qrels)==set(ids) and sum(len(v) for v in qrels.values())==2398, 'Qrels mismatch')
    require(set(manifest['retrieval_modes'])==MODES, 'Modes differ')
    require(manifest['pool_count']==55129 and manifest['records']==1200 and manifest['failures']==0 and manifest['llm_calls']==0, 'Manifest scope mismatch')
    require(rm['status']=='COMPLETE' and rm['records']==1200 and rm['failures']==0, 'Run not complete')
    require(read(run/'failed_cases.json')==[], 'Failures present')
    require(len(rows)==1200 and {(r['query_id'],r['mode']) for r in rows}=={(i,m) for i in ids for m in MODES}, 'Incomplete or duplicate query/mode pairs')
    pool = None
    if check_pool:
        pool_list = (root/'benchmarks/external/miracl_zh/pool-docids.txt').read_text(encoding='utf-8').splitlines()
        pool = set(pool_list)
        require(len(pool_list)==len(pool)==55129, 'Pool IDs incomplete')
        # Verify canonical LF bytes, independent of Windows checkout translation.
        canonical = ('\n'.join(pool_list)+'\n').encode()
        require(hashlib.sha256(canonical).hexdigest()==manifest['pool_docids_sha256'], 'Pool ID digest differs')
        require(all(set(q)<=pool for q in qrels.values()), 'Qrel outside pool')
    short=[]; per_query={i:{} for i in ids}; latencies={m:[] for m in MODES}
    for r in rows:
        docs=r['ranked_docids']; q=r['query_id']; mode=r['mode']; t=r['latency_ms']
        require(r['status']=='success' and r['split']==ids[q], 'Record failed or split mismatch')
        require(r['run_id']==rm['run_id'] and r['provenance_fingerprint']==rm['provenance_fingerprint'], 'Run provenance mismatch')
        require(isinstance(docs,list) and len(docs)<=100 and len(docs)==len(set(docs)) and all(isinstance(x,str) and x for x in docs), 'Invalid ranked IDs')
        require(pool is None or set(docs)<=pool, 'Ranked ID outside frozen pool')
        require(type(t) in (int,float) and math.isfinite(t) and t>=0, 'Invalid latency')
        if len(docs)<100:
            short.append((q,mode,len(docs)))
        per_query[q][mode]=query_metrics(docs,qrels[q]); latencies[mode].append(t)
    require(short==[('518277#0','bm25',77)], f'Unexpected short rankings: {short}')
    actual=original_bootstrap(per_query,queries,tuple(manifest['retrieval_modes']))
    error=max_numeric_difference(actual,metrics['splits'])
    require(error<=1e-9,f'Metric/bootstrap mismatch: {error}')
    for mode, values in latencies.items():
        expected=metrics['latency_ms'][mode]
        require(expected['count']==len(values), 'Latency count mismatch')
        for key,value in [('mean',np.mean(values)),('p50',np.percentile(values,50)),('p95',np.percentile(values,95))]:
            require(abs(float(value)-expected[key])<=1e-9, f'Latency mismatch {mode}/{key}')
    print(f'PUBLICATION FILE HASHES: PASS ({len(files)} files)')
    print('240 queries x 5 modes: 1200 unique successful records; 0 failures')
    print('Ranking depths: 1199 x 100; 1 x 77 (BM25; 518277#0); no padding')
    print(f'Original 7 metrics and paired bootstrap: PASS (max absolute error={error:.3g})')
    print('Mean/P50/P95 from per-case records: PASS; warmups excluded')
    print('PUBLICATION VERIFICATION: PASS (offline; no retrieval or model calls)')
    return error

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=ROOT)
    p.add_argument('--results',type=Path)
    a=p.parse_args(); root=a.root.resolve(); verify(root,a.results or root/RESULTS)

if __name__=='__main__': main()
