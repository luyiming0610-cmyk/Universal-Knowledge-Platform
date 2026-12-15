"""Run the actual UKP retrieval pipeline in an isolated synthetic knowledge base.
Smoke uses deterministic test doubles; full runs require real embedding/reranking models.
Optional QA uses the configured external model and measures application statuses only.
"""
import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from unittest.mock import patch

from benchmark_metrics import bootstrap_ci, normalize, percentile, qa_metrics, retrieval_metrics

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SPLITS = ('development', 'validation', 'holdout')
MODES = {'vector': ('vector', False), 'bm25': ('keyword', False),
         'hybrid': ('hybrid', False), 'hybrid_rerank': ('hybrid', True),
         'query_aware': ('adaptive', False)}
EMBEDDING = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
RERANKER = 'cross-encoder/mmarco-mMiniLMv2-L12-H384-v1'
SEED = 20261215


def digest(path):
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def json_read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def json_write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def validate_dataset():
    lock = json_read(ROOT / 'benchmarks/dataset_manifest.json')
    actual = {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(
        [*ROOT.glob('docs/eval_corpus/**/*.md'), *ROOT.glob('benchmarks/datasets/*.json')])}
    if actual != lock['files']:
        raise ValueError('Dataset manifest mismatch; do not change a frozen split silently')
    data = {}
    ids, questions, families, evidence_splits = set(), set(), {}, {}
    for split, expected_count in [('smoke', 2), ('development', 40), ('validation', 12), ('holdout', 28)]:
        cases = json_read(ROOT / f'benchmarks/datasets/{split}.json')
        if len(cases) != expected_count:
            raise ValueError(f'Wrong case count: {split}')
        folder = ROOT / 'docs/eval_corpus' / ('smoke' if split == 'smoke' else 'internal')
        for c in cases:
            q = normalize(c['question'])
            if c['case_id'] in ids or q in questions or families.setdefault(c['family'], split) != split:
                raise ValueError('Duplicate case, question or cross-split family')
            ids.add(c['case_id']); questions.add(q)
            spans = c['expected_evidence']
            if c['answerable'] != bool(spans) or c['answerable'] != bool(c['expected_answer']):
                raise ValueError('Inconsistent answerability labels')
            if set(c['expected_sources']) != {s['source'] for s in spans}:
                raise ValueError('Source/evidence mismatch')
            for span in spans:
                source = folder / span['source']
                if source.parent != folder or not source.is_file() or not normalize(span['text']):
                    raise ValueError('Invalid evidence source or empty span')
                key = (span['source'], normalize(span['text']))
                if evidence_splits.setdefault(key, split) != split:
                    raise ValueError('Cross-split evidence leakage')
                if normalize(span['text']) not in normalize(source.read_text(encoding='utf-8')):
                    raise ValueError(f'Evidence not in source: {c["case_id"]}')
        data[split] = cases
    return data


def model_paths(args, output):
    from huggingface_hub import snapshot_download
    locked = json_read(args.model_lock) if args.model_lock else None
    resolved = {}
    paths = {}
    for name, repo in [('embedding', EMBEDDING), ('reranker', RERANKER)]:
        revision = locked[name]['revision'] if locked else None
        if locked and (locked[name]['repo_id'] != repo or not re.fullmatch(r'[0-9a-f]{40}', revision)):
            raise ValueError(f'Invalid locked revision for {name}')
        path = Path(snapshot_download(repo_id=repo, revision=revision,
            cache_dir=str(args.cache_dir.resolve()),
            allow_patterns=['*.json', '*.txt', '*.model', '*.safetensors', 'pytorch_model.bin', '*.vocab', '*.tiktoken']))
        if not re.fullmatch(r'[0-9a-f]{40}', path.name) or (revision and path.name != revision):
            raise RuntimeError(f'Cannot resolve immutable model revision: {repo}')
        resolved[name] = {'repo_id': repo, 'revision': path.name}
        paths[name] = path
    json_write(output / 'model-lock.json', resolved)
    return paths, resolved


