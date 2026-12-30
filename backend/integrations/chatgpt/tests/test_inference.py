"""Offline checks of the plan-only request contract."""
import json
import unittest

import httpx

from backend.integrations.chatgpt.inference import list_models, run_inference
from backend.integrations.chatgpt.session import PlanError


def catalog():
    return httpx.Response(200, json={"models": [
        {"visibility": "hidden", "slug": "hidden"},
        {"visibility": "list", "slug": "second"},
        {"visibility": "list", "slug": "first"},
    ]})


def stream(*events):
    content = ": heartbeat\r\n\r\n" + "".join(
        f"data: {json.dumps(event)}\r\n\r\n" for event in events
    )
    return httpx.Response(200, text=content, headers={"content-type": "text/event-stream"})


DELTA = {"type": "response.output_text.delta", "delta": "測試"}
DONE = {"type": "response.completed"}


class InferenceTests(unittest.TestCase):
    def client(self, *responses):
        self.requests = []
        queue = iter(responses)

        def serve(request):
            self.requests.append(request)
            self.assertEqual(request.headers["authorization"], "Bearer test-token")
            return next(queue)

        client = httpx.Client(transport=httpx.MockTransport(serve), follow_redirects=True)
        self.addCleanup(client.close)
        return client

    def test_contract_and_visible_order(self):
        c = self.client(catalog(), stream(DELTA, DELTA, DONE))
        self.assertEqual(run_inference(c, "test-token", "hello"), "測試測試")
        get, post = self.requests
        self.assertEqual((get.method, str(get.url)), ("GET", "https://api.openai.com/v1/models"))
        self.assertEqual((post.method, str(post.url)), ("POST", "https://api.openai.com/v1/responses"))
        self.assertEqual(json.loads(post.content), {
            "input": [{"role": "user", "content": "hello"}], "model": "second",
            "store": False, "stream": True,
        })

    def test_chosen_model(self):
        c = self.client(catalog(), catalog(), stream(DELTA, DONE))
        self.assertEqual(list_models(c, "test-token"), ["second", "first"])
        run_inference(c, "test-token", "hello", model="first")
        self.assertEqual(json.loads(self.requests[-1].content)["model"], "first")

    def test_invalid_model_or_key_never_sent(self):
        c = self.client(catalog())
        with self.assertRaises(PlanError):
            run_inference(c, "sk-fake", "hello")
        with self.assertRaises(PlanError):
            run_inference(c, "test-token", "hello", "hidden")
        self.assertEqual(len(self.requests), 1)

    def test_no_fallback_or_echo_of_sensitive_messages(self):
        for status in (400, 401, 403, 429, 503):
            with self.subTest(status=status):
                c = self.client(catalog(), httpx.Response(status, json={"detail": "private"}))
                with self.assertRaisesRegex(PlanError, str(status)) as error:
                    run_inference(c, "test-token", "private")
                self.assertNotIn("private", str(error.exception))
                self.assertEqual(len(self.requests), 2)

    def test_midstream_limit(self):
        error = {"code": "subscription_sharing_usage_limit_exceeded", "message": "private"}
        c = self.client(catalog(), stream(DELTA, {"type": "response.failed", "response": {"error": error}}))
        with self.assertRaisesRegex(PlanError, "settings/usage") as exc:
            run_inference(c, "test-token", "hello")
        self.assertNotIn("private", str(exc.exception))
        self.assertEqual(len(self.requests), 2)

    def test_reject_partial_streams(self):
        for response in (
            stream(DELTA), stream(DONE), stream(DELTA, {"type": "error"}),
            stream(DELTA, {"type": "response.incomplete"}),
            httpx.Response(200, text="data: invalid\n\n"),
            httpx.Response(200, text="data: [DONE]\n\n"),
        ):
            with self.subTest(response=response):
                with self.assertRaises(PlanError):
                    run_inference(self.client(catalog(), response), "test-token", "hello")

    def test_block_redirects(self):
        c = self.client(httpx.Response(307, headers={"location": "https://example.invalid/"}))
        with self.assertRaisesRegex(PlanError, "307"):
            list_models(c, "test-token")
        self.assertEqual(len(self.requests), 1)
