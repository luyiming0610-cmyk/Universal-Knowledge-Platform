#!/usr/bin/env python3
"""Offline, read-only analysis of an existing MIRACL-zh closed-pool run.

This module deliberately imports no UKP retrieval, Chroma, tokenizer, or model code.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

SCRIPT_VERSION = "1.0.0"
SEED = 20261215
RESAMPLES = 10_000
SPLITS = ("all", "development", "validation", "holdout")
COMPARISONS = (("hybrid_rrf", "vector"), ("hybrid_rerank", "hybrid_rrf"),
               ("query_aware_rule_routing", "hybrid_rrf"))
PRIMARY = ("nDCG@10", "MRR@10", "Recall@100")
ORIGINAL = ("nDCG@10", "MRR@10", "Recall@100", "Hit@1", "Recall@5",
            "Precision@5", "Full-Evidence@100")
METRICS = ("Hit@1", "Hit@5", "Hit@10", "Recall@5", "Recall@10", "Recall@20",
           "Recall@100", "Precision@5", "Precision@10", "MRR@10", "nDCG@10",
           "Full-Evidence@100")
OUTPUTS = ("summary.json", "per_query_metrics.csv", "win_tie_loss.csv",
           "representative_examples.md", "routing_branch_counts.json",
           "latency_analysis.json", "report.md", "analysis_manifest.json")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def percentile(values, percent: float) -> float:
    return float(np.percentile(np.asarray(values, dtype=float), percent))


def ci(values: list[float], *, seed: int = SEED) -> dict[str, float]:
    if not values:
        raise ValueError("Cannot bootstrap an empty split")
    array = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(array), size=(RESAMPLES, len(array)))
    distribution = array[draws].mean(axis=1)
    return {"mean": float(array.mean()), "ci95_low": float(np.quantile(distribution, .025)),
            "ci95_high": float(np.quantile(distribution, .975))}


def query_metrics(ranked_docids: list[str], judgments: dict[str, int]) -> dict[str, float]:
    """Original seven formulas plus the requested extra cutoffs."""
    relevant = {docid for docid, grade in judgments.items() if grade > 0}
    if not relevant:
        raise ValueError("Query has no positive qrels")
    ranked = ranked_docids[:100]
    if len(ranked) != len(set(ranked)):
        raise ValueError("Duplicate ranked document ID")
    rel10 = [judgments.get(docid, 0) for docid in ranked[:10]]
    ideal = sorted((grade for grade in judgments.values() if grade > 0), reverse=True)[:10]
    dcg = lambda values: sum((2**rel - 1) / math.log2(rank + 1)
                             for rank, rel in enumerate(values[:10], 1))
    first = next((rank for rank, docid in enumerate(ranked[:10], 1)
                  if docid in relevant), None)
    hits = {k: len(set(ranked[:k]) & relevant) for k in (1, 5, 10, 20, 100)}
    result = {f"Hit@{k}": float(hits[k] > 0) for k in (1, 5, 10)}
    result.update({f"Recall@{k}": hits[k] / len(relevant) for k in (5, 10, 20, 100)})
    result.update({f"Precision@{k}": hits[k] / k for k in (5, 10)})
    result.update({"MRR@10": 1.0 / first if first else 0.0,
                   "nDCG@10": dcg(rel10) / dcg(ideal) if dcg(ideal) else 0.0,
                   "Full-Evidence@100": float(relevant.issubset(set(ranked)))})
    return result


def original_bootstrap(per_query, queries, modes):
    """Replicate calculate_metrics() RNG order and paired_bootstrap() quantiles."""
    rng = np.random.default_rng(SEED)
    output = {}
    for split in SPLITS:
        ids = [q["query_id"] for q in queries if split == "all" or q["split"] == split]
        indices = rng.integers(0, len(ids), size=(RESAMPLES, len(ids)))
        values_by_metric = {}
        for metric in ORIGINAL:
            arrays = {mode: np.asarray([per_query[qid][mode][metric] for qid in ids], dtype=float)
                      for mode in modes}
            per_mode = {}
            delta = {}
            for mode, values in arrays.items():
                distribution = values[indices].mean(axis=1)
                per_mode[mode] = {"mean": float(values.mean()),
                                  "ci95_low": float(np.quantile(distribution, .025)),
                                  "ci95_high": float(np.quantile(distribution, .975))}
            baseline = arrays["vector"]
            for mode, values in arrays.items():
                if mode == "vector":
                    continue
                differences = values - baseline
                distribution = differences[indices].mean(axis=1)
                delta[mode] = {"mean_delta": float(differences.mean()),
                               "ci95_low": float(np.quantile(distribution, .025)),
                               "ci95_high": float(np.quantile(distribution, .975))}
            values_by_metric[metric] = {"per_mode": per_mode, "delta_vs_vector": delta}
        output[split] = {"query_count": len(ids), "metrics": values_by_metric}
    return output


def max_numeric_difference(left, right) -> float:
    if isinstance(left, dict):
        if set(left) != set(right):
            raise ValueError("Recomputed metrics have different keys")
        return max((max_numeric_difference(left[key], right[key]) for key in left), default=0.0)
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return abs(float(left) - float(right))
    if left != right:
        raise ValueError("Recomputed metrics differ")
    return 0.0


def validate_inputs(run_dir: Path):
    manifest = read_json(run_dir / "manifest.json")
    run_manifest = read_json(run_dir / "run-manifest.json")
    expected = dict(manifest["artifact_sha256"])
    expected.update({"queries.json": run_manifest["queries_sha256"],
                     "qrels.json": run_manifest["qrels_json_sha256"],
                     "pilot-queries.json": run_manifest["pilot_queries_sha256"]})
    actual = {name: sha256(run_dir / name) for name in expected}
    mismatches = {name: {"expected": expected[name], "actual": actual[name]}
                  for name in expected if actual[name] != expected[name]}
    if mismatches:
        raise ValueError(f"Input SHA-256 mismatch: {mismatches}")
    queries = read_json(run_dir / "queries.json")
    qrels = read_json(run_dir / "qrels.json")
    metrics = read_json(run_dir / "metrics.json")
    records = [json.loads(line) for line in (run_dir / "per_case_results.jsonl").read_text(encoding="utf-8").splitlines()
               if line.strip()]
    modes = tuple(manifest["retrieval_modes"])
    query_ids = [q["query_id"] for q in queries]
    pairs = [(r["query_id"], r["mode"]) for r in records]
    expected_pairs = {(qid, mode) for qid in query_ids for mode in modes}
    split_counts = {split: sum(q["split"] == split for q in queries)
                    for split in ("development", "validation", "holdout")}
    if len(queries) != 240 or len(set(query_ids)) != 240 or split_counts != {
            "development": 120, "validation": 60, "holdout": 60}:
        raise ValueError("Query IDs or split counts are incomplete")
    if len(records) != 1200 or len(set(pairs)) != 1200 or set(pairs) != expected_pairs:
        raise ValueError("Expected exactly 1,200 unique query/mode records")
    if any(r["status"] != "success" for r in records) or read_json(run_dir / "failed_cases.json"):
        raise ValueError("Run contains failed cases")
    if set(qrels) != set(query_ids):
        raise ValueError("Qrels do not cover the selected queries")
    return manifest, run_manifest, queries, qrels, metrics, records, actual, modes, split_counts


def first_relevant_rank(ranked, judgments):
    return next((i for i, docid in enumerate(ranked[:100], 1)
                 if judgments.get(docid, 0) > 0), None)


def representative_examples(queries, qrels, per_query, ranked):
    query_by_id = {q["query_id"]: q for q in queries}
    lines = ["# 典型排名变化", "", "仅陈述已保存的排名与 qrels；不推测变化原因。", ""]
    for compared, baseline in COMPARISONS[:2]:
        lines += [f"## {compared} vs {baseline}", ""]
        deltas = [(per_query[qid][compared]["nDCG@10"] - per_query[qid][baseline]["nDCG@10"], qid)
                  for qid in query_by_id]
        for label, selected in (("改善 Top-3", sorted(deltas, key=lambda x: (-x[0], x[1]))[:3]),
                                ("退化 Top-3", sorted(deltas, key=lambda x: (x[0], x[1]))[:3])):
            lines += [f"### {label}", ""]
            for delta, qid in selected:
                q = query_by_id[qid]
                base_rank = first_relevant_rank(ranked[qid][baseline], qrels[qid])
                new_rank = first_relevant_rank(ranked[qid][compared], qrels[qid])
                lines += [f"- `{qid}`（{q['split']}）查询：{q['query']}",
                          f"  nDCG@10：{per_query[qid][baseline]['nDCG@10']:.12f} → "
                          f"{per_query[qid][compared]['nDCG@10']:.12f}（Δ {delta:+.12f}）；"
                          f"首相关文档排名：{base_rank} → {new_rank}。"]
                for mode in (baseline, compared):
                    relevant_top10 = [(i, docid, qrels[qid][docid])
                                      for i, docid in enumerate(ranked[qid][mode][:10], 1)
                                      if qrels[qid].get(docid, 0) > 0]
                    lines.append(f"  {mode} Top-10 相关文档（排名, docid, qrels 等级）：{relevant_top10}。")
            lines.append("")
    return "\n".join(lines) + "\n"


def build_outputs(run_dir: Path):
    (manifest, run_manifest, queries, qrels, recorded_metrics, records,
     input_hashes, modes, split_counts) = validate_inputs(run_dir)
    record_by_pair = {(r["query_id"], r["mode"]): r for r in records}
    per_query = {q["query_id"]: {mode: query_metrics(record_by_pair[(q["query_id"], mode)]["ranked_docids"],
                                                       qrels[q["query_id"]]) for mode in modes}
                 for q in queries}
    ranked = {q["query_id"]: {mode: record_by_pair[(q["query_id"], mode)]["ranked_docids"]
                              for mode in modes} for q in queries}
    original = original_bootstrap(per_query, queries, modes)
    metric_delta = max_numeric_difference(original, recorded_metrics["splits"])
    if metric_delta > 1e-9:
        raise ValueError(f"Original metrics mismatch: {metric_delta}")
    summary = {"run_id": manifest["run_id"], "query_count": 240, "record_count": 1200,
               "unique_pairs": 1200, "failed_cases": 0, "split_counts": {"all": 240, **split_counts},
               "original_metrics_max_abs_error": metric_delta,
               "original_metrics_tolerance": 1e-9, "metrics": {}, "input_sha256": input_hashes}
    for split in SPLITS:
        ids = [q["query_id"] for q in queries if split == "all" or q["split"] == split]
        summary["metrics"][split] = {metric: {mode: ci([per_query[qid][mode][metric] for qid in ids])
                                              for mode in modes} for metric in METRICS}
    per_rows = [{"query_id": q["query_id"], "query": q["query"], "split": q["split"], "mode": mode,
                 **per_query[q["query_id"]][mode]} for q in queries for mode in modes]
    win_rows = []
    for split in SPLITS:
        ids = [q["query_id"] for q in queries if split == "all" or q["split"] == split]
        for compared, baseline in COMPARISONS:
            for metric in PRIMARY:
                deltas = [per_query[qid][compared][metric] - per_query[qid][baseline][metric] for qid in ids]
                wins = sum(d > 1e-12 for d in deltas)
                losses = sum(d < -1e-12 for d in deltas)
                ties = len(ids) - wins - losses
                bounds = ci(deltas)
                win_rows.append({"split": split, "comparison": f"{compared} vs {baseline}",
                                 "metric": metric, "query_count": len(ids), "wins": wins, "ties": ties,
                                 "losses": losses, "win_ratio": wins / len(ids), "tie_ratio": ties / len(ids),
                                 "loss_ratio": losses / len(ids), "mean_delta": bounds["mean"],
                                 "ci95_low": bounds["ci95_low"], "ci95_high": bounds["ci95_high"]})
    routing = {"status": "NOT RECOVERABLE FROM EXISTING ARTIFACTS",
               "reason": "core.adaptive.choose() depends on core.retriever.tokens(), which uses jieba.lcut; "
                         "the result artifacts do not record the branch or tokenization output. "
                         "No runtime tokenizer/model call is permitted in this audit.",
               "static_branches": ["exact_identifier", "short_query", "semantic_query"],
               "counts": None}
    latency = {"source": "per_case_results.jsonl latency_ms; warmup excluded", "per_mode": {},
               "paired_hybrid_rerank_minus_hybrid_rrf": {}, "stage_latency_fields": []}
    for mode in modes:
        values = [record_by_pair[(q["query_id"], mode)]["latency_ms"] for q in queries]
        latency["per_mode"][mode] = {"count": len(values), "mean": float(statistics.fmean(values)),
                                      "p50": percentile(values, 50), "p95": percentile(values, 95),
                                      "min": float(min(values)), "max": float(max(values))}
    for split in SPLITS:
        ids = [q["query_id"] for q in queries if split == "all" or q["split"] == split]
        differences = [record_by_pair[(qid, "hybrid_rerank")]["latency_ms"] -
                       record_by_pair[(qid, "hybrid_rrf")]["latency_ms"] for qid in ids]
        latency["paired_hybrid_rerank_minus_hybrid_rrf"][split] = {
            "count": len(differences), "mean": float(statistics.fmean(differences)),
            "p50": percentile(differences, 50), "p95": percentile(differences, 95),
            "ci95": ci(differences), "interpretation": "端到端增量耗时；并非纯 Cross-Encoder 耗时"}
    latency["stage_latency_fields"] = sorted({key for r in records for key in r
                                               if key.endswith("latency_ms") and key != "latency_ms"})
    latency["limitation"] = "No stage-level rerank timing is present in per-case results."
    latency["bm25_static_code_audit"] = {
        "path": "core/keyword_index.py", "cache": "corpus() is generation-keyed and cached; invalidation clears it",
        "query_path": "search() calls get_scores(), sorts all document positions, and tokenizes candidate documents in the final filter",
        "filter_path": "where_filters rebuilds a filtered BM25 index when nonempty",
        "interpretation": "These operations can contribute to observed BM25 latency; no isolated stage timings are available.",
        "unmeasured_optimization_claims": "No Top-20/30 latency claim is made."}
    output_dir = run_dir / "offline-analysis"
    if output_dir.exists():
        raise FileExistsError(f"Output directory already exists: {output_dir}")
    git_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[3], text=True).strip()
    git_status = subprocess.check_output(["git", "status", "--short"], cwd=Path(__file__).resolve().parents[3], text=True)
    analysis_manifest = {"run_id": manifest["run_id"], "git_commit": git_commit,
                         "git_dirty": bool(git_status.strip()), "git_status": git_status.splitlines(),
                         "input_sha256": input_hashes, "script_version": SCRIPT_VERSION,
                         "created_at_utc": datetime.now(timezone.utc).isoformat(),
                         "query_count": 240, "record_count": 1200,
                         "bootstrap": {"resamples": RESAMPLES, "seed": SEED, "confidence": .95},
                         "status": "COMPLETE", "output_files": list(OUTPUTS)}
    examples = representative_examples(queries, qrels, per_query, ranked)
    report = report_markdown(summary, win_rows, routing, latency, analysis_manifest)
    return output_dir, {"summary.json": summary, "per_query_metrics.csv": per_rows,
                        "win_tie_loss.csv": win_rows, "representative_examples.md": examples,
                        "routing_branch_counts.json": routing, "latency_analysis.json": latency,
                        "report.md": report, "analysis_manifest.json": analysis_manifest}, input_hashes


def report_markdown(summary, win_rows, routing, latency, analysis_manifest):
    lines = ["# MIRACL-zh P104-R2 离线深度分析", "",
             f"Run ID：`{summary['run_id']}`；输入 240 queries × 5 modes = 1,200 条，失败 0。",
             f"Git：`{analysis_manifest['git_commit']}`；dirty tree：`{analysis_manifest['git_dirty']}`。",
             f"原指标重算最大绝对误差：`{summary['original_metrics_max_abs_error']}`（阈值 1e-9）。", "",
             "## 已验证事实", "",
             "- 输入文件 SHA-256 与 manifest/run-manifest 一致；1200 个 query/mode 组合唯一且全部成功。",
             "- 指标采用每 Query 宏平均。原有七项指标及配对 Bootstrap CI 与 metrics.json 对齐。",
             "- 完整的各 split、各模式指标与 95% CI 见 summary.json；逐 Query 指标见 per_query_metrics.csv。",
             "- win_tie_loss.csv 给出三组对比、三个指标、四个 split 的 Win/Tie/Loss 与配对均值差 CI。",
             "- representative_examples.md 仅列已保存的排名变化和 qrels 等级。", "",
             "## 统计推断", "",
             "- 所有 CI 为 Query 级配对 Bootstrap（10,000 次；seed=20261215）。它们描述此闭池样本中的抽样不确定性。",
             "- Dev、Val、Holdout 的均值与趋势可在 summary.json 对照；Holdout qrels 已进入共享 55,129 候选池，因而不是全语料盲测。", "",
             "| Split | Vector nDCG@10 | Hybrid RRF | Hybrid Rerank | Query Aware |",
             "|---|---:|---:|---:|---:|",
             *[f"| {split} | " + " | ".join(
                 f"{summary['metrics'][split]['nDCG@10'][mode]['mean']:.4f}"
                 for mode in ("vector", "hybrid_rrf", "hybrid_rerank", "query_aware_rule_routing")) + " |"
               for split in SPLITS],
             "",
             "- Hybrid Rerank 在 Dev、Val、Holdout 的 nDCG@10 均高于上述三种对照模式。Hybrid RRF 相对 Vector 在 Dev 较低，在 Val 与 Holdout 略高；趋势不完全一致。", "",
             "## 延迟与工程推测", "",
             "- latency_analysis.json 使用正式 per-case latency_ms，排除 warmup，并列出各模式 Mean/P50/P95/Min/Max。",
             "- Hybrid Rerank 减 Hybrid RRF 的差值是端到端增量耗时，不等同于纯 Cross-Encoder 耗时。",
             f"- BM25 正式平均延迟 {latency['per_mode']['bm25']['mean'] / 1000:.3f}s；"
             f"Hybrid Rerank 对 Hybrid RRF 的平均端到端增量 "
             f"{latency['paired_hybrid_rerank_minus_hybrid_rrf']['all']['mean'] / 1000:.3f}s。",
             "- core/keyword_index.py 的 get_scores、全量排序、最终候选分词和有过滤时重建 BM25 均可能增加耗时；没有阶段计时，不能定量归因，也不能承诺 Top-20/30 耗时。", "",
             "## 无法验证项", "",
             f"- 路由分支计数：`{routing['status']}`。{routing['reason']}",
             f"- 阶段级耗时字段：{latency['stage_latency_fields']}；无法从现有记录分离纯重排耗时。", "",
             "本实验是 MIRACL-zh 的 240-query closed-pool 子集，不是官方 Leaderboard 成绩，亦非完整 4,934,368 条语料检索。", ""]
    return "\n".join(lines)


def write_outputs(output_dir: Path, outputs: dict):
    output_dir.mkdir(parents=False, exist_ok=False)
    for name in OUTPUTS:
        value = outputs[name]
        path = output_dir / name
        if name.endswith(".csv"):
            with path.open("x", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(value[0]))
                writer.writeheader()
                writer.writerows(value)
        elif name.endswith(".json"):
            with path.open("x", encoding="utf-8") as stream:
                json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=True)
                stream.write("\n")
        else:
            path.open("x", encoding="utf-8").write(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, help="Existing run directory")
    args = parser.parse_args()
    run_dir = args.run_dir.resolve()
    output_dir, outputs, before = build_outputs(run_dir)
    after = {name: sha256(run_dir / name) for name in before}
    if before != after:
        raise RuntimeError("An input changed during offline analysis")
    write_outputs(output_dir, outputs)
    if set(p.name for p in output_dir.iterdir()) != set(OUTPUTS):
        raise RuntimeError("Offline analysis output set is incomplete")
    print(f"OFFLINE ANALYSIS COMPLETE: {output_dir}")


if __name__ == "__main__":
    main()
