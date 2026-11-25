"""OWASP ZAP baseline scan of sample_app/ (AGENTS.md, rule 8, step 7).

    uv run scripts/zap.py              Start sample_app, scan it with ZAP (Docker), stop it

The baseline spiders the running app and runs ZAP's passive rules (missing
security headers, cookie flags, information leaks, ...). It does not attack:
logic flaws such as access to another user's data are covered by the spec
tests. Rules come from sample_app/zap/baseline.conf; any WARN or FAIL fails
the run (exit code != 0). The HTML report is copied to sample_app/zap-report.html
(ignored by git). Needs Docker and PostgreSQL, so it is not part of every agent
iteration: run it when templates change (CI or nightly).
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

SAMPLE_APP_DIR = Path(__file__).parent.parent / "sample_app"
IMAGE = "ghcr.io/zaproxy/zaproxy:stable"
PORT = 8765
SPIDER_MINUTES = 1


def wait_until_up(url: str, process: subprocess.Popen[bytes]) -> None:
    for _ in range(60):
        if process.poll() is not None:
            sys.exit(f"the app exited with {process.returncode} before it came up")
        try:
            urllib.request.urlopen(url, timeout=2).close()
            return
        except urllib.error.HTTPError:
            return
        except OSError:
            time.sleep(1)
    sys.exit(f"{url} did not come up")


def scan() -> int:
    if not shutil.which("docker") or subprocess.run(["docker", "info"], capture_output=True).returncode:
        sys.exit("Docker is not available (is the daemon running?)")

    # The compiled CSS is build output; without the directory the static mount answers 500.
    (SAMPLE_APP_DIR / "static").mkdir(exist_ok=True)

    # sample_app has its own virtual environment, not this project's.
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    command = ["uv", "run", "fastapi", "run", "--host", "0.0.0.0", "--port", str(PORT)]
    app = subprocess.Popen(command, cwd=SAMPLE_APP_DIR, env=env, stdout=subprocess.DEVNULL)
    try:
        wait_until_up(f"http://127.0.0.1:{PORT}/", app)
        with tempfile.TemporaryDirectory() as work:
            shutil.copy(SAMPLE_APP_DIR / "zap" / "baseline.conf", work)
            # The container reaches the app on the host as host.docker.internal.
            docker = [
                *["docker", "run", "--rm", "--add-host", "host.docker.internal:host-gateway"],
                *["-v", f"{work}:/zap/wrk:rw", IMAGE, "zap-baseline.py"],
                *["-t", f"http://host.docker.internal:{PORT}/", "-c", "baseline.conf"],
                *["-r", "zap-report.html", "-m", str(SPIDER_MINUTES)],
            ]
            status = subprocess.run(docker).returncode
            report = Path(work) / "zap-report.html"
            if report.exists():
                shutil.copy(report, SAMPLE_APP_DIR / "zap-report.html")
            return status
    finally:
        app.terminate()
        app.wait()


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit(__doc__)
    sys.exit(scan())
