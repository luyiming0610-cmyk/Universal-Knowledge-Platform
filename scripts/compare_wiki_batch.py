"""Measure V1 and current lookup against exactly the same counting fixture.

No real user data, embedding model, or ChromaDB index is used. Call counts are
observed from the fixture; elapsed time measures Python/SQLite/mock work only.
"""
import importlib.util
import json
import os
import tempfile
import subprocess
import sys
import time
import types
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import chromadb
    from core import adaptive
    from core.wiki_evidence import EvidenceLookup
    spec = importlib.util.spec_from_file_location('batch_fixture', ROOT / 'tests/test_p0_wiki_batch.py')
    fixture_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture_module)
    base = '13983b19bada01be2f076ed86c975e5e7e24e04d'
    source = subprocess.check_output(['git', 'show', f'{base}:core/adaptive.py'], cwd=ROOT).decode('utf-8-sig')
    legacy = types.ModuleType('legacy_adaptive')
    exec(compile(source, 'v1_adaptive.py', 'exec'), legacy.__dict__)
    results = {}
    outputs = {}
    for name, module in [('v1', legacy), ('p0_b', adaptive)]:
        fixture = fixture_module.WikiBatchTests()
        fixture.setUp()
        try:
            collection = fixture.collection
            filters = {'category': 'spec'}
            with patch.object(module, 'tokens', lambda text: text.lower().split()), patch.object(chromadb, 'PersistentClient') as client:
                client.return_value.get_collection.return_value = collection
                started = time.perf_counter()
                if name == 'v1':
                    wiki = module.approved_wiki('payload', 'a', 100, filters)
                    mapped = module.resolve_wiki_evidence('a', wiki, filters)
                else:
                    lookup = EvidenceLookup(collection, 'a', filters)
                    wiki = module.approved_wiki('payload', 'a', 100, filters, lookup)
                    mapped = module.resolve_wiki_evidence('a', wiki, filters, lookup)
                elapsed = (time.perf_counter() - started) * 1000
            results[name] = {'collection_get_calls': len(collection.calls), 'wiki_records': len(wiki),
                             'mapped_chunks': len(mapped), 'fixture_elapsed_ms': round(elapsed, 3)}
            outputs[name] = (wiki, mapped)
        finally:
            fixture.doCleanups()
    if outputs['v1'] != outputs['p0_b']:
        raise AssertionError('Fixture output differs; inspect evidence and ordering')
    if results['p0_b']['collection_get_calls'] >= results['v1']['collection_get_calls']:
        raise AssertionError('Fixture did not demonstrate reduced calls')
    print(json.dumps({'baseline_commit': base, 'fixture_only': True,
                      'same_output': True, 'results': results}, indent=2))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix="ukp-batch-probe-") as directory:
        os.environ["UKP_DATA_DIR"] = directory
        main()
