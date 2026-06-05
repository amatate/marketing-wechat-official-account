"""合集 HTML 构建。"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

from lib.fetcher import load_articles_json
from lib.paths import DIGEST_HTML, DRAFT_PENDING_FILE, OUTPUT_DIR, ROOT, STATE_DIR

def _account_names(sources: list[dict]) -> list[str]:
    return list(dict.fromkeys(s["name"] for s in sources if s.get("name")))


def roundup_digest_for(sources: list[dict]) -> str:
    names = _account_names(sources)
    if len(names) == 1:
        return f"收录「{names[0]}」最新发布日推送，附原文链接与导读。"
    joined = "、".join(names)
    return f"本期精选 {joined} 最新推送，一文速览，附原文链接。"


def roundup_title_for(sources: list[dict]) -> str:
    tz = timezone(timedelta(hours=8))
    today = datetime.now(tz).strftime("%Y年%m月%d日")
    names = _account_names(sources)
    if len(names) == 1:
        return f"{names[0]}精选｜{today}"
    if len(names) <= 3:
        return f"{'·'.join(names)}精选｜{today}"
    return f"公众号精选｜{today}"


def _format_published_at(ts: int) -> str:
    if not ts:
        return ""
    tz = timezone(timedelta(hours=8))
    return datetime.fromtimestamp(ts, tz=tz).strftime("%Y-%m-%d %H:%M")


def compose_hotspot_article(sources: list[dict], digest: str) -> str:
    accounts = list(dict.fromkeys(s["name"] for s in sources))
    intro = (
        f"本期共收录 <strong>{len(sources)}</strong> 篇推送，"
        f"来自 <strong>{'、'.join(accounts)}</strong>。"
        "以下为各号最新发布日文章导读，点击链接可阅读原文。"
    )
    parts = [
        f'<p style="color:#666;line-height:1.8;border-left:3px solid #4a90d9;'
        f'padding:8px 16px;background:#f9f9f9;">{digest}<br/>{intro}</p>',
        '<h2 style="font-size:18px;margin:24px 0 12px;">📌 本期看点</h2><ul style="line-height:1.9;">',
    ]
    for s in sources:
        highlight = s.get("highlight") or s.get("digest") or s.get("title", "")
        parts.append(f'<li><strong>{s["name"]}</strong>：{highlight}</li>')
    parts.append("</ul>")
    for s in sources:
        title = s.get("title", "")
        when = _format_published_at(int(s.get("published_at") or 0))
        meta = f'{s["name"]}' + (f" · {when}" if when else "")
        parts.append(f'<h2 style="font-size:18px;margin:24px 0 8px;">{title}</h2>')
        parts.append(f'<p style="font-size:13px;color:#888;margin:0 0 12px;">{meta}</p>')
        if s.get("digest"):
            parts.append(
                f'<p style="font-size:15px;line-height:1.8;color:#333;text-align:justify;">'
                f'{s["digest"]}</p>'
            )
        parts.append(
            f'<p style="font-size:13px;color:#576b95;margin:8px 0 20px;">'
            f'<a href="{s["url"]}">阅读原文 → {s["name"]}</a></p>'
        )
    parts.append(
        '<hr/><p style="font-size:12px;color:#999;">'
        "本文由 AI 行业公众号公开推送整理，版权归原作者，仅供学习交流。"
        "</p>"
    )
    return "\n".join(parts)


def build_roundup_html(sources: list[dict], digest: str) -> str:
    parts = [compose_hotspot_article(sources, digest)]
    parts.append('<h2 style="font-size:18px;margin:28px 0 12px;">📰 原文直达</h2><ul style="line-height:2;">')
    for s in sources:
        parts.append(
            f'<li><strong>{s["name"]}</strong>：'
            f'<a href="{s["url"]}">{s["title"]}</a>'
            f'<br/><span style="color:#666;font-size:14px;">{s["digest"]}</span></li>'
        )
    parts.append("</ul>")
    return "\n".join(parts)


def build_draft_pending(sources: list[dict], html_path: str) -> dict:
    return {
        "title": roundup_title_for(sources),
        "digest": roundup_digest_for(sources),
        "html_path": html_path,
        "sources": sources,
    }


def save_draft_pending(meta: dict) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    DRAFT_PENDING_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return DRAFT_PENDING_FILE


def load_draft_pending() -> dict:
    if not DRAFT_PENDING_FILE.is_file():
        raise FileNotFoundError(f"未找到 {DRAFT_PENDING_FILE}，请先运行: python wechat.py build")
    return json.loads(DRAFT_PENDING_FILE.read_text(encoding="utf-8"))


def run_build() -> int:
    try:
        articles = load_articles_json()
    except FileNotFoundError as e:
        print(e)
        return 1

    sources = articles.get("sources", [])
    for s in sources:
        if not s.get("highlight"):
            d = s.get("digest") or s.get("title", "")
            s["highlight"] = d[:80] + ("…" if len(d) > 80 else "")

    digest = roundup_digest_for(sources)
    html = build_roundup_html(sources, digest)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    DIGEST_HTML.write_text(html, encoding="utf-8")

    rel_path = str(DIGEST_HTML.relative_to(ROOT))
    pending = build_draft_pending(sources, rel_path)
    save_draft_pending(pending)

    print(f"✓ HTML: {DIGEST_HTML}")
    print(f"✓ 待发元数据: {DRAFT_PENDING_FILE}")
    return 0
