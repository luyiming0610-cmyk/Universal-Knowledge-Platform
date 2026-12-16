from __future__ import annotations

import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "benchmarks" / "external" / "miracl_zh" / "run_external_benchmark.py"
SPEC = importlib.util.spec_from_file_location("ukp_miracl_benchmark", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_query_metrics_binary_relevance():
    result = MODULE.query_metrics(
        ["d3", "d2", "d1"],
        {"d1": 1, "d2": 1, "d3": 0, "d4": 1},
    )
    assert result["Hit@1"] == 0.0
    assert result["MRR@10"] == 0.5
    assert result["Recall@5"] == 2 / 3
    assert result["Recall@100"] == 2 / 3
    assert result["Full-Evidence@100"] == 0.0


def test_query_metrics_full_evidence_and_ndcg():
    result = MODULE.query_metrics(
        ["a", "b", "c"],
        {"a": 1, "b": 1, "c": 0},
    )
    assert result["Hit@1"] == 1.0
    assert result["MRR@10"] == 1.0
    assert result["Recall@100"] == 1.0
    assert result["Full-Evidence@100"] == 1.0
    assert result["nDCG@10"] == 1.0


def test_query_metrics_rejects_no_positive_qrels():
    try:
        MODULE.query_metrics(["a"], {"a": 0})
    except ValueError as exc:
        assert "positive qrels" in str(exc)
    else:
        raise AssertionError("Expected a query with no positive qrels to fail")


def test_mode_mapping_is_exactly_five_production_modes():
    assert list(MODULE.MODES) == [
        "vector",
        "bm25",
        "hybrid_rrf",
        "hybrid_rerank",
        "query_aware_rule_routing",
    ]
    assert MODULE.MODES["bm25"]["mode"] == "keyword"
    assert MODULE.MODES["hybrid_rerank"] == {"mode": "hybrid", "rerank": True}
    assert MODULE.MODES["query_aware_rule_routing"]["mode"] == "adaptive"


def test_split_manifest_has_expected_holdout_source():
    _, split_by_id = MODULE.load_query_splits()
    assert len(split_by_id) == 240
    assert sum(value == "holdout" for value in split_by_id.values()) == 60


def test_hnsw_settings_are_frozen_and_explicit():
    assert MODULE.HNSW_METADATA == {
        "hnsw:space": "cosine",
        "hnsw:construction_ef": 400,
        "hnsw:search_ef": 400,
        "hnsw:M": 32,
    }
