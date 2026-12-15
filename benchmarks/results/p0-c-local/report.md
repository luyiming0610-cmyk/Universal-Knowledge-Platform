# UKP evaluation run

Scope: internal_synthetic_same_distribution; commit: `654533bdd264dbd906c46337b2d15a260c037503`.
No independent blind review or external-corpus generalization claim. Source-ranked metrics exclude unanswerable cases. Latency is machine-specific.

## all — retrieval @5

| Mode | Recall@5 | Hit@5 | Full evidence@5 | MRR@5 | nDCG@5 | P50 ms | P95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| vector | 0.9627 | 0.9851 | 0.9104 | 0.8368 | 0.8616 | 24.10 | 26.88 |
| bm25 | 0.9925 | 1.0000 | 0.9851 | 0.9627 | 0.9652 | 19.30 | 22.24 |
| hybrid | 0.9925 | 1.0000 | 0.9851 | 0.9403 | 0.9487 | 43.39 | 48.08 |
| hybrid_rerank | 1.0000 | 1.0000 | 1.0000 | 0.9701 | 0.9736 | 1259.46 | 1341.18 |
| query_aware | 0.9925 | 1.0000 | 0.9851 | 0.9179 | 0.9326 | 58.90 | 69.35 |

## development — retrieval @5

| Mode | Recall@5 | Hit@5 | Full evidence@5 | MRR@5 | nDCG@5 | P50 ms | P95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| vector | 0.9545 | 1.0000 | 0.9091 | 0.8747 | 0.8790 | 23.69 | 26.82 |
| bm25 | 0.9848 | 1.0000 | 0.9697 | 0.9848 | 0.9747 | 19.30 | 21.51 |
| hybrid | 0.9848 | 1.0000 | 0.9697 | 0.9545 | 0.9499 | 43.82 | 48.22 |
| hybrid_rerank | 1.0000 | 1.0000 | 1.0000 | 0.9848 | 0.9806 | 1237.71 | 1331.55 |
| query_aware | 0.9848 | 1.0000 | 0.9697 | 0.9242 | 0.9284 | 58.30 | 62.53 |

## validation — retrieval @5

| Mode | Recall@5 | Hit@5 | Full evidence@5 | MRR@5 | nDCG@5 | P50 ms | P95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| vector | 0.9000 | 0.9000 | 0.9000 | 0.8500 | 0.8631 | 22.66 | 28.24 |
| bm25 | 1.0000 | 1.0000 | 1.0000 | 0.9500 | 0.9631 | 19.47 | 24.05 |
| hybrid | 1.0000 | 1.0000 | 1.0000 | 0.9000 | 0.9262 | 43.32 | 46.92 |
| hybrid_rerank | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1259.16 | 1310.02 |
| query_aware | 1.0000 | 1.0000 | 1.0000 | 0.9000 | 0.9262 | 59.70 | 63.04 |

## holdout — retrieval @5

| Mode | Recall@5 | Hit@5 | Full evidence@5 | MRR@5 | nDCG@5 | P50 ms | P95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| vector | 1.0000 | 1.0000 | 0.9167 | 0.7792 | 0.8370 | 24.67 | 29.40 |
| bm25 | 1.0000 | 1.0000 | 1.0000 | 0.9375 | 0.9531 | 19.03 | 25.22 |
| hybrid | 1.0000 | 1.0000 | 1.0000 | 0.9375 | 0.9565 | 42.46 | 48.08 |
| hybrid_rerank | 1.0000 | 1.0000 | 1.0000 | 0.9375 | 0.9531 | 1274.99 | 1369.58 |
| query_aware | 1.0000 | 1.0000 | 1.0000 | 0.9167 | 0.9411 | 61.54 | 70.48 |

## Holdout — application QA status

| Mode | Correct refusal | False refusal | Citation ID gate pass | Invalid citation blocks |
|---|---:|---:|---:|---:|
| vector | 0.2500 | 0.0000 | 1.0000 | 0 |
| bm25 | 0.2500 | 0.0000 | 1.0000 | 0 |
| hybrid | 0.2500 | 0.0000 | 1.0000 | 0 |
| hybrid_rerank | 0.5000 | 0.0000 | 1.0000 | 0 |
| query_aware | 0.0000 | 0.0000 | 1.0000 | 0 |

QA (if enabled) is application refusal/citation-ID status only, not semantic answer accuracy. See metrics.json for confidence intervals and exact denominators.

Published case files omit free-form external model answers; QA status and citation-ID checks are retained. This run predates the V1.1 dependency lock.
