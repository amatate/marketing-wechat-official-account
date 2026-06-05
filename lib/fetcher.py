"""公众号文章采集。"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import yaml

from lib.cdp import fetch_article_text
from lib.guides import ARTICLE_LIST_EMPTY_GUIDE, LOGIN_GUIDE
from lib.mp_client import MpClient
from lib.paths import ACCOUNTS_FILE, ARTICLES_FILE, STATE_DIR
from lib.session import live_session_from_cdp

_CN_TZ = timezone(timedelta(hours=8))
_LIST_PAGE_SIZE = 30


def _digest_from_article_text(text: str, max_len: int = 200) -> str:
    paras = [
        p.strip()
        for p in text.split("\n")
        if len(p.strip()) > 30
        and "关注" not in p[:12]
        and "星标" not in p
        and not p.startswith("【新智元导读】")
    ]
    return (paras[0] if paras else text.strip())[:max_len]


def _article_ts(article: dict) -> int:
    return int(article.get("update_time") or article.get("create_time") or 0)


def _article_date_str(article: dict) -> str:
    ts = _article_ts(article)
    if ts <= 0:
        return ""
    return datetime.fromtimestamp(ts, tz=_CN_TZ).strftime("%Y-%m-%d")


def articles_on_latest_day(ranked: list[dict]) -> list[dict]:
    """取列表中「最新发布日」当天的全部文章（按时间倒序）。"""
    dated = [a for a in ranked if _article_date_str(a)]
    if not dated:
        return ranked[:1] if ranked else []
    latest_day = max(_article_date_str(a) for a in dated)
    same_day = [a for a in dated if _article_date_str(a) == latest_day]
    same_day.sort(key=_article_ts, reverse=True)
    return same_day


def load_accounts_from_yaml() -> list[str]:
    data = yaml.safe_load(ACCOUNTS_FILE.read_text(encoding="utf-8"))
    return [a["name"] for a in data.get("accounts", []) if a.get("name")]


def _fetch_one_article(
    latest: dict,
    account_name: str,
    nickname: str,
    ws_url: str,
) -> dict:
    link = (latest.get("link") or "").strip()
    title = (latest.get("title") or "").strip()
    if not link:
        raise RuntimeError(ARTICLE_LIST_EMPTY_GUIDE.format(account=account_name))

    body: dict = {}
    for wait in (18, 25):
        body = fetch_article_text(ws_url, link, wait_sec=wait)
        if body.get("error") != "NO_CONTENT":
            break

    if body.get("error"):
        list_digest = (latest.get("digest") or "").strip() or title
        return {
            "name": account_name,
            "title": title,
            "url": link,
            "digest": list_digest,
            "highlight": list_digest[:80] + ("…" if len(list_digest) > 80 else ""),
            "nickname": nickname,
            "published_at": _article_ts(latest),
            "body_skipped": True,
        }

    digest = (latest.get("digest") or "").strip() or _digest_from_article_text(body.get("text", ""))
    return {
        "name": account_name,
        "title": title,
        "url": link,
        "digest": digest,
        "highlight": digest[:80] + ("…" if len(digest) > 80 else ""),
        "nickname": nickname,
        "published_at": _article_ts(latest),
        "body_skipped": False,
    }


def fetch_account_latest_day(client: MpClient, account_name: str, ws_url: str) -> list[dict]:
    """采集公众号最新发布日的全部文章（含统计推送）。"""
    account = client.search_biz(account_name)
    articles = client.list_ex(account["fakeid"], count=_LIST_PAGE_SIZE)
    if not articles:
        raise RuntimeError(ARTICLE_LIST_EMPTY_GUIDE.format(account=account_name))

    ranked = sorted(articles, key=_article_ts, reverse=True)
    day_articles = articles_on_latest_day(ranked)
    nickname = account.get("nickname", account_name)

    results = []
    for i, item in enumerate(day_articles):
        if i:
            time.sleep(1.5)
        results.append(_fetch_one_article(item, account_name, nickname, ws_url))
    return results


def write_articles_json(sources: list[dict]) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "fetched_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "sources": sources,
    }
    ARTICLES_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return ARTICLES_FILE


def load_articles_json() -> dict:
    if not ARTICLES_FILE.is_file():
        raise FileNotFoundError(f"未找到 {ARTICLES_FILE}，请先运行: python wechat.py fetch")
    return json.loads(ARTICLES_FILE.read_text(encoding="utf-8"))


def run_fetch(accounts: list[str] | None = None) -> int:
    try:
        session = live_session_from_cdp(save=True)
        print(f"✓ 已附着调试 Chrome（token={session['token'][:8]}…）")
    except RuntimeError as e:
        print(e)
        return 2

    names = accounts or load_accounts_from_yaml()
    if not names:
        print("未配置公众号，请编辑 config/accounts.yaml")
        return 1

    client = MpClient(session, cdp_only=True)
    ws_url = session["ws_url"]

    sources: list[dict] = []
    for i, name in enumerate(names):
        if i:
            time.sleep(2)
        print(f"采集: {name}…")
        batch = fetch_account_latest_day(client, name, ws_url)
        day = _article_date_str({"update_time": batch[0].get("published_at", 0)}) if batch else ""
        print(f"  最新日 {day or '?'}：{len(batch)} 篇")
        sources.extend(batch)

    write_articles_json(sources)
    print(f"\n✓ 已写入 {ARTICLES_FILE}（共 {len(sources)} 篇）")
    for s in sources:
        flag = " (仅元数据)" if s.get("body_skipped") else ""
        print(f"■ {s['name']}: {s['title'][:55]}{flag}")
    return 0
