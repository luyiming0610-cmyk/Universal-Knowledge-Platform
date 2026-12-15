import os
import sys
import shutil
import tempfile
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent

TEMP_ROOT = ROOT / "wiki_data"
TEMP_ROOT.mkdir(exist_ok=True)

with tempfile.TemporaryDirectory(
    prefix="ukp-v1-test-",
    dir=TEMP_ROOT,
) as directory:

    target = Path(directory)

    for path in ROOT.glob("*.py"):

        if path.name.startswith(
            ("repair_", "finish_", "acceptance_", "upgrade_")
        ):
            continue

        shutil.copy2(path, target / path.name)

    for folder in ("core", "tests", "profiles", "scripts", "benchmarks", "docs/eval_corpus"):

        shutil.copytree(
            ROOT / folder,
            target / folder,
            ignore=shutil.ignore_patterns(
                "__pycache__",
                "*.pyc",
                "*.sqlite3",
                ".env*",
                "runs",
            ),
        )

    env = os.environ.copy()

    for key in (
        "DEEPSEEK_API_KEY",
        "LLM_API_KEY",
        "OPENAI_API_KEY",
        "MCP_API_TOKEN",
    ):
        env.pop(key, None)

    env["UKP_DATA_DIR"] = str(target / "runtime")
    env["UKP_REGISTRATION_MODE"] = "admin-only"
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"

    Path(env["UKP_DATA_DIR"]).mkdir()

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
            "-p",
            "test_*.py",
            "-v",
        ],
        cwd=target,
        env=env,
    )

    print()
    print("CORE TEST EXIT CODE:", result.returncode)

    sys.exit(result.returncode)