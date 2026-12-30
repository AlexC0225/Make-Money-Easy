"""Interactive OAuth with an ephemeral callback. Only the login container runs this."""
from __future__ import annotations

import base64
import hashlib
import secrets
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt

from .session import ISSUER, PERMISSION, RESOURCE, TOKEN_URL, PlanError, Session

DYNAMIC = "dynamic_agent_client"
REDIRECT = "http://127.0.0.1:1455/auth/callback"
AUTH = ISSUER + "/api/accounts/authorize"
JWKS = ISSUER + "/.well-known/jwks.json"


class Attempt:
    def __init__(self, data: dict, consent: bool = False):
        self.state = secrets.token_urlsafe(32)
        self.nonce = secrets.token_urlsafe(32)
        self.verifier = secrets.token_urlsafe(64)
        self.start = "/" + secrets.token_urlsafe(18)
        self.client_id = data.get("client")
        digest = hashlib.sha256(self.verifier.encode("ascii")).digest()
        params = {
            "response_type": "code", "redirect_uri": REDIRECT,
            "client_id": self.client_id or DYNAMIC, "ext_agent_host_id": data["host"],
            "resource": RESOURCE, "state": self.state, "nonce": self.nonce,
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii"),
            "code_challenge_method": "S256",
            "scope": "openid profile email offline_access resource.invoke " + PERMISSION,
        }
        if not self.client_id:
            params["agent_name_hint"] = "Make Money Easy"
        elif data.get("grant", {}).get("id"):
            params["id_token_hint"] = data["grant"]["id"]
        if consent:
            params["prompt"] = "consent"
        self.url = AUTH + "?" + urlencode(params)

    def callback(self, query: str) -> tuple[str, str]:
        params = parse_qs(query, keep_blank_values=True, max_num_fields=20)
        if any(len(v) != 1 for v in params.values()):
            raise PlanError("回呼參數重複。")
        state = params.get("state", [""])[0]
        if not secrets.compare_digest(state.encode(), self.state.encode()):
            raise PlanError("回呼驗證失敗。")
        if "error" in params:
            raise PlanError("授權未完成。請確認帳號及同意畫面。")
        client_id = params.get("client_id", [self.client_id])[0]
        code = params.get("code", [None])[0]
        if (not code or not client_id or client_id == DYNAMIC
                or self.client_id and self.client_id != client_id):
            raise PlanError("回呼缺少授權碼或用戶端識別碼不符。")
        return client_id, code


def verify(token: str, audience: str, nonce: str) -> str:
    header = jwt.get_unverified_header(token)
    if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str) or not header["kid"]:
        raise PlanError("無法驗證登入簽章。")
    key = jwt.PyJWKClient(JWKS, timeout=8).get_signing_key_from_jwt(token).key
    claims = jwt.decode(token, key, algorithms=["RS256"], audience=audience, issuer=ISSUER,
                        leeway=5, options={"require": ["iss", "aud", "sub", "exp", "iat", "nonce"]})
    if (not claims["sub"] or not isinstance(claims["nonce"], str)
            or not secrets.compare_digest(nonce.encode(), claims["nonce"].encode())
            or claims.get("azp", audience) != audience):
        raise PlanError("身分驗證失敗。")
    return claims["sub"]


def exchange(session: Session, data: dict, attempt: Attempt, query: str, client: httpx.Client):
    client_id, code = attempt.callback(query)
    data["client"] = client_id
    session.save(data)
    response = client.post(TOKEN_URL, data={
        "grant_type": "authorization_code", "code": code, "client_id": client_id,
        "resource": RESOURCE, "code_verifier": attempt.verifier, "redirect_uri": REDIRECT,
    }, timeout=15)
    if response.status_code != 200:
        raise PlanError(f"授權碼交換失敗（HTTP {response.status_code}）。請重新執行 login。")
    payload = response.json()
    subject = verify(payload["id_token"], client_id, attempt.nonce)
    if data.get("subject", subject) != subject:
        raise PlanError("帳號與原本的登入不同，已中止。")
    grant = session.saveable(payload)
    grant["id"] = payload["id_token"]
    data.update(subject=subject, grant=grant)
    session.save(data)
    session._authorized(grant)
    return bool(grant["refresh"])


def browser_return(attempt: Attempt) -> str:
    result = []

    class Callback(BaseHTTPRequestHandler):
        timeout = 3
        def log_message(self, *args):
            pass  # Request paths include sensitive one-time values.

        def do_GET(self):
            if self.headers.get("Host") != "127.0.0.1:1455":
                self.send_error(400)
                return
            path = urlsplit(self.path)
            if path.path == attempt.start:
                self.send_response(302)
                self.send_header("Location", attempt.url)
                body = b""
            elif path.path == "/auth/callback":
                try:
                    states = parse_qs(path.query, max_num_fields=20).get("state", [])
                except ValueError:
                    states = []
                if len(states) != 1 or not secrets.compare_digest(states[0].encode(), attempt.state.encode()):
                    self.send_error(400)
                    return
                result.append(path.query)
                self.send_response(200)
                body = "已收到回應，請關閉此頁並回到終端機查看驗證結果。".encode()
            else:
                self.send_error(404)
                return
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    # The dedicated container publishes this port only on the host loopback interface.
    with HTTPServer(("0.0.0.0", 1455), Callback) as server:
        server.timeout = 1
        print("Continue with ChatGPT  請在 5 分鐘內用本機瀏覽器開啟下方連結。")
        print("http://127.0.0.1:1455" + attempt.start, flush=True)
        deadline = time.monotonic() + 300
        while not result:
            if time.monotonic() >= deadline:
                raise PlanError("登入逾時，請重新執行 login。")
            server.handle_request()
    return result[0]


def login(session: Session, client: httpx.Client, consent=False):
    with session.locked() as data:
        session.save(data)
        attempt = Attempt(data, consent)
        query = browser_return(attempt)
        renewable = exchange(session, data, attempt, query, client)
        print("已完成身分驗證，且已授權使用 ChatGPT 方案。")
        if not renewable:
            print("本次授權沒有更新憑證，過期後需重新登入。")
