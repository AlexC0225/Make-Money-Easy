import os
import json
from contextlib import ExitStack
from pathlib import Path
import shutil
import socket
import subprocess
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

import httpx
import pytest
import uvicorn


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    if call.when == 'call':
        item.browser_call_report = outcome.get_result()


def stop_process(process):
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def stop_server(server, thread):
    server.should_exit = True
    thread.join(timeout=10)
    assert not thread.is_alive(), "Browser test API did not shut down."


@pytest.fixture
def browser_backtest_worker(client):
    from backend.jobs.backtests import running_worker
    with running_worker():
        yield


@pytest.fixture
def browser_page(client, tmp_path, monkeypatch, browser_backtest_worker, request):
    if os.environ.get("MME_RUN_BROWSER_TESTS") != "1":
        pytest.skip("Set MME_RUN_BROWSER_TESTS=1 to run the real browser/API flow.")
    from playwright.sync_api import sync_playwright

    node = os.environ.get("MME_NODE") or shutil.which("node")
    assert node, "Install Node.js or set MME_NODE to its executable."
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    with ExitStack() as resources:
        api_socket = resources.enter_context(socket.socket())
        api_socket.bind(("127.0.0.1", 0))
        api_port = api_socket.getsockname()[1]
        with socket.socket() as frontend_socket:
            frontend_socket.bind(("127.0.0.1", 0))
            frontend_port = frontend_socket.getsockname()[1]
        # The client fixture already ran the application lifespan.
        server = uvicorn.Server(uvicorn.Config(
            client.app, lifespan="off", log_level="error", timeout_graceful_shutdown=2,
        ))
        thread = Thread(target=server.run, kwargs={"sockets": [api_socket]}, daemon=True)
        thread.start()
        resources.callback(stop_server, server, thread)
        env = {**os.environ, "VITE_API_PROXY_TARGET": f"http://127.0.0.1:{api_port}"}
        url = f"http://127.0.0.1:{frontend_port}"
        from backend.config import get_settings
        get_settings().cors_origins.append(url)
        monkeypatch.setenv('MME_CORS_ORIGINS', json.dumps(get_settings().cors_origins))
        log = resources.enter_context((tmp_path / "vite.log").open("w", encoding="utf-8"))
        process = subprocess.Popen(
            [node, str(frontend / "node_modules/vite/bin/vite.js"), "--host", "127.0.0.1",
             "--port", str(frontend_port), "--strictPort"],
            cwd=frontend, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        resources.callback(stop_process, process)
        deadline = monotonic() + 30
        while monotonic() < deadline:
            assert process.poll() is None, (tmp_path / "vite.log").read_text(encoding="utf-8")
            try:
                if httpx.get(url, timeout=1).status_code == 200 and server.started:
                    break
            except httpx.TransportError:
                pass
            sleep(0.1)
        else:
            pytest.fail("Browser test servers did not become ready within 30 seconds.")
        playwright = resources.enter_context(sync_playwright())
        browser = playwright.chromium.launch(channel=os.environ.get("MME_BROWSER_CHANNEL"))
        resources.callback(browser.close)
        context = browser.new_context(viewport={"width": 1440, "height": 1100})
        resources.callback(context.close)
        page = context.new_page()
        diagnostics = {'page_errors': [], 'failed_requests': [], 'http_errors': []}
        page.on('pageerror', lambda error: diagnostics['page_errors'].append(str(error)))
        page.on('requestfailed', lambda event: diagnostics['failed_requests'].append({
            'path': urlsplit(event.url).path, 'failure': event.failure,
        }))
        page.on('response', lambda response: diagnostics['http_errors'].append({
            'path': urlsplit(response.url).path, 'status': response.status,
        }) if response.status >= 400 else None)
        try:
            yield page, url
        finally:
            report = getattr(request.node, 'browser_call_report', None)
            if report is not None and report.failed:
                # Synthetic fixture state only. Never capture cookies, headers,
                # request bodies or query strings in diagnostic artifacts.
                diagnostics['path'] = urlsplit(page.url).path
                try:
                    diagnostics['body'] = page.locator('body').inner_text(timeout=2000)[:3000]
                except Exception:
                    diagnostics['body'] = 'Page body unavailable during teardown.'
                artifact = tmp_path / 'browser-failure.json'
                artifact.write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding='utf-8')
                print(f'Browser failure diagnostics: {artifact}')
