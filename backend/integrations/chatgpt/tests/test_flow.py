"""Exercise the CLI and the local callback without a real account or external network."""
import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from http.server import HTTPServer
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx

from backend.integrations.chatgpt.__main__ import PROBE, main
from backend.integrations.chatgpt.login import AUTH
from backend.integrations.chatgpt.session import PERMISSION, RESOURCE, TOKEN_URL, Session


class FlowTest(unittest.TestCase):
    def test_cli_with_loopback_and_fake_provider(self):
        active = Event()
        port = []
        events = []
        output = io.StringIO()

        class Recorder(io.StringIO):
            def write(self, text):
                count = super().write(text)
                if text.startswith("http://127.0.0.1:1455/"):
                    active.set()
                return count

        output = Recorder()

        def server(addr, handler):
            self.assertEqual(addr[1], 1455)
            httpd = HTTPServer(("127.0.0.1", 0), handler)
            port.append(httpd.server_port)
            return httpd

        def serve(request):
            url = str(request.url)
            events.append(url)
            if url == TOKEN_URL:
                return httpx.Response(200, json={"access_token": "access-demo", "refresh_token": "refresh-demo",
                    "token_type": "Bearer", "expires_in": 3600, "scope": PERMISSION, "id_token": "id-demo"})
            self.assertEqual(request.headers.get("Authorization"), "Bearer access-demo")
            if url == RESOURCE + "/models":
                return httpx.Response(200, json={"models": [{"slug": "demo", "visibility": "list"}]})
            self.assertEqual(url, RESOURCE + "/responses")
            self.assertEqual(json.loads(request.content)["input"], [{"role": "user", "content": PROBE}])
            return httpx.Response(200, text='data: {"type":"response.output_text.delta","delta":"MME_OK"}\n\n'
                                           'data: {"type":"response.completed"}\n\n')

        def client():
            return httpx.Client(transport=httpx.MockTransport(serve))

        with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(max_workers=1) as pool:
            session = Session(Path(d))
            with patch("sys.argv", ["mme_chatgpt", "check"]), patch("backend.integrations.chatgpt.__main__.Session", return_value=session), \
                 patch("backend.integrations.chatgpt.Session", return_value=session), patch("backend.integrations.chatgpt.login.HTTPServer", server), \
                 patch("backend.integrations.chatgpt.__main__.http_client", client), patch("backend.integrations.chatgpt.http_client", client), \
                 patch("backend.integrations.chatgpt.login.verify", return_value="test-person"), redirect_stdout(output):
                task = pool.submit(main)
                self.assertTrue(active.wait(5))
                path = urlsplit(output.getvalue().splitlines()[-1]).path
                with httpx.Client(base_url=f"http://127.0.0.1:{port[0]}", trust_env=False,
                                  headers={"Host": "127.0.0.1:1455"}) as browser:
                    redirect = browser.get(path)
                    self.assertEqual(redirect.status_code, 302)
                    self.assertTrue(redirect.headers["Location"].startswith(AUTH + "?"))
                    params = parse_qs(urlsplit(redirect.headers["Location"]).query)
                    self.assertEqual(browser.get("/auth/callback?state=wrong").status_code, 400)
                    response = browser.get("/auth/callback", params={"code": "example-code",
                        "client_id": "example-client", "state": params["state"][0]})
                    self.assertEqual(response.status_code, 200)
                task.result(timeout=5)
                self.assertEqual(events, [TOKEN_URL, RESOURCE + "/models", RESOURCE + "/responses"])
                self.assertIn("MME_OK", output.getvalue())
                for secret in ("access-demo", "refresh-demo", "id-demo", "example-code"):
                    self.assertNotIn(secret, output.getvalue())
