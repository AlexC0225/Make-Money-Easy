"""One-shot local CLI. The normal scheduler never runs an OAuth web server."""
import argparse
import sys

import httpx

from . import ask
from .inference import list_models
from .session import PERMISSION, USAGE, PlanError, Session, http_client

PROBE = "Please reply with exactly MME_OK and no other text."


def main():
    parser = argparse.ArgumentParser(description="Make Money Easy × ChatGPT")
    parser.add_argument("action", choices=("check", "login", "consent", "models", "test", "logout"))
    parser.add_argument("--model", help="選填，填入 models 中的名稱")
    args = parser.parse_args()
    session = Session()
    print("使用 ChatGPT 方案  |  管理用量", USAGE)
    with http_client() as client:
        if args.action in ("login", "consent", "check"):
            from .login import login
            with session.locked() as data:
                active = PERMISSION in data.get("grant", {}).get("scope", "").split()
            if args.action != "check" or not active:
                login(session, client, consent=args.action == "consent")
            if args.action != "check":
                return
        if args.action == "logout":
            if session.logout(client):
                print("本機已登出。")
            else:
                raise PlanError("已清除本機憑證，遠端撤銷未確認。請至 ChatGPT 設定中斷連線。")
            return
        if args.action == "models":
            models = list_models(client, session.access(client))
            if not models:
                raise PlanError("沒有可用的訂閱模型。")
            print(*models, sep="\n")
            return
    print("只會傳送一則固定連線測試文字，會使用少量方案額度。")
    reply = ask(PROBE, model=args.model)
    if reply.strip() != "MME_OK":
        raise PlanError("已收到完整模型回覆，但內容與測試預期不同。")
    print("MME_OK  已透過 ChatGPT 方案收到測試回覆。")


if __name__ == "__main__":
    try:
        main()
    except PlanError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, httpx.HTTPError):
        print("網路、連接埠或儲存空間無法使用。請確認 1455 埠沒有被占用。", file=sys.stderr)
        sys.exit(1)
    except Exception:
        # Never echo raw IdP exceptions, tokens, callback URLs or user inputs.
        print("無法驗證授權資料。請檢查系統時間及網路後重新執行 login。", file=sys.stderr)
        sys.exit(1)
