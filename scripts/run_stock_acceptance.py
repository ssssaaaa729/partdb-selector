#!/usr/bin/env python3
"""Offline/local stock acceptance. Reuse installed dependencies; never install or deploy."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]


def clean_environment():
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("SELECTOR_", "PARTDB_", "VITE_"))}
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1", NO_COLOR="1")
    return env


def wait_ready(url, process, timeout=30):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("local server exited before readiness")
        try:
            with opener.open(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.1)
    raise RuntimeError("local server readiness timed out")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", default=shutil.which("node"))
    parser.add_argument("--playwright-module", default=os.environ.get("PLAYWRIGHT_MODULE_PATH"))
    parser.add_argument("--browser", default=os.environ.get("SELECTOR_TEST_BROWSER"))
    parser.add_argument("--api-port", type=int, default=18008)
    parser.add_argument("--web-port", type=int, default=15108)
    parser.add_argument("--output", type=Path, default=ROOT / ".stock-acceptance" / "latest")
    parser.add_argument("--serve-demo", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not all(1024 <= port <= 65535 for port in (args.api_port, args.web_port)):
        parser.error("ports must be in 1024..65535")
    if args.api_port == args.web_port:
        parser.error("API and web ports must differ")
    if args.serve_demo:
        sys.path.insert(0, str(ROOT / "backend"))
        import uvicorn
        from app.config import Settings
        from app.main import create_app
        # Never load a repo .env, credentials, production URL, writer, or journal.
        settings = Settings(_env_file=None, demo_mode=True, auth_mode="proxy",
                            stock_write_enabled=False, stock_journal_path=None,
                            stock_public_origin=f"http://127.0.0.1:{args.web_port}",
                            partdb_base_url="http://127.0.0.1:9",
                            partdb_public_url="http://127.0.0.1:9")
        uvicorn.run(create_app(settings), host="127.0.0.1", port=args.api_port)
        return 0

    output = args.output.resolve()
    if not output.is_relative_to(ROOT):
        parser.error("output must stay inside this worktree")
    output.mkdir(parents=True, exist_ok=True)
    report = {"started_at": datetime.now(timezone.utc).isoformat(),
              "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "python": sys.executable, "node": args.node,
              "playwright_module": args.playwright_module, "browser": args.browser,
              "write_gate": "blocked", "real_partdb_verified": False, "stages": []}
    env = clean_environment()

    def stage(name, command, *, cwd=ROOT, accepted=(0,), timeout=600):
        started = time.monotonic()
        entry = {"name": name, "command": command, "cwd": str(cwd), "log": f"{name}.log"}
        try:
            result = subprocess.run(command, cwd=cwd, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                    errors="replace", timeout=timeout)
            text, code = result.stdout, result.returncode
            entry.update(exit_code=code, status="passed" if code in accepted else "failed")
        except (OSError, subprocess.TimeoutExpired) as exc:
            text = str(exc)
            entry.update(exit_code=None, status="failed")
        entry["seconds"] = round(time.monotonic() - started, 2)
        (output / entry["log"]).write_text(text, encoding="utf-8")
        report["stages"].append(entry)
        print(f"[{entry['status']}] {name}\n{text}", flush=True)
        return entry["status"] == "passed"

    def unavailable(name, reason):
        report["stages"].append({"name": name, "status": "not_run", "reason": reason})
        print(f"[not_run] {name}: {reason}", flush=True)

    stage("backend-and-scripts", [sys.executable, "-m", "pytest", "backend/tests", "scripts/tests",
                                  "-o", "addopts=", "-q"])
    stage("offline-write-gate", [sys.executable, "scripts/verify_stock_contract.py"], accepted=(2,))
    modules = ROOT / "frontend" / "node_modules"
    tsc = modules / "vue-tsc" / "bin" / "vue-tsc.js"
    vite = modules / "vite" / "bin" / "vite.js"
    frontend_ready = bool(args.node and tsc.is_file() and vite.is_file())
    if frontend_ready:
        stage("vue-tsc", [args.node, str(tsc), "--noEmit", "-p", "tsconfig.json"], cwd=ROOT / "frontend")
        stage("vite-build", [args.node, str(vite), "build"], cwd=ROOT / "frontend")
    else:
        unavailable("vue-tsc", "node or reused frontend/node_modules unavailable; no install attempted")
        unavailable("vite-build", "node or reused frontend/node_modules unavailable; no install attempted")
    if not frontend_ready or not args.playwright_module or not args.browser or not Path(args.browser).is_file():
        unavailable("browser", "explicit installed Playwright module/browser and reused frontend dependencies required")
    else:
        env.update(PLAYWRIGHT_MODULE_PATH=args.playwright_module, SELECTOR_TEST_BROWSER=args.browser,
                   SELECTOR_TEST_URL=f"http://127.0.0.1:{args.web_port}",
                   VITE_API_PROXY_TARGET=f"http://127.0.0.1:{args.api_port}")
        processes, handles = [], []
        try:
            # Do not reuse an unknown service already listening on either port.
            for port in (args.api_port, args.web_port):
                with socket.socket() as probe:
                    probe.bind(("127.0.0.1", port))
            for name, command, cwd, url in [
                ("demo-api", [sys.executable, str(Path(__file__).resolve()), "--serve-demo", "--api-port", str(args.api_port), "--web-port", str(args.web_port)],
                 ROOT, f"http://127.0.0.1:{args.api_port}/api/healthz"),
                ("vite-server", [args.node, str(vite), "--host", "127.0.0.1", "--port", str(args.web_port), "--strictPort"],
                 ROOT / "frontend", f"http://127.0.0.1:{args.web_port}/"),
            ]:
                handle = (output / f"{name}.log").open("w", encoding="utf-8")
                handles.append(handle)
                process = subprocess.Popen(command, cwd=cwd, env=env, stdout=handle, stderr=subprocess.STDOUT,
                                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
                processes.append(process)
                wait_ready(url, process)
            tests = sorted(str(path.relative_to(ROOT)) for path in (ROOT / "frontend" / "tests").glob("*.cjs"))
            report["browser_files"] = tests
            stage("browser", [args.node, "--test", "--test-concurrency=1", "--test-reporter=tap", *tests])
        except (OSError, RuntimeError) as exc:
            unavailable("browser", str(exc))
        finally:
            for process in reversed(processes):
                stop(process)
            for handle in handles:
                handle.close()
    unavailable("real-partdb", "Local clone HTTP integration is recorded separately; no authorized non-production deployed instance/credentials")
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    report["local_suite_passed"] = all(item["status"] == "passed" for item in report["stages"]
                                       if item["name"] != "real-partdb")
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Evidence: {output / 'report.json'}; write_gate remains BLOCKED", flush=True)
    return 0 if report["local_suite_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
