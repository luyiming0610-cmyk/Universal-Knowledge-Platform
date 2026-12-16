from pathlib import Path

import pytest

from benchmarks.external.miracl_zh.run_external_benchmark import assert_formal_runtime_data_dir


def test_frozen_worker_accepts_only_physical_formal_copy(tmp_path: Path):
    source = tmp_path / "index-a"
    source.mkdir()
    snapshot = tmp_path / "frozen-baselines" / "index-a-2026-12-16"
    snapshot.mkdir(parents=True)
    formal = tmp_path / "runs" / "miracl-zh-v1.2-240x5" / "formal-runtime-data-p104-r2"
    (formal / "vector_db").mkdir(parents=True)
    (formal / "vector_db" / "chroma.sqlite3").write_bytes(b"independent copy")

    assert_formal_runtime_data_dir(formal, source)
    with pytest.raises(ValueError):
        assert_formal_runtime_data_dir(source, source)
    with pytest.raises(ValueError):
        assert_formal_runtime_data_dir(snapshot, source)


def test_frozen_worker_rejects_missing_database(tmp_path: Path):
    source = tmp_path / "index-a"
    source.mkdir()
    formal = tmp_path / "runs" / "miracl-zh-v1.2-240x5" / "formal-runtime-data-p104-r2"
    formal.mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        assert_formal_runtime_data_dir(formal, source)
