# Contributing

Use Python 3.12, `uv` 0.10.0 and an isolated runtime. Do not commit credentials, runtime databases, model caches or personal documents. Declare direct dependencies in `pyproject.toml`; regenerate the lock and compatibility requirements together. `uv.lock` is the authoritative dependency resolution. Windows AMD64 and Linux x86_64 CPU are the supported lock environments.

```sh
uv sync --locked
uv run --no-sync ruff check .
uv run --no-sync python acceptance_v1_final.py
uv run --no-sync python scripts/reproduce_eval.py --suite smoke
```

The isolated acceptance command must run with the project's Python interpreter (or `uv run --no-sync python acceptance_v1_final.py`). Ruff currently enforces correctness rules; broad formatting changes are deliberately deferred. No coverage percentage is fabricated or treated as a quality substitute.

The compatibility requirements files are generated, not independently maintained. Prefer `uv sync --locked` so explicit CPU-index routing and hashes are honored. A dependency change requires updating and checking `uv.lock`, both exports and CI together.

Do not modify frozen holdout questions after inspecting results. Document any new dataset version. Real-model benchmark failures must fail the workflow. Run Engineering CI, Container CI and the Model Benchmark on the intended release commit; only publish after the required checks pass.
