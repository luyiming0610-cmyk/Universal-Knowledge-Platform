# UKP evaluation run

Scope: internal_synthetic_same_distribution; commit: `7d1dbcb967a4ea584b3059e3ad6e15a347a2c2f9`.
No independent blind review or external-corpus generalization claim. Source-ranked metrics exclude unanswerable cases. Latency is machine-specific.

## all — retrieval @5

| Mode | Recall@5 | Hit@5 | Full evidence@5 | MRR@5 | nDCG@5 | P50 ms | P95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| vector | 0.9627 | 0.9851 | 0.9104 | 0.8368 | 0.8616 | 12.17 | 14.05 |
| bm25 | 0.9925 | 1.0000 | 0.9851 | 0.9627 | 0.9652 | 10.55 | 10.76 |
| hybrid | 0.9925 | 1.0000 | 0.9851 | 0.9403 | 0.9487 | 24.66 | 26.28 |
| hybrid_rerank | 1.0000 | 1.0000 | 1.0000 | 0.9701 | 0.9736 | 1218.10 | 1262.21 |
| query_aware | 0.9925 | 1.0000 | 0.9851 | 0.9179 | 0.9326 | 28.41 | 33.49 |

## development — retrieval @5

| Mode | Recall@5 | Hit@5 | Full evidence@5 | MRR@5 | nDCG@5 | P50 ms | P95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| vector | 0.9545 | 1.0000 | 0.9091 | 0.8747 | 0.8790 | 12.22 | 14.62 |
| bm25 | 0.9848 | 1.0000 | 0.9697 | 0.9848 | 0.9747 | 10.57 | 10.80 |
| hybrid | 0.9848 | 1.0000 | 0.9697 | 0.9545 | 0.9499 | 24.89 | 26.28 |
| hybrid_rerank | 1.0000 | 1.0000 | 1.0000 | 0.9848 | 0.9806 | 1218.71 | 1255.97 |
| query_aware | 0.9848 | 1.0000 | 0.9697 | 0.9242 | 0.9284 | 29.01 | 31.31 |

## validation — retrieval @5

| Mode | Recall@5 | Hit@5 | Full evidence@5 | MRR@5 | nDCG@5 | P50 ms | P95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| vector | 0.9000 | 0.9000 | 0.9000 | 0.8500 | 0.8631 | 11.43 | 13.59 |
| bm25 | 1.0000 | 1.0000 | 1.0000 | 0.9500 | 0.9631 | 10.59 | 11.14 |
| hybrid | 1.0000 | 1.0000 | 1.0000 | 0.9000 | 0.9262 | 24.72 | 30.99 |
| hybrid_rerank | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1203.08 | 1270.88 |
| query_aware | 1.0000 | 1.0000 | 1.0000 | 0.9000 | 0.9262 | 27.05 | 28.79 |

## holdout — retrieval @5

| Mode | Recall@5 | Hit@5 | Full evidence@5 | MRR@5 | nDCG@5 | P50 ms | P95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| vector | 1.0000 | 1.0000 | 0.9167 | 0.7792 | 0.8370 | 12.19 | 13.73 |
| bm25 | 1.0000 | 1.0000 | 1.0000 | 0.9375 | 0.9531 | 10.50 | 10.59 |
| hybrid | 1.0000 | 1.0000 | 1.0000 | 0.9375 | 0.9565 | 24.12 | 25.76 |
| hybrid_rerank | 1.0000 | 1.0000 | 1.0000 | 0.9375 | 0.9531 | 1218.65 | 1262.21 |
| query_aware | 1.0000 | 1.0000 | 1.0000 | 0.9167 | 0.9411 | 28.10 | 36.28 |

QA (if enabled) is application refusal/citation-ID status only, not semantic answer accuracy. See metrics.json for confidence intervals and exact denominators.
