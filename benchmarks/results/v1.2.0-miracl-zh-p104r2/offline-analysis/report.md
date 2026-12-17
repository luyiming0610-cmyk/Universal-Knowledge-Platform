# MIRACL-zh P104-R2 离线深度分析

Run ID：`miracl-zh-v1.2-240x5-frozen-a-p104r2-20261216-01`；输入 240 queries × 5 modes = 1,200 条，失败 0。
Git：`13baa25ed7656cc35261308dd001320dea1c02fc`；dirty tree：`True`。
原指标重算最大绝对误差：`0.0`（阈值 1e-9）。

## 已验证事实

- 输入文件 SHA-256 与 manifest/run-manifest 一致；1200 个 query/mode 组合唯一且全部成功。
- 指标采用每 Query 宏平均。原有七项指标及配对 Bootstrap CI 与 metrics.json 对齐。
- 完整的各 split、各模式指标与 95% CI 见 summary.json；逐 Query 指标见 per_query_metrics.csv。
- win_tie_loss.csv 给出三组对比、三个指标、四个 split 的 Win/Tie/Loss 与配对均值差 CI。
- representative_examples.md 仅列已保存的排名变化和 qrels 等级。

## 统计推断

- 所有 CI 为 Query 级配对 Bootstrap（10,000 次；seed=20261215）。它们描述此闭池样本中的抽样不确定性。
- Dev、Val、Holdout 的均值与趋势可在 summary.json 对照；Holdout qrels 已进入共享 55,129 候选池，因而不是全语料盲测。

| Split | Vector nDCG@10 | Hybrid RRF | Hybrid Rerank | Query Aware |
|---|---:|---:|---:|---:|
| all | 0.4673 | 0.4509 | 0.7470 | 0.4499 |
| development | 0.4799 | 0.4453 | 0.7481 | 0.4524 |
| validation | 0.4238 | 0.4270 | 0.7345 | 0.4050 |
| holdout | 0.4855 | 0.4861 | 0.7572 | 0.4897 |

- Hybrid Rerank 在 Dev、Val、Holdout 的 nDCG@10 均高于上述三种对照模式。Hybrid RRF 相对 Vector 在 Dev 较低，在 Val 与 Holdout 略高；趋势不完全一致。

## 延迟与工程推测

- latency_analysis.json 使用正式 per-case latency_ms，排除 warmup，并列出各模式 Mean/P50/P95/Min/Max。
- Hybrid Rerank 减 Hybrid RRF 的差值是端到端增量耗时，不等同于纯 Cross-Encoder 耗时。
- BM25 正式平均延迟 31.605s；Hybrid Rerank 对 Hybrid RRF 的平均端到端增量 4.083s。
- core/keyword_index.py 的 get_scores、全量排序、最终候选分词和有过滤时重建 BM25 均可能增加耗时；没有阶段计时，不能定量归因，也不能承诺 Top-20/30 耗时。

## 无法验证项

- 路由分支计数：`NOT RECOVERABLE FROM EXISTING ARTIFACTS`。core.adaptive.choose() depends on core.retriever.tokens(), which uses jieba.lcut; the result artifacts do not record the branch or tokenization output. No runtime tokenizer/model call is permitted in this audit.
- 阶段级耗时字段：[]；无法从现有记录分离纯重排耗时。

本实验是 MIRACL-zh 的 240-query closed-pool 子集，不是官方 Leaderboard 成绩，亦非完整 4,934,368 条语料检索。
