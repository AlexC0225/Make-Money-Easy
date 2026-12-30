"""Text-only Sign in with ChatGPT requests. Never read a platform API key."""
import json
import re

import httpx

from .session import RESOURCE, USAGE, PlanError

_LIMIT = f"請到 {USAGE} 查看方案與應用程式用量。"
_STATUS = {
    400: "請確認模型與請求參數是否支援訂閱額度。",
    401: "請檢查 ChatGPT 登入狀態與授權。",
    403: "請確認帳號、工作區和地區是否允許使用訂閱額度。",
    429: "已達用量或速率限制。" + _LIMIT,
    503: "服務暫時無法使用，請稍後再試。",
}
_CODES = {
    "subscription_sharing_usage_limit_exceeded": _STATUS[429],
    "subscription_sharing_usage_unavailable": _STATUS[503],
    "subscription_sharing_user_unavailable": _STATUS[503],
    "subscription_sharing_user_not_eligible": _STATUS[403],
    "subscription_sharing_invalid_user": _STATUS[401],
    "subscription_sharing_unsupported_capability": _STATUS[400],
    "subscription_sharing_route_not_supported": "訂閱額度不支援此 API 路徑。",
}


def _failure(response, payload):
    # Upstream details, messages and arbitrary codes may contain user input.
    obj = payload if isinstance(payload, dict) else {}
    error = obj.get("error", obj)
    code = error.get("code") if isinstance(error, dict) else None
    message = _STATUS.get(response.status_code, "模型請求失敗，未取得完整結果。")
    info = [f"HTTP {response.status_code}"]
    if isinstance(code, str) and code in _CODES:
        info.append(code)
        message = _CODES[code]
    request_id = response.headers.get("x-request-id", "")
    if re.fullmatch(r"req_[a-zA-Z0-9_-]{1,80}", request_id):
        info.append(request_id)
    return PlanError(f"{message}（{', '.join(info)}）")


def _check(response):
    if not response.is_success:
        response.read()
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        raise _failure(response, payload)


def _headers(token):
    if not token or token.startswith("sk-") or not re.fullmatch(r"[!-~]+", token):
        raise PlanError("請使用 ChatGPT 登入授權。")
    return {"Authorization": f"Bearer {token}"}


def list_models(client: httpx.Client, token: str) -> list[str]:
    """Preserve the model ordering for this specific ChatGPT account."""
    try:
        r = client.get(f"{RESOURCE}/models", headers=_headers(token), follow_redirects=False)
        _check(r)
        data = r.json()
    except (ValueError, httpx.HTTPError):
        raise PlanError("無法取得 ChatGPT 模型清單，請檢查連線。") from None
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        raise PlanError("無法辨識 ChatGPT 訂閱模型清單。")
    return [
        m["slug"] for m in models
        if isinstance(m, dict) and m.get("visibility") == "list"
        and isinstance(m.get("slug"), str) and m["slug"].strip()
    ]


def _events(response):
    """Read SSE data records, allowing comments and multiple data lines."""
    data = []
    for line in response.iter_lines():
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        elif not line and data:
            raw = "\n".join(data)
            data.clear()
            if raw == "[DONE]":
                return
            item = json.loads(raw)
            if not isinstance(item, dict):
                raise ValueError
            yield item


def run_inference(client: httpx.Client, token: str, prompt: str, model: str | None = None) -> str:
    return inference_with_model(client, token, prompt, model)[0]


def inference_with_model(client: httpx.Client, token: str, prompt: str,
                         model: str | None = None) -> tuple[str, str]:
    """Return text only after response.completed. Never retry or fall back."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise PlanError("請輸入測試內容。")
    models = list_models(client, token)
    if not models:
        raise PlanError("這個帳號目前沒有可用的訂閱模型。")
    if model is None:
        model = models[0]
    if model not in models:
        raise PlanError("這個帳號的訂閱模型清單中沒有指定的模型。")
    body = {
        "model": model, "input": [{"role": "user", "content": prompt}],
        "store": False, "stream": True,
    }
    chunks = []
    size = 0
    try:
        with client.stream("POST", f"{RESOURCE}/responses", headers=_headers(token),
                           json=body, follow_redirects=False) as r:
            _check(r)
            for event in _events(r):
                kind = event.get("type")
                if kind == "response.output_text.delta":
                    if not isinstance(event.get("delta"), str):
                        raise ValueError
                    size += len(event["delta"])
                    if size > 24000:
                        raise ValueError
                    chunks.append(event["delta"])
                elif kind in ("response.failed", "error", "response.incomplete"):
                    raise _failure(r, event.get("response", event))
                elif kind == "response.completed":
                    text = "".join(chunks)
                    if not text.strip():
                        raise PlanError("回應已完成，但沒有文字內容。")
                    return text, model
    except (httpx.HTTPError, ValueError):
        raise PlanError("回應中斷或格式錯誤，已捨棄不完整內容。") from None
    raise PlanError("串流未收到完成事件，已捨棄不完整內容。")
