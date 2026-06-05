"""草稿箱发布。"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from lib.builder import load_draft_pending
from lib.guides import ENV_GUIDE, PUBLISH_CONFIRM_MSG
from lib.paths import DRAFT_CONFIG_FILE, PUBLISH_RESULT_FILE, ROOT, STATE_DIR


def _fetch_source_htmls_for_cover(sources: list[dict], limit: int = 3) -> list[str]:
    """从来源文章 HTML 提取封面（合集稿本身常无图）。"""
    try:
        from lib.cdp import check_cdp_available, fetch_article_text, get_mp_tab_ws
        from lib.session import live_session_from_cdp

        live_session_from_cdp()
        check_cdp_available()
        ws_url = get_mp_tab_ws()
    except Exception:
        return []

    htmls: list[str] = []
    for s in sources[:limit]:
        url = (s.get("url") or "").strip()
        if not url:
            continue
        try:
            body = fetch_article_text(ws_url, url, wait_sec=14)
            if body.get("html") and "mmbiz" in body["html"]:
                htmls.append(body["html"])
                break
        except Exception:
            continue
    return htmls


def load_draft_credentials() -> tuple[str, str]:
    aid = os.environ.get("WECHAT_APPID", "")
    sec = os.environ.get("WECHAT_APPSECRET", "")
    if DRAFT_CONFIG_FILE.is_file():
        try:
            cfg = json.loads(DRAFT_CONFIG_FILE.read_text(encoding="utf-8"))
            aid = aid or cfg.get("appid", "")
            sec = sec or cfg.get("appsecret", "")
        except (json.JSONDecodeError, OSError):
            pass
    if not aid or not sec:
        raise RuntimeError(ENV_GUIDE)
    return aid, sec


def save_publish_result(result: dict) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    result["published_at"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    PUBLISH_RESULT_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return PUBLISH_RESULT_FILE


def run_publish(*, confirm: bool) -> int:
    if not confirm:
        print(PUBLISH_CONFIRM_MSG)
        return 1

    try:
        pending = load_draft_pending()
        appid, appsecret = load_draft_credentials()
    except (FileNotFoundError, RuntimeError) as e:
        print(e)
        return 2

    html_path = Path(pending["html_path"])
    if not html_path.is_absolute():
        html_path = ROOT / html_path
    if not html_path.is_file():
        print(f"HTML 不存在: {html_path}")
        return 1

    html = html_path.read_text(encoding="utf-8")
    scripts_dir = ROOT / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from wechat_auto_workflow import publish_html_draft  # noqa: E402

    source_htmls = _fetch_source_htmls_for_cover(pending.get("sources") or [])

    media_id = publish_html_draft(
        title=pending["title"],
        content_html=html,
        digest=pending.get("digest", ""),
        author="AI精选",
        appid=appid,
        appsecret=appsecret,
        source_htmls=source_htmls or None,
    )
    save_publish_result({"media_id": media_id, "title": pending["title"]})
    print(f"✓ 草稿已写入 media_id={media_id}")
    print("请在 mp.weixin.qq.com → 内容与互动 → 草稿箱 中预览并发布。")
    return 0
