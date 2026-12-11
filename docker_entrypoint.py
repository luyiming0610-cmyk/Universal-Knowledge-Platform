import os
import signal
import subprocess
import sys
import time
import urllib.request

from pathlib import Path


ROOT = Path(__file__).resolve().parent

DATA = Path(
    os.getenv("UKP_DATA_DIR", "/data")
)

processes = {}
stopping = False


def on_stop(signum, frame):

    global stopping

    stopping = True


signal.signal(signal.SIGTERM, on_stop)
signal.signal(signal.SIGINT, on_stop)


def launch(name, arguments):

    process = subprocess.Popen(
        [sys.executable, *arguments],
        cwd=ROOT,
    )

    processes[name] = process

    print(
        f"[STARTED] {name}: PID {process.pid}",
        flush=True,
    )


def check_processes():

    for name, process in processes.items():

        if process.poll() is not None:

            raise RuntimeError(
                f"{name} exited: {process.returncode}"
            )


def wait_health(url, timeout=120):

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:

        if stopping:
            raise InterruptedError()

        check_processes()

        try:

            with urllib.request.urlopen(
                url,
                timeout=3,
            ) as response:

                if response.status == 200:
                    return

        except OSError:
            pass

        time.sleep(1)

    raise RuntimeError(
        f"Service health check failed: {url}"
    )


def shutdown():

    # 先停止界面和 MCP，避免继续接收请求。
    # 最后停止 API。

    order = [
        "mcp",
        "streamlit",
        "api",
    ]

    for name in order:

        process = processes.get(name)

        if process and process.poll() is None:
            process.terminate()

    deadline = time.monotonic() + 60

    for process in processes.values():

        remaining = max(
            0.1,
            deadline - time.monotonic(),
        )

        try:

            process.wait(timeout=remaining)

        except subprocess.TimeoutExpired:

            process.kill()
            process.wait()


def main():

    DATA.mkdir(
        parents=True,
        exist_ok=True,
    )

    if (DATA / ".maintenance").exists():

        print(
            "Maintenance or recovery is pending. "
            "Inspect the data directory before startup.",
            file=sys.stderr,
        )

        return 1

    try:

        launch(
            "api",
            [
                "-m", "uvicorn",
                "api:app",
                "--host", "127.0.0.1",
                "--port", "8000",
                "--workers", "1",
            ],
        )

        wait_health(
            "http://127.0.0.1:8000/health"
        )

        launch(
            "streamlit",
            [
                "-m", "streamlit",
                "run", "dashboard.py",
                "--server.address", "0.0.0.0",
                "--server.port", "8501",
                "--server.headless", "true",
                "--server.maxUploadSize", "20",
                "--browser.gatherUsageStats", "false",
            ],
        )

        wait_health(
            "http://127.0.0.1:8501/_stcore/health"
        )

        if os.getenv("MCP_API_TOKEN", "").strip():

            launch(
                "mcp",
                [
                    "mcp_server.py",
                    "--transport", "http",
                ],
            )

        else:

            print(
                "[OPTIONAL] MCP disabled",
                flush=True,
            )

        print(
            "Universal Knowledge Platform is ready.",
            flush=True,
        )

        while not stopping:

            check_processes()
            time.sleep(1)

        return 0

    except InterruptedError:

        return 0

    except Exception as exc:

        print(
            str(exc),
            file=sys.stderr,
            flush=True,
        )

        return 1

    finally:

        shutdown()


if __name__ == "__main__":
    sys.exit(main())
