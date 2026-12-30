"""Single-user Linux Docker session. No API key path and no HTTP listener."""
from __future__ import annotations

import fcntl
import json
import os
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
TOKEN_URL = ISSUER + "/api/accounts/oauth/token"
PERMISSION = "chatgpt.tokens.use.direct"
USAGE = "https://chatgpt.com/settings/usage"
INVALID_GRANTS = {
    "invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
    "refresh_token_invalidated", "refresh_token_reused",
}


class PlanError(RuntimeError):
    """A short message safe for the console."""


def http_client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(90, connect=10), trust_env=False,
                        follow_redirects=False)


class Session:
    def __init__(self, folder: Path | None = None):
        self.folder = folder or Path("/var/lib/mme-plan")
        self.file = self.folder / "session.json"

    @contextmanager
    def locked(self):
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.folder / ".lock").open("a") as lock:
            # The auth CLI and scheduler can both touch a rotating token.
            deadline = time.monotonic() + 20
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise PlanError("另一個程序正在登入或更新授權，請稍後再試。")
                    time.sleep(0.1)
            if self.file.exists():
                data = json.loads(self.file.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not data.get("host"):
                    raise PlanError("授權資料格式不正確。請檢查 Docker volume。")
            else:
                data = {"host": uuid.uuid4().urn}
            yield data

    def save(self, data: dict):
        fd, name = tempfile.mkstemp(dir=self.folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(data, out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(name, self.file)
            directory = os.open(self.folder, os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(name).unlink(missing_ok=True)

    def clear(self, data: dict):
        # Keep registration and verified identity for reconnecting this profile.
        data.pop("grant", None)
        self.save(data)

    @staticmethod
    def saveable(payload: dict, old: dict | None = None) -> dict:
        old = old or {}
        ttl = payload.get("expires_in")
        if (not isinstance(ttl, int) or ttl <= 0
                or str(payload.get("token_type", "")).lower() != "bearer"
                or not isinstance(payload.get("access_token"), str)
                or not payload["access_token"]):
            raise PlanError("登入伺服器回傳的授權資料不完整，請重新登入。")
        scopes = payload.get("scope", old.get("scope", ""))
        if not isinstance(scopes, str):
            raise PlanError("無法辨識授權範圍，請重新登入。")
        refresh = payload.get("refresh_token")
        if not isinstance(refresh, str) or not refresh:
            refresh = None
        # Never use an unverified ID token from a refresh for identity.
        return {"access": payload["access_token"], "refresh": refresh,
                "scope": scopes, "expires": int(time.time()) + ttl,
                "id": old.get("id")}

    def access(self, client: httpx.Client) -> str:
        with self.locked() as data:
            grant = data.get("grant")
            if not grant:
                raise PlanError("尚未連線，請先執行 login。")
            self._authorized(grant)
            now = time.time()
            if now >= grant["expires"] - 60:
                if not grant.get("refresh"):
                    if now < grant["expires"] - 5:
                        return grant["access"]
                    raise PlanError("授權已過期，請重新執行 login。")
                res = client.post(TOKEN_URL, data={
                    "grant_type": "refresh_token", "client_id": data["client"],
                    "refresh_token": grant["refresh"], "resource": RESOURCE,
                }, timeout=15)
                if res.status_code != 200:
                    try:
                        err = res.json().get("error")
                        if isinstance(err, dict):
                            err = err.get("code")
                    except (ValueError, AttributeError):
                        err = None
                    if res.status_code in (400, 401, 403) and isinstance(err, str) and err in INVALID_GRANTS:
                        self.clear(data)
                        raise PlanError("授權已失效。請再次執行 login。")
                    raise PlanError(f"暫時無法更新授權（HTTP {res.status_code}）。已停止請求。")
                grant = self.saveable(res.json(), grant)
                data["grant"] = grant
                self.save(data)
                self._authorized(grant)
            return grant["access"]

    @staticmethod
    def _authorized(grant):
        if PERMISSION not in grant.get("scope", "").split():
            raise PlanError("帳號尚未允許使用 ChatGPT 方案。請用 consent 重新授權。")

    def logout(self, client: httpx.Client) -> bool:
        with self.locked() as data:
            refresh = data.get("grant", {}).get("refresh")
            try:
                if not refresh:
                    return True
                for attempt in range(2):
                    try:
                        config = client.get(ISSUER + "/.well-known/openid-configuration",
                                            timeout=8).raise_for_status().json()
                        uri = config["revocation_endpoint"]
                        url = urlsplit(uri)
                        if (config["issuer"] != ISSUER or url.scheme != "https"
                                or url.netloc != "auth.openai.com"):
                            return False
                        res = client.post(uri, data={"token": refresh,
                            "token_type_hint": "refresh_token", "client_id": data["client"]},
                            timeout=8)
                        if res.status_code < 500:
                            return res.status_code == 200
                    except (httpx.HTTPError, ValueError, KeyError, TypeError):
                        pass
                    if not attempt:
                        time.sleep(1)
                return False
            finally:
                self.clear(data)
