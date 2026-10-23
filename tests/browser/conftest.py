import os
from pathlib import Path
import shutil
import socket
import subprocess
from threading import Thread
from time import monotonic, sleep

import httpx
import pytest
import uvicorn


@pytest.fixture
def browser_page(client, tmp_path):
    if os.environ.get("MME_RUN_BROWSER_TESTS") != "1":
        pytest.skip("Set MME_RUN_BROWSER_TESTS=1 to run the real browser/API flow.")
    from playwright.sync_api import sync_playwright

    node = os.environ.get("MME_NODE") or shutil.which("node")
    assert node, "Install Node.js or set MME_NODE to its executable."
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    api_socket = socket.socket()
    api_socket.bind(("127.0.0.1", 0))
    api_port = api_socket.getsockname()[1]
    with socket.socket() as frontend_socket:
        frontend_socket.bind(("127.0.0.1", 0))
        frontend_port = frontend_socket.getsockname()[1]
    # Uvicorn owns this socket until teardown. The client fixture already ran lifespan.
    server = uvicorn.Server(uvicorn.Config(client.app, lifespan="off", log_level="error"))
    thread = Thread(target=server.run, kwargs={"sockets": [api_socket]}, daemon=True)
    thread.start()
    env = {**os.environ, "VITE_API_PROXY_TARGET": f"http://127.0.0.1:{api_port}"}
    url = f"http://127.0.0.1:{frontend_port}"
    with (tmp_path / "vite.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [node, str(frontend / "node_modules/vite/bin/vite.js"), "--host", "127.0.0.1",
             "--port", str(frontend_port), "--strictPort"],
            cwd=frontend, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        try:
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
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get("MME_BROWSER_CHANNEL"))
                page = browser.new_page(viewport={"width": 1440, "height": 1100})
                try:
                    yield page, url
                finally:
                    browser.close()
        finally:
            process.terminate()
            process.wait(timeout=10)
            server.should_exit = True
            thread.join(timeout=10)
            api_socket.close()
