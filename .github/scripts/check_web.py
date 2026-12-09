"""Smoke-test the combined web image with no network and only fake configuration."""

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path


def main() -> None:
    if getattr(os, "getuid", lambda: 0)() == 0:
        raise RuntimeError("The application image must run as a non-root user")
    if list(Path.cwd().glob(".env*")) or list(Path("frontend").glob(".env*")):
        raise RuntimeError("Environment files must not be packaged in the application image")
    environment = {
        **os.environ,
        "APP_ENV": "test",
        "DATABASE_URL": "postgresql://fake:fake@127.0.0.1:5432/fake",
        "CELERY_BROKER_URL": "redis://127.0.0.1:6379/0",
        "SESSION_SECRET": "container-check-only-not-a-production-secret",
        "CLAUDE_API_ENABLED": "false",
    }
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    process = subprocess.Popen(
        ["uvicorn", "app.asgi:app", "--host", "127.0.0.1", "--port", "8000", "--no-access-log"],
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError("Web application failed to start")
            try:
                with opener.open("http://127.0.0.1:8000/health/live", timeout=1) as response:
                    assert json.load(response) == {"status": "ok"}
                break
            except urllib.error.URLError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Web application did not start within the time limit")
        for path in ("/", "/reviews/example", "/repositories/example/settings"):
            with opener.open("http://127.0.0.1:8000" + path, timeout=2) as response:
                assert response.status == 200
                assert b'<div id="root">' in response.read()
                assert response.headers["Cache-Control"] == "no-cache"
        with opener.open("http://127.0.0.1:8000/api/v1/runtime", timeout=2) as response:
            assert json.load(response)["analysis_enabled"] is False
        try:
            opener.open("http://127.0.0.1:8000/api/v1/missing", timeout=2)
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
        else:
            raise RuntimeError("Dashboard fallback hid a missing API route")
        print("Web image passed: non-root, dashboard routes, API, no env files, analysis paused")
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


if __name__ == "__main__":
    main()
