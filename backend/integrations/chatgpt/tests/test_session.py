"""All credentials and transports below are ephemeral, offline test fixtures."""
import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from backend.integrations.chatgpt.login import Attempt, AUTH, DYNAMIC, REDIRECT, exchange, verify
from backend.integrations.chatgpt.session import ISSUER, PERMISSION, RESOURCE, TOKEN_URL, PlanError, Session


class SessionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.s = Session(Path(folder.name))
        with self.s.locked() as data:
            self.data = data
        self.t = Attempt(self.data)
        self.query = urlencode(dict(state=self.t.state, code="one-use", client_id="assigned"))
        self.payload = dict(access_token="test-access", refresh_token="test-refresh",
                            scope=PERMISSION, token_type="Bearer", expires_in=3600,
                            id_token="test-id")

    def client(self, callback):
        c = httpx.Client(transport=httpx.MockTransport(callback))
        self.addCleanup(c.close)
        return c

    def seed(self):
        self.data.update(client="assigned", subject="me",
                         grant=Session.saveable(self.payload))
        self.data["grant"]["expires"] = 0
        self.s.save(self.data)

    def read(self):
        return json.loads(self.s.file.read_text())

    def test_registration_and_return(self):
        url = urlsplit(self.t.url)
        self.assertTrue(self.t.url.startswith(AUTH + "?"))
        params = parse_qs(url.query)
        self.assertEqual(params["redirect_uri"], [REDIRECT])
        self.assertEqual(params["client_id"], [DYNAMIC])
        self.assertTrue(params["ext_agent_host_id"][0].startswith("urn:uuid:"))
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertNotIn(self.t.verifier, self.t.url)
        self.assertIn(PERMISSION, params["scope"][0].split())

        def token(req):
            self.assertEqual(str(req.url), TOKEN_URL)
            self.assertEqual(self.read()["client"], "assigned")
            self.assertEqual(parse_qs(req.content.decode()), {
                "client_id": ["assigned"], "resource": [RESOURCE],
                "code_verifier": [self.t.verifier], "code": ["one-use"],
                "grant_type": ["authorization_code"], "redirect_uri": [REDIRECT]})
            return httpx.Response(200, json=self.payload)
        with patch("backend.integrations.chatgpt.login.verify", return_value="me") as check:
            exchange(self.s, self.data, self.t, self.query, self.client(token))
            check.assert_called_once_with("test-id", "assigned", self.t.nonce)
        self.assertEqual(os.stat(self.s.file).st_mode & 0o777, 0o600)
        ret = Attempt(self.read())
        self.assertNotEqual(ret.state, self.t.state)
        self.assertNotIn("agent_name_hint", ret.url)
        self.assertEqual(ret.callback(urlencode(dict(state=ret.state, code="2"))), ("assigned", "2"))
        self.assertEqual(parse_qs(urlsplit(ret.url).query)["ext_agent_host_id"], params["ext_agent_host_id"])
        with self.assertRaises(PlanError):
            ret.callback(urlencode(dict(state=ret.state, code="2", client_id="another")))

    def test_bad_and_cancelled_callbacks(self):
        for q in ("state=wrong&code=one&client_id=x", self.query + "&code=two",
                  self.query + "&error=access_denied", self.query.replace("assigned", DYNAMIC),
                  urlencode(dict(state=self.t.state, code="one"))):
            with self.assertRaises(PlanError):
                self.t.callback(q)

    def test_id_signature_and_claims(self):
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = int(time.time())
        claims = dict(iss=ISSUER, aud="assigned", iat=now, exp=now+600, nonce=self.t.nonce, sub="me")
        def signed(**updates):
            return jwt.encode({**claims, **updates}, private, algorithm="RS256", headers={"kid": "id1"})
        with patch("backend.integrations.chatgpt.login.jwt.PyJWKClient") as jwks:
            key = jwks.return_value.get_signing_key_from_jwt.return_value
            key.key = private.public_key()
            self.assertEqual(verify(signed(), "assigned", self.t.nonce), "me")
            for change in (dict(aud="fake"), dict(iss="test"), dict(exp=now-30), dict(nonce="fake")):
                with self.assertRaises((jwt.PyJWTError, PlanError)):
                    verify(signed(**change), "assigned", self.t.nonce)
            key.key = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
            with self.assertRaises(jwt.InvalidSignatureError):
                verify(signed(), "assigned", self.t.nonce)

    def test_concurrent_refresh_rotates_once(self):
        self.seed()
        requests = []
        def rotate(request):
            requests.append(request)
            time.sleep(0.05)
            return httpx.Response(200, json={**self.payload, "access_token": "rotated",
                                              "refresh_token": "rotated-refresh"})
        client = self.client(rotate)
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(list(pool.map(lambda _: self.s.access(client), range(3))), ["rotated"]*3)
        self.assertEqual(len(requests), 1)
        self.assertEqual(parse_qs(requests[0].content.decode()), {
            "grant_type": ["refresh_token"], "client_id": ["assigned"],
            "resource": [RESOURCE], "refresh_token": ["test-refresh"]})
        self.assertEqual(self.read()["grant"]["refresh"], "rotated-refresh")

    def test_denied_or_missing_permission(self):
        payload = {**self.payload, "scope": "openid profile"}
        with patch("backend.integrations.chatgpt.login.verify", return_value="me"), self.assertRaises(PlanError):
            exchange(self.s, self.data, self.t, self.query, self.client(lambda _: httpx.Response(200, json=payload)))
        with self.assertRaises(PlanError):
            self.s.access(self.client(lambda _: self.fail("No inference allowed")))
        self.assertEqual(self.read()["client"], "assigned")

    def test_expired_vs_transient(self):
        self.seed()
        for status in (503, 400):
            with self.assertRaises(PlanError):
                self.s.access(self.client(lambda _: httpx.Response(status, json={"error":"invalid_grant"})))
            self.assertEqual("grant" in self.read(), status == 503)
            self.assertEqual(self.read()["client"], "assigned")

    def test_logout_rejects_external_revocation_host(self):
        self.seed()
        def discovery(request):
            self.assertEqual(request.method, "GET")
            return httpx.Response(200, json={"issuer": ISSUER, "revocation_endpoint":"https://example.invalid/"})
        self.assertFalse(self.s.logout(self.client(discovery)))
        self.assertNotIn("grant", self.read())
        self.assertEqual(self.read()["client"], "assigned")

    def test_public_ask_never_uses_environment_key(self):
        from backend.integrations.chatgpt import ask
        with patch.dict(os.environ, {"OPENAI_API_KEY":"sk-fake"}), patch("backend.integrations.chatgpt.Session", return_value=self.s), \
             patch("backend.integrations.chatgpt.http_client", return_value=httpx.Client(transport=httpx.MockTransport(
                 lambda _: self.fail("missing session must not send a request")))):
            with self.assertRaises(PlanError):
                ask("probe")
