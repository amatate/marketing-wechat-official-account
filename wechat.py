#!/usr/bin/env python3
"""
微信公众号合集流水线 CLI。

用法:
  python wechat.py login
  python wechat.py status
  python wechat.py fetch
  python wechat.py build
  python wechat.py preview [--open]
  python wechat.py publish --confirm

Agent 仅允许调用上述子命令，禁止 import lib 或 wechat_auto_workflow 即兴拼装。
"""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.builder import load_draft_pending, run_build  # noqa: E402
from lib.draft import run_publish  # noqa: E402
from lib.fetcher import run_fetch  # noqa: E402
from lib.paths import ROOT as PROJECT_ROOT  # noqa: E402
from lib.session import run_login, run_status  # noqa: E402


def cmd_preview(*, open_browser: bool) -> int:
    try:
        pending = load_draft_pending()
    except FileNotFoundError as e:
        print(e)
        return 1

    html_path = Path(pending["html_path"])
    if not html_path.is_absolute():
        html_path = PROJECT_ROOT / html_path

    print(f"标题: {pending['title']}")
    print(f"摘要: {pending.get('digest', '')}")
    print(f"HTML: {html_path}")
    print("\n--- 来源 ---")
    for s in pending.get("sources", []):
        print(f"■ {s.get('name')}: {s.get('title', '')[:60]}")
        print(f"  {s.get('digest', '')[:60]}")

    if open_browser and html_path.is_file():
        webbrowser.open(html_path.as_uri())
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="wechat",
        description="微信公众号合集流水线（login → fetch → build → preview → publish）",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("login", help="导出 mp 后台 session（需调试 Chrome 已登录）")
    sub.add_parser("status", help="检查 CDP / session / 草稿凭证")
    p_fetch = sub.add_parser("fetch", help="采集 config/accounts.yaml 中的公众号最新文")
    p_fetch.add_argument("--accounts", nargs="+", metavar="NAME", help="覆盖账号列表")
    sub.add_parser("build", help="生成 output/digest.html 与 state/draft_pending.json")
    p_prev = sub.add_parser("preview", help="只读预览待发草稿")
    p_prev.add_argument("--open", action="store_true", help="用系统浏览器打开 HTML")
    p_pub = sub.add_parser("publish", help="写入微信公众号草稿箱")
    p_pub.add_argument(
        "--confirm",
        action="store_true",
        help="确认发布（必填，防误发）",
    )

    args = parser.parse_args()

    if args.cmd == "login":
        sys.exit(run_login())
    if args.cmd == "status":
        sys.exit(run_status())
    if args.cmd == "fetch":
        sys.exit(run_fetch(accounts=args.accounts))
    if args.cmd == "build":
        sys.exit(run_build())
    if args.cmd == "preview":
        sys.exit(cmd_preview(open_browser=args.open))
    if args.cmd == "publish":
        sys.exit(run_publish(confirm=args.confirm))

    parser.print_help()
    sys.exit(1)


if __name__ == "__main__":
    main()
