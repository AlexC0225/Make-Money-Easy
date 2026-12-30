"""Synchronous Python entry point for a trusted, single-user Linux container."""
import httpx

from .inference import inference_with_model
from .session import PlanError, Session, http_client

__all__ = ["ask", "ask_with_model", "PlanError"]


def ask(prompt: str, *, model: str | None = None) -> str:
    """Send only the supplied text. No DB access, tools, API keys or paid fallback."""
    return ask_with_model(prompt, model=model)[0]


def ask_with_model(prompt: str, *, model: str | None = None) -> tuple[str, str]:
    """Include the selected catalog slug for audit without another model list call."""
    try:
        with http_client() as client:
            return inference_with_model(client, Session().access(client), prompt, model)
    except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise PlanError("無法讀取或更新授權。請確認 volume 和網路連線。") from None
