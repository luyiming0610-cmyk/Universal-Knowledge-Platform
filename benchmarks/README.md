# Reproducible internal retrieval baseline

The historical V1 five-question fixture is **not** reproduced here: its original four source documents were not included in the V1 release. This is a new synthetic corpus (20 source documents, 80 questions), not historical customer data. Documents and questions were prepared with the same assistant; there has not been an independent blinded human review. Treat the results as an internal controlled same-distribution baseline, not proof of generalization. The dataset manifest freezes source and label hashes; any correction requires a new explicitly versioned dataset, not silent changes after inspecting holdout results.

- Development 40, validation 12, holdout 28. Fact/evidence families are assigned to one split; all modes search the same complete corpus. Holdout is not an unseen-corpus test. The two-case smoke corpus is separate.
- `expected_sources` is document-level relevance; `expected_evidence` lists required spans. Each span must occur in the original source and in an actual generated chunk. Matching uses NFKC, case folding and removal of whitespace. Exact spans are not semantic equivalence judgments.
- At K=1,3,5, use the first K **chunks** in ranked order. A source can contribute once (duplicate chunks consume rank positions). Hit = any expected source, Recall = distinct expected sources retrieved / all expected sources, Precision = distinct relevant sources / K, MRR = reciprocal rank of first relevant chunk, nDCG = discounted binary first occurrence relevance / ideal distinct source ranking. Full-Evidence = all required spans in correctly sourced chunks, Span Recall = fraction of required spans retrieved. Unanswerable cases do not contribute to retrieval quality aggregates; latency includes them. Bootstrap intervals are descriptive per-case resamples (1,000; fixed seed), not a claim of statistical superiority; related questions are not independent.
- Optional QA on the 28 holdout cases in each of five modes (up to 140 logical generation calls; provider retries may add calls). Report application `no_evidence` statuses as refusals and `invalid_citation` separately. Citation gate pass rate = valid successful ID-checked responses / non-refusal attempts, including blocked invalid citations. No claim-level verification, semantic judge, or unsupported-answer metric is asserted; these remain planned for V1.3. An answerable label alone does not prove a generated answer is correct. This uses synthetic context only but calls the configured external provider; charges may apply.

```powershell
python scripts/reproduce_eval.py --validate-only
python scripts/reproduce_eval.py --suite smoke
python scripts/reproduce_eval.py --suite all
# Optional actual generation/refusal evaluation (requires configured model credentials)
python scripts/reproduce_eval.py --suite all --qa
# Reuse the exact model revisions from a previous run
python scripts/reproduce_eval.py --suite all --model-lock benchmarks/runs/RUN_ID/model-lock.json
```

Smoke runs real UKP indexing/retrieval code with deterministic embedding/reranking doubles, not a model benchmark. Full runs require actual CPU embedding and Cross-Encoder snapshots; download/inference failure fails the run. The local runtime is isolated in a temporary directory, independent of user knowledge bases. The cache may be reused (`--cache-dir`); on Windows temporary synthetic Chroma files may remain locked until process exit. `benchmarks/runs/` is ignored; copy only reviewed completed run artifacts to a tracked results location for release. Manifests record actual Git SHA, dirty state, model snapshot revisions, parameters, dataset hashes, hardware, dependency versions, run order and warm-cache conditions. Exact latencies are not guaranteed on other machines. Do not publish smoke numbers or incomplete runs as real model results.

The fixture-only V1/P0-B Wiki regression observed 24 vs 2 mocked collection calls (91.7% fewer) with identical output. This is a call-count result, not a real ChromaDB latency measurement.

## Published local baseline

See [P0-C local results](results/p0-c-local/report.md). Reproduce retrieval with the frozen model revisions after installing the locked environment: `uv run --no-sync python scripts/reproduce_eval.py --suite all --model-lock benchmarks/model-lock.json`. The archived P0-C manifest identifies the pre-lock dependency environment. Raw generated QA answer text is not published; QA statuses are preserved.

## Published V1.2 external closed-pool evaluation

See [MIRACL-zh report](results/v1.2.0-miracl-zh-p104r2/report.md), [public artifact verification](../docs/V1.2_EXTERNAL_BENCHMARK.md) and [original versus published hashes](results/v1.2.0-miracl-zh-p104r2/publication-manifest.json). The frozen source index is not distributed. The 393-query full-corpus BM25 anchor is not reproduced.