def summarize(rows, ks):
    result = {'case_count': len(rows), 'answerable_count': sum(r['answerable'] for r in rows), 'metrics': {}}
    for k in ks:
        ms = [r['metrics'][str(k)] for r in rows if r['answerable']]
        result['metrics'][str(k)] = {key: {'mean': mean(v[key] for v in ms),
            'bootstrap_95_ci': bootstrap_ci([v[key] for v in ms])} for key in ms[0]} if ms else {}
    times = [r['retrieval_ms'] for r in rows]
    result['latency_ms'] = {'mean': mean(times), 'p50': percentile(times,.5), 'p95': percentile(times,.95), 'p99': percentile(times,.99)}
    result['qa'] = qa_metrics([r for r in rows if 'qa_status' in r])
    return result


def git_value(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()


def run(args, cases_by_split, output):
    if args.qa and not (os.getenv('DEEPSEEK_API_KEY') or os.getenv('LLM_API_KEY')):
        raise RuntimeError('QA requires a configured DEEPSEEK_API_KEY or LLM_API_KEY; no silent skips')
    if args.smoke and args.qa:
        raise ValueError('Smoke does not call a real language model')
    # Set runtime and model options before importing any UKP modules.
    os.environ['EMBEDDING_MODEL'] = EMBEDDING
    os.environ['UKP_RETRIEVAL_LOG_RAW_QUERY'] = 'false'
    os.environ['UKP_AUTO_GAP_FEEDBACK'] = 'false'
    with tempfile.TemporaryDirectory(prefix='ukp-eval-', ignore_cleanup_errors=True) as runtime:
        os.environ['UKP_DATA_DIR'] = runtime
        from config import DOCUMENTS_DIR, settings
        from core import vector_store, rerank, rag
        from core.document_loader import load_documents
        from core.text_splitter import split_documents
        from core.retriever import retrieve, tokens
        from core.rules import DEFAULT
        from langchain_core.embeddings import Embeddings
        if args.smoke:
            class DeterministicEmbedder(Embeddings):
                def embed_query(self, text):
                    v = [0.0] * 64
                    for token in tokens(text):
                        v[int(hashlib.sha256(token.encode()).hexdigest(), 16) % len(v)] += 1
                    norm = math.sqrt(sum(x*x for x in v)) or 1
                    return [x / norm for x in v]
                def embed_documents(self, texts):
                    return [self.embed_query(text) for text in texts]
            class DeterministicReranker:
                def predict(self, pairs):
                    return [len(set(tokens(a)) & set(tokens(b))) for a,b in pairs]
            embedding, ranker = DeterministicEmbedder(), DeterministicReranker()
            models = {'embedding': 'deterministic-smoke-only', 'reranker': 'deterministic-smoke-only'}
        else:
            from langchain_huggingface import HuggingFaceEmbeddings
            from sentence_transformers import CrossEncoder
            paths, models = model_paths(args, output)
            embedding = HuggingFaceEmbeddings(model_name=str(paths['embedding']), model_kwargs={'device':'cpu'}, encode_kwargs={'normalize_embeddings':True})
            ranker = CrossEncoder(str(paths['reranker']), device='cpu')
        folder = ROOT / 'docs/eval_corpus' / ('smoke' if args.smoke else 'internal')
        for doc in sorted(folder.glob('*.md')):
            shutil.copyfile(doc, DOCUMENTS_DIR / doc.name)
        splits = ('smoke',) if args.smoke else SPLITS
        cases = [(split, c) for split in splits for c in cases_by_split[split]]
        kb = settings.knowledge_base
        chunks = split_documents(load_documents(DOCUMENTS_DIR, kb))
        for _, case in cases:
            for span in case['expected_evidence']:
                if not any(d.metadata['source'] == span['source'] and normalize(span['text']) in normalize(d.page_content) for d in chunks):
                    raise ValueError(f'Evidence span cannot be matched to any chunk: {case["case_id"]}')
        ks = (1,3,5)
        manifest = {'schema_version':1, 'status':'running', 'git_commit':git_value('rev-parse','HEAD'),
            'git_dirty':bool(git_value('status','--porcelain')), 'dataset_manifest_sha256':digest(ROOT/'benchmarks/dataset_manifest.json'),
            'dataset_files':json_read(ROOT/'benchmarks/dataset_manifest.json')['files'], 'scope':'smoke_test_doubles' if args.smoke else 'internal_synthetic_same_distribution',
            'models':models,'python':sys.version,'platform':platform.platform(),'cpu':platform.processor() or platform.machine(),
            'logical_cpus':os.cpu_count(),'device':'cpu','memory_bytes':None,'gpu_used':False,
            'dependencies':{d.metadata['Name']:d.version for d in importlib.metadata.distributions() if d.metadata['Name']},
            'chunk_size':settings.chunk_size,'chunk_overlap':settings.chunk_overlap,'chunks':len(chunks),'documents':len(list(folder.glob('*.md'))),
            'top_k':list(ks),'candidate_count':20,'rrf_k':60,'hybrid_weights':[1,1], 'routing':'existing adaptive pipeline; no approved Wiki claims seeded',
            'rules':DEFAULT,'seed':SEED,'concurrency':1,'warmup_per_mode':1,'case_order':'development, validation, holdout; fixed file order', 'bootstrap_seed':SEED,'bootstrap_repetitions':1000,'warmup_question':'UKP benchmark warmup query',
            'latency_scope':'warm process and model; one retrieval per case and mode, including strategy logging; no generation or indexing',
            'cache':'fresh isolated index; model weights may be cached; one warm-up per mode', 'qa_enabled':args.qa,'qa_split':'holdout' if args.qa else None,
            'qa_provider':('OpenAI-compatible' if os.getenv('LLM_API_BASE') else 'DeepSeek') if args.qa else None,'qa_model':os.getenv('LLM_MODEL',settings.llm_model) if args.qa else None,
            'qa_temperature':0 if args.qa else None,'semantic_judge':'not_run; claim-level validation deferred', 'started_at':datetime.now(timezone.utc).isoformat()}
        try:
            import psutil
            manifest['memory_bytes'] = psutil.virtual_memory().total
        except ImportError:
            if hasattr(os, 'sysconf'):
                manifest['memory_bytes'] = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
            elif sys.platform == 'win32':
                import ctypes
                buf = (ctypes.c_ulonglong * 8)()
                buf[0] = ctypes.sizeof(buf)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(buf)):
                    manifest['memory_bytes'] = buf[1]
        order = list(MODES)
        random.Random(SEED).shuffle(order)
        manifest['mode_order'] = order
        json_write(output/'manifest.json',manifest)
        rows = []
        with patch.object(vector_store,'get_embeddings',return_value=embedding), patch.object(rerank,'get_reranker',return_value=ranker):
            start = time.perf_counter()
            manifest['index_result'] = vector_store.sync_documents(chunks,kb)
            manifest['index_build_ms'] = (time.perf_counter()-start)*1000
            for mode_name in order:
                mode, use_rerank = MODES[mode_name]
                def search(q):
                    return retrieve(q,kb,top_k=max(ks),mode=mode,rerank_enabled=use_rerank,candidate_count=20,rerank_model=RERANKER)
                search(manifest['warmup_question'])
                for split, case in cases:
                    started = time.perf_counter()
                    hits = search(case['question'])
                    elapsed = (time.perf_counter()-started)*1000
                    row = {'case_id':case['case_id'],'split':split,'category':case['category'],'domain':case['domain'],'mode':mode_name,
                           'answerable':case['answerable'],'retrieval_ms':elapsed,'metrics':{str(k):retrieval_metrics(case,hits,k) for k in ks},
                           'results':[{'source':h['metadata']['source'],'chunk_id':h['metadata']['chunk_id'],'content':h['content']} for h in hits]}
                    if args.qa and split=='holdout':
                        # Reuse exactly the measured candidate context, not another potentially different retrieval.
                        with patch.object(rag,'retrieve',return_value=hits):
                            answer = rag.answer_question(case['question'],kb,top_k=max(ks),mode=mode,rerank_enabled=use_rerank,candidate_count=20,rerank_model=RERANKER)
                        status = answer['status']
                        if status not in {'success','no_evidence','invalid_citation'}:
                            raise RuntimeError(f'Unexpected answer status: {status}')
                        cited = {int(i) for i in re.findall(r'\[(\d+)\]',answer['answer'])}
                        row.update(qa_status=status,answer=answer['answer'],citation_ids_valid=bool(cited) and cited.issubset(set(range(1,len(hits)+1))))
                    rows.append(row)
                    with (output/'per_case_results.jsonl').open('a',encoding='utf-8') as stream:
                        stream.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n')
                print(f'{mode_name}: {len(cases)} cases completed',flush=True)
        if args.smoke and (len(rows) != len(MODES)*len(cases) or any(r['answerable'] and r['metrics']['5']['full_evidence'] != 1 for r in rows)):
            raise AssertionError('Smoke did not retrieve the fixture evidence in every mode')
        metrics = {scope:{mode:summarize([r for r in rows if r['mode']==mode and (scope=='all' or r['split']==scope)],ks) for mode in MODES} for scope in ('all',*splits)}
        failures = [r for r in rows if (r['answerable'] and not r['metrics']['5']['full_evidence']) or ('qa_status' in r and ((r['answerable'] and r['qa_status']!='success') or (not r['answerable'] and r['qa_status']!='no_evidence')))]
        json_write(output/'metrics.json',metrics)
        json_write(output/'failed_cases.json',failures)
        lines = ['# UKP evaluation run','',f"Scope: {manifest['scope']}; commit: `{manifest['git_commit']}`.",'No independent blind review or external-corpus generalization claim. Source-ranked metrics exclude unanswerable cases. Latency is machine-specific.','']
        for scope in metrics:
            lines.extend([f'## {scope} — retrieval @5','', '| Mode | Recall@5 | Hit@5 | Full evidence@5 | MRR@5 | nDCG@5 | P50 ms | P95 ms |','|---|---:|---:|---:|---:|---:|---:|---:|'])
            for mode,m in metrics[scope].items():
                vals=m['metrics']['5']; lat=m['latency_ms']
                lines.append('| '+mode+' | '+' | '.join(f"{vals[key]['mean']:.4f}" for key in ['recall','hit','full_evidence','mrr','ndcg'])+f" | {lat['p50']:.2f} | {lat['p95']:.2f} |")
            lines.append('')
        if args.qa:
            lines.extend(['## Holdout — application QA status','', '| Mode | Correct refusal | False refusal | Citation ID gate pass | Invalid citation blocks |','|---|---:|---:|---:|---:|'])
            for mode, entry in metrics['holdout'].items():
                q = entry['qa']
                def fmt(value):
                    return 'N/A' if value is None else f'{value:.4f}'
                lines.append(f"| {mode} | {fmt(q['correct_refusal_rate'])} | {fmt(q['false_refusal_rate'])} | {fmt(q['citation_id_gate_pass_rate'])} | {q['invalid_citation_blocks']} |")
            lines.append('')
        lines.append('QA (if enabled) is application refusal/citation-ID status only, not semantic answer accuracy. See metrics.json for confidence intervals and exact denominators.')
        (output/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
        manifest['status']='complete'; manifest['finished_at']=datetime.now(timezone.utc).isoformat()
        json_write(output/'manifest.json',manifest)
        print((output/'report.md').read_text(encoding='utf-8'))
        print('RESULT_DIR:',output)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--suite',choices=['smoke','all'],default='all')
    p.add_argument('--validate-only',action='store_true')
    p.add_argument('--qa',action='store_true',help='Run real generation on all 28 holdout cases per mode (up to 140 logical calls; provider retries may add calls).')
    p.add_argument('--cache-dir',type=Path,default=ROOT/'models/benchmark-cache')
    p.add_argument('--model-lock',type=Path)
    p.add_argument('--output',type=Path)
    args=p.parse_args(); args.smoke=args.suite=='smoke'
    cases=validate_dataset()
    print('DATASET VALIDATED:', {k:len(v) for k,v in cases.items()},flush=True)
    if args.validate_only:
        return
    output=(args.output or ROOT/'benchmarks/runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S-%fZ')).resolve()
    output.mkdir(parents=True,exist_ok=False)
    try:
        run(args,cases,output)
    except Exception as exc:
        json_write(output/'failure.json',{'error_type':type(exc).__name__,'status':'failed'})
        raise


if __name__=='__main__':
    main()
