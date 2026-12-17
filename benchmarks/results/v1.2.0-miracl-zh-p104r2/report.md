# UKP MIRACL-zh external retrieval benchmark

- Run: `miracl-zh-v1.2-240x5-frozen-a-p104r2-20261216-01`
- Commit: `13baa25ed7656cc35261308dd001320dea1c02fc`
- Scope: 240-query closed-pool subset; not an official MIRACL leaderboard result.
- Retrieval implementation: production `core.retriever.retrieve()`.
- No LLM calls; all five modes use the same frozen 55,129-passage pool.
- Latency: warm-cache, single-process, concurrency=1; machine-specific.

## Primary metrics

| Split | Mode | nDCG@10 (95% CI) | MRR@10 (95% CI) | Recall@100 (95% CI) |
|---|---|---:|---:|---:|
| all | vector | 0.4673 (0.4250–0.5089) | 0.4617 (0.4116–0.5119) | 0.8917 (0.8565–0.9243) |
| all | bm25 | 0.3072 (0.2669–0.3485) | 0.3051 (0.2592–0.3524) | 0.7691 (0.7219–0.8151) |
| all | hybrid_rrf | 0.4509 (0.4094–0.4926) | 0.4308 (0.3834–0.4795) | 0.9589 (0.9358–0.9780) |
| all | hybrid_rerank | 0.7470 (0.7102–0.7830) | 0.7450 (0.6994–0.7895) | 0.9589 (0.9358–0.9780) |
| all | query_aware_rule_routing | 0.4499 (0.4085–0.4911) | 0.4383 (0.3892–0.4879) | 0.9497 (0.9251–0.9710) |
| holdout | vector | 0.4855 (0.4078–0.5619) | 0.4802 (0.3852–0.5788) | 0.9056 (0.8417–0.9611) |
| holdout | bm25 | 0.2851 (0.2114–0.3613) | 0.2632 (0.1857–0.3463) | 0.7917 (0.6972–0.8806) |
| holdout | hybrid_rrf | 0.4861 (0.4078–0.5648) | 0.4512 (0.3596–0.5486) | 0.9639 (0.9278–0.9917) |
| holdout | hybrid_rerank | 0.7572 (0.6889–0.8240) | 0.7564 (0.6675–0.8419) | 0.9639 (0.9278–0.9917) |
| holdout | query_aware_rule_routing | 0.4897 (0.4135–0.5676) | 0.4753 (0.3772–0.5768) | 0.9472 (0.8972–0.9889) |

## Latency

| Mode | P50 ms | P95 ms | Mean ms |
|---|---:|---:|---:|
| vector | 272.06 | 299.22 | 285.49 |
| bm25 | 31005.42 | 32049.58 | 31605.49 |
| hybrid_rrf | 31115.88 | 32222.35 | 31673.96 |
| hybrid_rerank | 35267.43 | 36892.23 | 35757.00 |
| query_aware_rule_routing | 31055.60 | 32435.58 | 31817.61 |

## Paired differences versus vector

The intervals below are paired query-level bootstrap intervals for the mean metric difference.

| Split | Mode | Δ nDCG@10 (95% CI) | Δ MRR@10 (95% CI) | Δ Recall@100 (95% CI) |
|---|---|---:|---:|---:|
| all | bm25 | -0.1601 (-0.2159–-0.1045) | -0.1566 (-0.2185–-0.0959) | -0.1225 (-0.1820–-0.0638) |
| all | hybrid_rrf | -0.0164 (-0.0609–+0.0275) | -0.0309 (-0.0819–+0.0206) | +0.0672 (+0.0327–+0.1028) |
| all | hybrid_rerank | +0.2797 (+0.2357–+0.3242) | +0.2833 (+0.2300–+0.3383) | +0.0672 (+0.0327–+0.1028) |
| all | query_aware_rule_routing | -0.0174 (-0.0556–+0.0216) | -0.0233 (-0.0725–+0.0258) | +0.0581 (+0.0229–+0.0936) |
| holdout | bm25 | -0.2004 (-0.2930–-0.1058) | -0.2169 (-0.3192–-0.1135) | -0.1139 (-0.2153–-0.0153) |
| holdout | hybrid_rrf | +0.0006 (-0.0688–+0.0679) | -0.0290 (-0.1026–+0.0435) | +0.0583 (+0.0181–+0.1097) |
| holdout | hybrid_rerank | +0.2716 (+0.1825–+0.3551) | +0.2762 (+0.1614–+0.3888) | +0.0583 (+0.0181–+0.1097) |
| holdout | query_aware_rule_routing | +0.0041 (-0.0596–+0.0670) | -0.0049 (-0.0818–+0.0736) | +0.0417 (-0.0069–+0.0972) |

## Full-corpus BM25 anchor

- Status: `paper_reference_only_not_reproduced`.
- MIRACL paper reference: nDCG@10=0.180, Recall@100=0.560.
- These paper values are context only and are not compared numerically with this closed-pool subset.

## Interpretation limits

- The candidate pool contains the union of official train+dev judged docids plus a deterministic random corpus sample.
- The 60-query holdout is selected from official dev and is not used for parameter tuning. However, the shared candidate pool includes all train+dev judged docids (including holdout qrels) to guarantee judged-passage coverage; this is not a blind full-corpus holdout.
- The random sample adds background noise but does not reproduce retrieval over all 4,934,368 passages.
- Frozen Index A was the sole vector index; Index B was retained only for diagnostics. See `index-selection.json`.
- This is a MIRACL-zh 240-query closed-pool subset, not an official MIRACL Leaderboard score or a retrieval result over all 4,934,368 passages.
- No statistical superiority claim is made from this benchmark alone.
