"""Session 导出、校验与 login 命令。"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from lib.cdp import (
    CDP_HOST,
    CDP_PORT,
    check_cdp_available,
    export_cookies,
    get_mp_tab,
    is_logged_in_body,
    read_token_from_tab,
)
from lib.guides import CDP_START_CMD, ENV_GUIDE, LOGIN_GUIDE
from lib.paths import DRAFT_CONFIG_FILE, SESSION_FILE, STATE_DIR


def load_session() -> dict | None:
    if not SESSION_FILE.is_file():
        return None
    try:
        return json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def save_session(data: dict) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    SESSION_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return SESSION_FILE


def validate_session(data: dict | None) -> bool:
    if not data:
        return False
    token = str(data.get("token") or "")
    return bool(token) and token not in ("777", "EMPTY")


def session_age_hours(data: dict) -> float:
    exported = data.get("exported_at", "")
    try:
        dt = datetime.fromisoformat(exported)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - dt.astimezone(timezone.utc)
        return delta.total_seconds() / 3600
    except (ValueError, TypeError):
        return -1.0


def live_session_from_cdp(*, save: bool = False, export_cookie: bool = False) -> dict:
    """从调试 Chrome 被动读取实时 Session（不导航、不踢登录）。

    参考 CDP 附着已登录浏览器方案：手动登录一次，脚本只「附着」读取，不接管页面。
    fetch 场景仅需 token + ws_url（API 走 CDP XHR），默认不导出 cookie 以免卡住。
    """
    check_cdp_available()
    tab = get_mp_tab(require_mp=True)
    ws_url = tab["webSocketDebuggerUrl"]
    token = read_token_from_tab(ws_url, navigate=False)
    if not token or token in ("777", "EMPTY"):
        raise RuntimeError(LOGIN_GUIDE)
    if not is_logged_in_body(ws_url):
        raise RuntimeError(LOGIN_GUIDE)
    cookies: list[dict] = []
    if export_cookie:
        try:
            cookies = export_cookies(ws_url)
        except Exception:
            cookies = []
    session = {
        "exported_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "token": token,
        "cookies": cookies,
        "cdp_host": CDP_HOST,
        "cdp_port": CDP_PORT,
        "ws_url": ws_url,
        "source": "live_cdp",
    }
    if save:
        save_session(session)
    return session


def export_session_from_cdp() -> dict:
    return live_session_from_cdp(save=False)


def wait_for_login(timeout_sec: int = 180, poll_sec: int = 5) -> str:
    for _ in range(max(1, timeout_sec // poll_sec)):
        tab = get_mp_tab(require_mp=False)
        if "mp.weixin.qq.com" not in tab.get("url", ""):
            time.sleep(poll_sec)
            continue
        ws_url = tab["webSocketDebuggerUrl"]
        token = read_token_from_tab(ws_url, navigate=False)
        if token and token not in ("777", "EMPTY") and is_logged_in_body(ws_url):
            return token
        time.sleep(poll_sec)
    raise RuntimeError(LOGIN_GUIDE)


def run_login(*, wait: bool = False) -> int:
    try:
        check_cdp_available()
    except RuntimeError as e:
        print(e)
        return 2
    try:
        if wait:
            wait_for_login()
        session = live_session_from_cdp(save=True, export_cookie=True)
        n_cookies = len(session["cookies"])
        print(f"✓ session 已写入 {SESSION_FILE}")
        print(f"  token: {session['token'][:12]}…  cookies: {n_cookies}")
        if n_cookies == 0:
            print("  ⚠ cookies 为空：fetch 将全程走 CDP XHR（请保持调试 Chrome 不关）")
        return 0
    except RuntimeError as e:
        print(e)
        print(f"\n请在调试 Chrome 窗口扫码登录后重试:\n  python wechat.py login")
        return 2


def run_status() -> int:
    ok = True
    print("=== 微信公众号流水线状态 ===\n")

    try:
        check_cdp_available()
        print(f"CDP ({CDP_HOST}:{CDP_PORT}): ✓ 可用")
    except RuntimeError:
        print(f"CDP ({CDP_HOST}:{CDP_PORT}): ✗ 不可用")
        print(CDP_START_CMD)
        ok = False

    session = load_session()
    if validate_session(session):
        age = session_age_hours(session)
        print(f"Session: ✓ token={str(session.get('token', ''))[:12]}… ({age:.1f}h 前导出)")
    else:
        print("Session: ✗ 缺失或无效 → python wechat.py login")
        ok = False

    if DRAFT_CONFIG_FILE.is_file():
        print(f"草稿凭证: ✓ {DRAFT_CONFIG_FILE}")
    else:
        print(f"草稿凭证: ✗ 未配置 → {ENV_GUIDE[:80]}…")

    return 0 if ok else 2
