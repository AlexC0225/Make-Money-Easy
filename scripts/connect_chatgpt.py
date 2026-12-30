"""Open the one-time loopback URL in the user's browser, never in service logs."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import webbrowser


def main():
    parser = argparse.ArgumentParser(description="Continue with ChatGPT")
    parser.add_argument("--test", action="store_true", help="登入後使用少量方案額度傳送一次固定短句")
    parser.add_argument("--consent", action="store_true", help="重新要求使用 ChatGPT 方案的授權")
    args = parser.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors="replace")
    command = ["docker", "compose", "run", "--rm", "--no-deps", "-T"]
    path = Path(__file__).resolve().parents[1]
    print("Continue with ChatGPT  請在本機瀏覽器登入並確認授權。", flush=True)
    if args.test:
        print("登入後會用少量方案額度測試一次。", flush=True)
    with subprocess.Popen(command + ["--build", "--service-ports", "chatgpt",
                                     "consent" if args.consent else "login"],
                          cwd=path, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                          errors="replace") as proc:
        for line in proc.stdout:
            link = line.strip()
            if re.fullmatch(r"http://127\.0\.0\.1:1455/[A-Za-z0-9_-]{24}", link):
                if not webbrowser.open(link):
                    print("瀏覽器無法開啟。請在本機終端執行 docs 中的手動登入指令。", flush=True)
            elif "http" not in line.lower():
                print(line, end="", flush=True)
    if proc.returncode or not args.test:
        return proc.returncode
    return subprocess.run(command + ["chatgpt", "test"], cwd=path).returncode


if __name__ == "__main__":
    sys.exit(main())
