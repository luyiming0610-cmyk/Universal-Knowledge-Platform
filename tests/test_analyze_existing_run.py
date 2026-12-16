import pytest

from benchmarks.external.miracl_zh.analyze_existing_run import (
    ci, max_numeric_difference, query_metrics,
)


def test_query_metrics_use_positive_qrels_and_fixed_cutoffs():
    ranked = ["a", "b", "c", "d"]
    judgments = {"a": 0, "b": 2, "d": 1, "missing": 1}
    result = query_metrics(ranked, judgments)
    assert result["Hit@1"] == 0
    assert result["Hit@5"] == result["Hit@10"] == 1
    assert result["Recall@5"] == result["Recall@100"] == 2 / 3
    assert result["Precision@5"] == 2 / 5
    assert result["Precision@10"] == 2 / 10
    assert result["MRR@10"] == 1 / 2
    assert result["Full-Evidence@100"] == 0
    assert 0 < result["nDCG@10"] < 1


def test_duplicate_ranked_ids_are_rejected():
    with pytest.raises(ValueError, match="Duplicate"):
        query_metrics(["a", "a"], {"a": 1})


def test_paired_bootstrap_is_reproducible():
    values = [0.0, 1.0, 0.5, -0.5]
    assert ci(values) == ci(values)
    assert ci(values)["mean"] == 0.25


def test_metric_tree_comparison_detects_missing_fields():
    assert max_numeric_difference({"a": {"x": 1.0}}, {"a": {"x": 1.0 + 1e-12}}) < 1e-9
    with pytest.raises(ValueError, match="different keys"):
        max_numeric_difference({"a": 1}, {"b": 1})
