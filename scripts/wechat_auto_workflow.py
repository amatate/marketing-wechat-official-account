#!/usr/bin/env python3
# DEPRECATED as public API — use `python wechat.py` CLI. Internal import only until phase 2.
"""
微信公众号内容自动化 Pipeline v2.3

流程：本地缓存 → CDP 抓文 → 图片本地化（URL hash）→ 内容优化 → 草稿箱 API 发布

依赖：pip install websocket-client beautifulsoup4 httpx
环境变量：WECHAT_APPID, WECHAT_APPSECRET（草稿箱发布）
          WECHAT_ARTICLE_CACHE_DIR（可选，文章抓取缓存目录）
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import json
import os
import re
import shutil
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

import httpx
import websocket
from bs4 import BeautifulSoup

CDP_HOST, CDP_PORT = "localhost", 9222

LOGIN_GUIDE = """
❌ 未检测到微信公众号后台登录态。

请按以下步骤操作：
1. 用 Chrome 打开 https://mp.weixin.qq.com 并扫码登录你的公众号
2. 启动 Remote Debugging（务必用已登录 profile，不要用空 /tmp/chrome-debug）：
   "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \\
     --remote-debugging-port=9222 \\
     --user-data-dir="$HOME/Library/Application Support/Google/Chrome" \\
     --profile-directory="Default"
3. 在 Chrome 中打开 mp.weixin.qq.com 任意后台页面，保持 Tab 不关
4. 重新运行 pipeline

说明：
- 发现他人公众号文章列表、抓取正文：必须先完成上述登录（CDP + mp.weixin.qq.com Session）
- 写入草稿箱：仅需 AppID/AppSecret（见 ~/.wechat_draft_config.json），与后台登录无关
- 禁止使用搜狗/Google/第三方 RSS 等路径替代后台登录（见 SKILL.md §6.5.1）
""".strip()

ARTICLE_LIST_EMPTY_GUIDE = """
❌ 已通过后台登录，但无法拉取目标公众号「{account}」的文章列表（app_msg_list 为空）。

请按以下步骤排查（不要改用搜狗等外部搜索）：
1. 确认 Chrome Tab 仍停留在 https://mp.weixin.qq.com 且 Session 未过期（重新扫码登录）
2. 在后台「内容与互动」→ 素材库/草稿箱，用顶部搜索框搜索该公众号名，确认能搜到账号
3. 完全退出 Chrome 后，用 SKILL.md §6.5 的命令重新启动 remote-debugging（必须用已登录 Profile）
4. 若仍为空：在 Chrome 打开该号历史消息页后重试，或请用户从微信客户端复制文章链接交给 pipeline

Agent 不得在此情况下自动改用搜狗、Google、今天看啥、BAAI 等兜底方案。
""".strip()

ENV_GUIDE = """
❌ 未设置 WECHAT_APPID / WECHAT_APPSECRET 环境变量。

写入草稿箱前请先配置：
  export WECHAT_APPID=wx你的AppID
  export WECHAT_APPSECRET=你的AppSecret

获取路径：mp.weixin.qq.com → 设置与开发 → 基本配置 → 开发者ID(AppID) / AppSecret
注意：AppSecret 仅显示一次，丢失需重置；服务器 IP 需加入白名单（errcode 40164）

也可在代码中直接传参：draft_publish(..., appid="wx...", appsecret="...")
""".strip()

IP_WHITELIST_GUIDE = """
❌ 微信 API 返回 errcode 40164：当前 IP 不在公众号白名单。

请按以下步骤操作：
1. 在运行 pipeline 的机器上获取公网 IP：
     curl -4 -s ifconfig.me
2. 登录 mp.weixin.qq.com → 设置与开发 → 基本配置 → IP白名单
3. 添加上述 IPv4 地址并保存（需管理员确认）
4. 验证（应返回 access_token 而非 40164）：
     python3 -c "import os,urllib.request,json; ..."
5. 重新运行 pipeline

说明：
- 家庭宽带 / VPN / 云服务器 / Agent 环境 IP 可能不同，需分别添加
- 不要添加 127.0.0.1 或内网 192.168.x.x
- 详见 references/api-ip-whitelist.md
""".strip()


def raise_wechat_api_error(resp: dict, context: str = "微信 API 调用") -> None:
    """根据 errcode 抛出带引导的异常。"""
    errcode = resp.get("errcode")
    if errcode == 40164:
        raise RuntimeError(f"{IP_WHITELIST_GUIDE}\n\n原始响应: {resp}")
    if errcode == 40013:
        raise RuntimeError(f"AppID 无效（errcode 40013）。请检查 WECHAT_APPID。\n原始响应: {resp}")
    if errcode == 40125:
        raise RuntimeError(
            "AppSecret 无效（errcode 40125）。请在公众号后台重置 AppSecret 并更新环境变量。\n"
            f"原始响应: {resp}"
        )
    raise RuntimeError(f"{context}失败: {resp}")


def _cdp_tabs() -> list:
    with urllib.request.urlopen(f"http://{CDP_HOST}:{CDP_PORT}/json", timeout=5) as r:
        return json.loads(r.read())


def _cdp_open_tab(url: str) -> tuple[str, str]:
    """新建 Tab 并打开 URL，返回 (webSocketDebuggerUrl, tab_id)。"""
    new_url = (
        f"http://{CDP_HOST}:{CDP_PORT}/json/new?"
        f"{urllib.parse.quote(url, safe='')}"
    )
    req = urllib.request.Request(new_url, method="PUT")
    with urllib.request.urlopen(req, timeout=15) as r:
        tab = json.loads(r.read())
    return tab["webSocketDebuggerUrl"], tab["id"]


def _cdp_close_tab(tab_id: str) -> None:
    try:
        urllib.request.urlopen(
            f"http://{CDP_HOST}:{CDP_PORT}/json/close/{tab_id}", timeout=5
        )
    except Exception:
        pass


def check_cdp_available() -> None:
    """CDP 端口是否可用。"""
    try:
        tabs = _cdp_tabs()
    except Exception as e:
        raise RuntimeError(
            f"Chrome CDP 不可用（{CDP_HOST}:{CDP_PORT}）。\n{LOGIN_GUIDE}\n\n原始错误: {e}"
        ) from e
    if not tabs:
        raise RuntimeError(f"Chrome CDP 无 Tab。\n{LOGIN_GUIDE}")


def check_mp_login(ws_url: str | None = None) -> dict:
    """检查是否已登录 mp.weixin.qq.com。返回 fetch_credentials 结果。"""
    check_cdp_available()
    tabs = _cdp_tabs()
    mp_tab = next((t for t in tabs if "mp.weixin.qq.com" in t.get("url", "")), None)
    if not mp_tab:
        raise RuntimeError(
            "Chrome 已开启 CDP，但没有 mp.weixin.qq.com 的 Tab。\n"
            f"{LOGIN_GUIDE}"
        )
    cred = fetch_credentials(skip_check=True)
    token = cred.get("token") or ""
    if not token or token in ("777", "EMPTY"):
        token = ensure_token(cred["ws_url"], token)
    if not token or token in ("777", "EMPTY"):
        raise RuntimeError(
            "mp.weixin.qq.com Tab 存在，但未获取到有效 token（可能未登录或 Session 过期）。\n"
            f"{LOGIN_GUIDE}"
        )
    cred["token"] = token
    return cred


def check_api_credentials(appid: str = "", appsecret: str = "") -> tuple[str, str]:
    """检查 AppID/AppSecret，缺失时抛出带引导的异常。"""
    aid = appid or os.environ.get("WECHAT_APPID", "")
    sec = appsecret or os.environ.get("WECHAT_APPSECRET", "")
    if not aid or not sec:
        raise RuntimeError(ENV_GUIDE)
    return aid, sec


def fetch_credentials(skip_check: bool = False) -> dict:
    """从 Chrome CDP 提取 ws_url，并尝试读取 token。"""
    if not skip_check:
        check_cdp_available()
    tabs = _cdp_tabs()
    tab = next((t for t in tabs if "mp.weixin.qq.com" in t.get("url", "")), None)
    if not tab:
        tab = tabs[0] if tabs else None
    if not tab:
        raise RuntimeError(f"Chrome CDP 无可用 Tab。\n{LOGIN_GUIDE}")
    ws_url = tab["webSocketDebuggerUrl"]
    token = ""
    m = re.search(r"[?&]token=(\d+)", tab.get("url", ""))
    if m:
        token = m.group(1)
    if not token:
        token = _cdp_eval(ws_url, """
(function(){
  var p=new URLSearchParams(location.search);
  return String(p.get('token')||window.wxtoken||'');
})()
""") or ""
    return {"ws_url": ws_url, "token": token, "cookie": ""}


def _cdp_eval(ws_url: str, expression: str, await_promise: bool = False) -> str:
    ws = websocket.create_connection(ws_url, suppress_origin=True, timeout=30)
    params = {"expression": expression, "returnByValue": True}
    if await_promise:
        params["awaitPromise"] = True
    ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": params}))
    value = ""
    for _ in range(100):
        resp = json.loads(ws.recv())
        if resp.get("id") == 1:
            value = resp.get("result", {}).get("result", {}).get("value", "")
            break
    ws.close()
    return value if value is not None else ""


def cdp_xhr(ws_url: str, js: str) -> str:
    """在浏览器上下文执行同步 XHR，返回 responseText。"""
    # 勿写 `return\\n(expr)`：换行会触发 ASI，导致 return 空值
    expr = js.strip()
    wrapped = (
        f"(function(){{ try {{ var __r={expr}; return __r; }}"
        f" catch(e) {{ return JSON.stringify({{error:String(e)}}); }} }})()"
    )
    return _cdp_eval(ws_url, wrapped)


def ensure_token(ws_url: str, token: str = "") -> str:
    """导航到后台首页，获取 URL 中的 token。"""
    if token and token != "777":
        return token
    ws = websocket.create_connection(ws_url, suppress_origin=True, timeout=30)
    ws.send(json.dumps({"id": 1, "method": "Page.navigate",
                        "params": {"url": "https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN"}}))
    time.sleep(5)
    ws.send(json.dumps({"id": 2, "method": "Runtime.evaluate", "params": {
        "expression": "location.href", "returnByValue": True}}))
    href = ""
    for _ in range(30):
        r = json.loads(ws.recv())
        if r.get("id") == 2:
            href = r.get("result", {}).get("result", {}).get("value", "")
            break
    ws.close()
    m = re.search(r"token=(\d+)", href or "")
    return m.group(1) if m else token or "777"


def search_account(token: str, query: str, ws_url: str) -> dict:
    encoded = urllib.parse.quote(query)
    raw = cdp_xhr(ws_url, f"""
(function(){{
  var x=new XMLHttpRequest();
  x.open('GET','https://mp.weixin.qq.com/cgi-bin/searchbiz?action=search_biz&lang=zh_CN&session_token={token}&query={encoded}&token={token}&f=json&ajax=1',false);
  x.withCredentials=true; x.send(null); return x.responseText;
}})()
""")
    data = json.loads(raw)
    if data.get("base_resp", {}).get("ret") != 0 or not data.get("list"):
        raise RuntimeError(f"未找到公众号: {query} → {data.get('base_resp')}")
    for item in data["list"]:
        if query in item.get("nickname", "") or query in item.get("alias", ""):
            return item
    return data["list"][0]


def _fakeid_for_list_ex(fakeid: str) -> str:
    """list_ex 使用 searchbiz 返回的 fakeid（base64），勿解码为数字 uin。"""
    return fakeid


def list_articles(token: str, fakeid: str, count: int = 15, ws_url: str = "",
                  query: str = "") -> list:
    """list_ex（type=9）：群发/素材库文章。需 mp.weixin.qq.com 后台 CDP 登录态。"""
    fid = urllib.parse.quote(_fakeid_for_list_ex(fakeid), safe="")
    q = f"&query={urllib.parse.quote(query)}" if query else ""
    raw = cdp_xhr(ws_url, f"""
(function(){{
  var x=new XMLHttpRequest();
  x.open('GET','https://mp.weixin.qq.com/cgi-bin/appmsg?action=list_ex&begin=0&count={count}&fakeid={fid}&type=9{q}&token={token}&lang=zh_CN&f=json&ajax=1',false);
  x.withCredentials=true; x.send(null); return x.responseText;
}})()
""")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if data.get("base_resp", {}).get("ret") != 0:
        return []
    return data.get("app_msg_list", [])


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


def fetch_latest_article_via_mp(account_name: str, *, count: int = 1) -> dict:
    """
    经微信公众平台后台（CDP + 已登录 Session）获取目标公众号最新一篇文章。
    无登录或列表为空时抛出带指引的 RuntimeError，禁止调用方改用搜狗等兜底。
    """
    cred = check_mp_login()
    ws_url = cred["ws_url"]
    token = ensure_token(ws_url, cred.get("token", ""))
    account = search_account(token, account_name, ws_url)
    articles = list_articles(token, account["fakeid"], count=max(count, 8), ws_url=ws_url)
    if not articles:
        raise RuntimeError(ARTICLE_LIST_EMPTY_GUIDE.format(account=account_name))
    ranked = sorted(
        articles,
        key=lambda a: a.get("update_time", a.get("create_time", 0)),
        reverse=True,
    )
    body: dict = {}
    latest: dict = {}
    link = ""
    for candidate in ranked[:6]:
        link = candidate.get("link", "")
        if not link:
            continue
        latest = candidate
        body = fetch_article_with_cache(ws_url, link, wait_sec=18)
        if body.get("error") == "NO_CONTENT":
            body = fetch_article_with_cache(
                ws_url, link, wait_sec=25, force_refresh=True
            )
        if not body.get("error"):
            break
    else:
        latest = ranked[0]
        link = latest.get("link", "")
    if not link:
        raise RuntimeError(ARTICLE_LIST_EMPTY_GUIDE.format(account=account_name))
    if body.get("error"):
        list_title = (latest.get("title") or "").strip()
        list_digest = (latest.get("digest") or "").strip() or list_title
        if list_title and link:
            return {
                "name": account_name,
                "title": list_title,
                "url": link,
                "digest": list_digest,
                "highlight": list_digest[:80] + ("…" if len(list_digest) > 80 else ""),
                "nickname": account.get("nickname", account_name),
            }
        raise RuntimeError(f"抓取正文失败 ({account_name}): {body['error']}")
    title = (latest.get("title") or body.get("title") or "").strip()
    digest = (latest.get("digest") or "").strip() or _digest_from_article_text(body.get("text", ""))
    return {
        "name": account_name,
        "title": title,
        "url": link,
        "digest": digest,
        "highlight": digest[:80] + ("…" if len(digest) > 80 else ""),
        "nickname": account.get("nickname", account_name),
    }


def list_published_articles(token: str, count: int = 20, ws_url: str = "") -> list:
    """appmsgpublish（type=101_1）：完整已发布列表（含非群发）。"""
    raw = cdp_xhr(ws_url, f"""
(function(){{
  var x=new XMLHttpRequest();
  x.open('GET','https://mp.weixin.qq.com/cgi-bin/appmsgpublish?sub=list&search_field=null&begin=0&count={count}&type=101_1&token={token}&lang=zh_CN&f=json&ajax=1',false);
  x.withCredentials=true; x.send(null); return x.responseText;
}})()
""")
    data = json.loads(raw)
    if data.get("base_resp", {}).get("ret") != 0:
        return []
    page = json.loads(data.get("publish_page", "{}"))
    articles = []
    for item in page.get("publish_list", []):
        info = json.loads(item.get("publish_info", "{}"))
        for msg in info.get("appmsgex", []):
            articles.append({
                "title": msg.get("title", ""),
                "link": msg.get("link", ""),
                "digest": msg.get("digest", ""),
                "update_time": msg.get("update_time", 0),
                "create_time": msg.get("create_time", msg.get("update_time", 0)),
            })
    articles.sort(key=lambda a: a.get("update_time", 0), reverse=True)
    return articles


_ARTICLE_EVAL_JS = """
(function(){
  var e=document.getElementById('js_content');
  if(!e) return JSON.stringify({error:'NO_CONTENT'});
  var t=document.querySelector('#activity-name')||document.querySelector('h1');
  return JSON.stringify({
    title:(window.msg_title||(t&&t.innerText)||document.title||'').trim(),
    html:e.innerHTML,
    text:e.innerText
  });
})()
"""


def fetch_article_text(ws_url: str, article_url: str, wait_sec: float = 12) -> dict:
    """在新 Tab 抓取文章正文，避免 navigate 后台 Tab 导致 token 丢失。"""
    art_ws, tab_id = _cdp_open_tab(article_url)
    try:
        ws = websocket.create_connection(art_ws, suppress_origin=True, timeout=60)
        time.sleep(wait_sec)
        ws.send(json.dumps({"id": 2, "method": "Runtime.evaluate", "params": {
            "expression": _ARTICLE_EVAL_JS, "returnByValue": True}}))
        raw = ""
        for _ in range(50):
            r = json.loads(ws.recv())
            if r.get("id") == 2:
                raw = r.get("result", {}).get("result", {}).get("value", "")
                break
        ws.close()
    finally:
        _cdp_close_tab(tab_id)
    if not raw:
        return {"error": "empty_response"}
    data = json.loads(raw)
    if data.get("error"):
        return data
    text = re.sub(r"\n{3,}", "\n\n", data.get("text", ""))
    return {"title": data.get("title", ""), "html": data.get("html", ""), "text": text}


def normalize_article_url(article_url: str) -> str:
    """规范化文章 URL（用于缓存键）。"""
    url = article_url.strip()
    if url.startswith("http://"):
        url = "https://" + url[7:]
    return url.split("#")[0].split("?")[0].rstrip("/")


def article_url_slug(article_url: str) -> str:
    """从 mp.weixin.qq.com/s/{slug} 提取 slug，否则用 URL hash。"""
    url = normalize_article_url(article_url)
    m = re.search(r"/s/([^/?#]+)", url)
    if m:
        return m.group(1)
    return hashlib.md5(url.encode()).hexdigest()[:16]


def default_article_cache_dir() -> Path:
    """默认文章抓取缓存目录（可用 WECHAT_ARTICLE_CACHE_DIR 覆盖）。"""
    env = os.environ.get("WECHAT_ARTICLE_CACHE_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parent.parent / "cache" / "articles"


def _is_valid_fetch(data: dict) -> bool:
    return (
        isinstance(data, dict)
        and not data.get("error")
        and bool(data.get("html"))
        and bool(str(data.get("text", "")).strip())
    )


def _fetch_json_candidates(article_url: str, cache_dir: Path | None,
                           local_paths: list[Path | str] | None) -> list[Path]:
    """按优先级列出可能存在的缓存文件路径。"""
    candidates: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        key = str(p.resolve()) if p.exists() or not p.is_absolute() else str(p)
        if key not in seen:
            seen.add(key)
            candidates.append(p)

    for raw in local_paths or []:
        p = Path(raw).expanduser()
        if p.is_dir():
            add(p / "fetch.json")
            add(p / "article_fetch.json")
        else:
            add(p)

    slug = article_url_slug(article_url)
    for base in filter(None, [cache_dir, default_article_cache_dir()]):
        add(Path(base) / slug / "fetch.json")

    return candidates


def load_cached_article(article_url: str, *, cache_dir: Path | None = None,
                        local_paths: list[Path | str] | None = None) -> dict | None:
    """读取本地已抓取的文章。命中时返回与 fetch_article_text 相同字段 + 元数据。"""
    url = normalize_article_url(article_url)
    for path in _fetch_json_candidates(url, cache_dir, local_paths):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not _is_valid_fetch(data):
            continue
        cached_url = normalize_article_url(data.get("url", url))
        if cached_url and cached_url != url:
            if article_url_slug(cached_url) != article_url_slug(url):
                continue
        return {
            "title": data.get("title", ""),
            "html": data.get("html", ""),
            "text": data.get("text", ""),
            "url": url,
            "from_cache": True,
            "cache_path": str(path.resolve()),
            "fetched_at": data.get("fetched_at", ""),
        }
    return None


def save_article_cache(article_url: str, result: dict, *,
                       cache_dir: Path | None = None,
                       local_paths: list[Path | str] | None = None) -> list[str]:
    """保存抓取结果到本地缓存，返回写入路径列表。"""
    if not _is_valid_fetch(result):
        return []

    url = normalize_article_url(article_url)
    payload = {
        "url": url,
        "title": result.get("title", ""),
        "html": result.get("html", ""),
        "text": result.get("text", ""),
        "fetched_at": result.get("fetched_at")
        or datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "text_len": len(result.get("text", "")),
        "html_len": len(result.get("html", "")),
    }
    written: list[str] = []
    seen: set[str] = set()

    def write_json(path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        html_path = path.with_name("content.html")
        html_path.write_text(payload["html"], encoding="utf-8")
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            written.append(key)

    slug = article_url_slug(url)
    for base in filter(None, [cache_dir, default_article_cache_dir()]):
        write_json(Path(base) / slug / "fetch.json")

    for raw in local_paths or []:
        p = Path(raw).expanduser()
        target = p / "fetch.json" if p.is_dir() else p
        write_json(target)

    return written


def fetch_article_with_cache(ws_url: str, article_url: str, *,
                             cache_dir: Path | None = None,
                             local_paths: list[Path | str] | None = None,
                             force_refresh: bool = False,
                             save_cache: bool = True,
                             wait_sec: float = 12) -> dict:
    """抓取文章正文；优先返回本地缓存，未命中再走 CDP 并写回缓存。"""
    url = normalize_article_url(article_url)
    if not force_refresh:
        cached = load_cached_article(url, cache_dir=cache_dir, local_paths=local_paths)
        if cached:
            return cached

    result = fetch_article_text(ws_url, url, wait_sec=wait_sec)
    if result.get("error"):
        return result

    result["url"] = url
    result["from_cache"] = False
    result["fetched_at"] = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    if save_cache:
        paths = save_article_cache(
            url, result, cache_dir=cache_dir, local_paths=local_paths,
        )
        result["cache_path"] = paths[0] if paths else ""
    else:
        result["cache_path"] = ""
    return result


def _img_attr(tag: str, name: str) -> str:
    m = re.search(rf'{name}="([^"]*)"', tag)
    return m.group(1) if m else ""


def _cover_score(tag: str, url: str) -> float:
    """封面候选评分，越高越适合。返回 -1 表示跳过（装饰图/图标）。"""
    if "res.wx.qq.com" in url:
        return -1
    w = _img_attr(tag, "data-w") or _img_attr(tag, "data-backw") or ""
    h = _img_attr(tag, "data-backh") or ""
    ratio_s = _img_attr(tag, "data-ratio")
    try:
        w_val = int(re.sub(r"\D", "", w) or "0")
    except ValueError:
        w_val = 0
    try:
        ratio = float(ratio_s) if ratio_s else 0.0
    except ValueError:
        ratio = 0.0
    # 跳过分隔线、小图标（如新智元 85px 宽标题条）
    if w_val and w_val < 150:
        return -1
    if ratio and ratio < 0.18:
        return -1
    if ratio and ratio > 3.0:
        return -1
    return float(w_val or 578)


def extract_mmbiz_urls(html_content: str) -> list[str]:
    seen, urls = set(), []
    for tag in re.findall(r"<img[^>]+>", html_content):
        for attr in ("data-croporisrc", "data-src", "src"):
            m = re.search(rf'{attr}="([^"]+)"', tag)
            if not m:
                continue
            u = html.unescape(m.group(1))
            if u.startswith("//"):
                u = "https:" + u
            if not u or u.startswith("data:") or "mmbiz" not in u:
                continue
            key = u.split("?")[0]
            if key not in seen:
                seen.add(key)
                urls.append(u)
            break
    return urls


def extract_cover_url(html_content: str) -> str:
    """从 HTML 中选取最佳封面图 URL（禁止跨文章硬编码）。"""
    best_url, best_score = "", -1.0
    for tag in re.findall(r"<img[^>]+>", html_content):
        url = ""
        for attr in ("data-croporisrc", "data-src", "src"):
            m = re.search(rf'{attr}="([^"]+)"', tag)
            if m:
                url = html.unescape(m.group(1))
                if url.startswith("//"):
                    url = "https:" + url
                if url and not url.startswith("data:") and "mmbiz" in url:
                    break
                url = ""
        if not url:
            continue
        score = _cover_score(tag, url)
        if score > best_score:
            best_score = score
            best_url = url.split("#")[0]
    if not best_url:
        urls = extract_mmbiz_urls(html_content)
        best_url = urls[0] if urls else ""
    if not best_url:
        raise RuntimeError("无法从 HTML 中提取封面图，请指定 cover_url 或 cover_path")
    return best_url


async def _download_cover_async(url: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    key = url.split("?")[0]
    ext_m = re.search(r"wx_fmt=(\w+)", url) or re.search(r"\.(\w{3,4})(?:\?|$)", url)
    ext = (ext_m.group(1) if ext_m else "jpg").lower()
    if ext not in ("jpg", "jpeg", "png", "gif", "webp"):
        ext = "jpg"
    fname = "cover_" + hashlib.md5(key.encode()).hexdigest()[:12] + "." + ext
    path = out_dir / fname
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(url, headers={"Referer": "https://mp.weixin.qq.com/"})
        resp.raise_for_status()
        if len(resp.content) < 500:
            raise RuntimeError(f"封面图过小，可能下载失败: {url[:80]}")
        path.write_bytes(resp.content)
    return path


def download_cover(url: str, work_dir: Path) -> Path:
    return asyncio.run(_download_cover_async(url, work_dir))


def resolve_cover(*, html_content: str = "", cover_url: str = "",
                  cover_path: str = "", source_htmls: list[str] | None = None,
                  work_dir: Path | None = None) -> tuple[Path, str]:
    """
    解析封面图，返回 (本地路径, 来源 URL)。

    优先级：cover_path > cover_url > html_content > source_htmls（按顺序尝试）
    禁止复用其他任务的 img_dir 或硬编码 URL。
    """
    if cover_path:
        p = Path(cover_path)
        if not p.exists():
            raise RuntimeError(f"封面文件不存在: {cover_path}")
        return p, cover_url or "(local file)"

    work_dir = work_dir or Path("/tmp/wechat_cover_" + hashlib.md5(
        (cover_url or html_content[:200] or "x").encode()
    ).hexdigest()[:8])
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    candidates: list[str] = []
    if cover_url:
        candidates.append(cover_url)
    if html_content:
        try:
            candidates.append(extract_cover_url(html_content))
        except RuntimeError:
            pass
    for sh in source_htmls or []:
        try:
            candidates.append(extract_cover_url(sh))
        except RuntimeError:
            continue

    seen = set()
    for url in candidates:
        key = url.split("?")[0]
        if key in seen:
            continue
        seen.add(key)
        try:
            return download_cover(url, work_dir), url
        except Exception:
            continue
    raise RuntimeError(
        "无法解析封面图。请传入 cover_path / cover_url，或确保 html_content 含有效 mmbiz 图片。"
    )


async def _download_images_hash(urls: list[str], out_dir: Path, concurrency: int = 8) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(concurrency)
    mapping: dict[str, str] = {}

    async with httpx.AsyncClient(timeout=30) as client:
        async def one(url: str):
            key = url.split("?")[0]
            ext_m = re.search(r"wx_fmt=(\w+)", url) or re.search(r"\.(\w{3,4})(?:\?|$)", url)
            ext = (ext_m.group(1) if ext_m else "jpg").lower()
            if ext not in ("jpg", "jpeg", "png", "gif", "webp"):
                ext = "jpg"
            fname = hashlib.md5(key.encode()).hexdigest()[:12] + "." + ext
            async with sem:
                try:
                    resp = await client.get(url, headers={"Referer": "https://mp.weixin.qq.com/"})
                    if resp.status_code == 200 and len(resp.content) > 100:
                        (out_dir / fname).write_bytes(resp.content)
                        mapping[url] = f"images/{fname}"
                        mapping[key] = f"images/{fname}"
                except Exception:
                    pass

        await asyncio.gather(*[one(u) for u in urls])

    return mapping


def download_images_hash(html_content: str, out_dir: Path) -> dict[str, str]:
    return asyncio.run(_download_images_hash(extract_mmbiz_urls(html_content), out_dir))


def localize_images(html_content: str, url_to_local: dict[str, str]) -> str:
    final = html_content
    for remote, local in sorted(url_to_local.items(), key=lambda x: -len(x[0])):
        for ver in (remote, remote.replace("&", "&amp;")):
            for attr in ("data-croporisrc", "data-src", " src", "src"):
                final = final.replace(f'{attr}="{ver}"', f'src="{local}"')
    final = re.sub(r"<img[^>]+res\.wx\.qq\.com[^>]+>", "", final)
    return final


def prepare_draft_html(raw_html: str, digest: str, source_url: str = "",
                       strip_footer: bool = True) -> str:
    """清理 HTML、保留 mmbiz 图片 URL（草稿 API 可直接使用）。"""
    soup = BeautifulSoup(raw_html, "html.parser")
    for tag in soup(["script", "style", "mp-style"]):
        tag.decompose()
    for sec in soup.find_all("section"):
        if sec.find("mp-common-videosnap"):
            sec.decompose()
    for img in soup.find_all("img"):
        src = img.get("data-src") or img.get("src") or ""
        if not src or src.startswith("data:") or "res.wx.qq.com" in src:
            img.decompose()
            continue
        u = html.unescape(src)
        if u.startswith("//"):
            u = "https:" + u
        if "mmbiz" in u:
            u = u.split("#")[0]
        img["src"] = u
        for attr in list(img.attrs):
            if attr.startswith("data-") or attr in ("class", "style", "alt", "_width"):
                del img[attr]
    body = str(soup)
    if strip_footer:
        for marker in ("参考资料：", "秒追ASI", "编辑："):
            idx = body.find(marker)
            if idx > 0:
                body = body[:idx]
                break
    intro = (
        f'<p style="color:#666;line-height:1.8;border-left:3px solid #4a90d9;'
        f'padding:8px 16px;background:#f9f9f9;">{digest}</p>'
    )
    content = intro + body
    content = re.sub(r"(<p[^>]*>\s*<span[^>]*>\s*<br\s*/?>\s*</span>\s*</p>)+", "", content)
    if source_url:
        content += f'<p style="font-size:12px;color:#999;">原文：{source_url}</p>'
    return content


def make_editable_html(title: str, digest: str, content_html: str,
                       img_dir: Path, output_dir: Path, nickname: str = "") -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    img_out = output_dir / "images"
    if img_out.exists():
        shutil.rmtree(img_out)
    if img_dir.exists():
        shutil.copytree(img_dir, img_out)
    safe = re.sub(r'[/?\\*<>:"|]', "_", title)[:30]
    path = output_dir / f"{safe}.html"
    path.write_text(f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>{title}</title>
<style>body{{max-width:720px;margin:0 auto;padding:20px;font-family:-apple-system,"PingFang SC",sans-serif;line-height:1.8}}
#js_content img{{max-width:100%;height:auto;display:block;margin:16px auto}}</style></head>
<body><h1 contenteditable="true">{title}</h1>
<p class="digest" contenteditable="true">{digest}</p>
<div id="js_content" contenteditable="true">{content_html}</div>
<p style="color:#aaa;font-size:12px;">{nickname}</p></body></html>""", encoding="utf-8")
    return path


def get_access_token(appid: str = "", appsecret: str = "") -> str:
    appid, appsecret = check_api_credentials(appid, appsecret)
    url = (
        "https://api.weixin.qq.com/cgi-bin/token?"
        f"grant_type=client_credential&appid={appid}&secret={appsecret}"
    )
    resp = json.loads(urllib.request.urlopen(url, timeout=15).read())
    if "access_token" not in resp:
        raise_wechat_api_error(resp, "获取 access_token")
    return resp["access_token"]


def upload_cover_image(access_token: str, file_path: str) -> str:
    """上传封面图，返回 thumb_media_id。"""
    path = Path(file_path)
    mime = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    boundary = "----WebKitFormBoundary" + os.urandom(8).hex()
    with open(path, "rb") as f:
        body = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"media\"; "
            f"filename=\"{path.name}\"\r\nContent-Type: {mime}\r\n\r\n".encode()
            + f.read()
            + f"\r\n--{boundary}--\r\n".encode()
        )
    req = urllib.request.Request(
        f"https://api.weixin.qq.com/cgi-bin/material/add_material?access_token={access_token}&type=image",
        data=body, method="POST",
    )
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    resp = json.loads(urllib.request.urlopen(req, timeout=60).read())
    if "media_id" not in resp:
        raise_wechat_api_error(resp, "封面上传")
    return resp["media_id"]


def draft_publish(title: str, content_html: str, cover_path: str = "",
                  cover_url: str = "", source_htmls: list[str] | None = None,
                  author: str = "", digest: str = "",
                  appid: str = "", appsecret: str = "",
                  source_url: str = "", cover_work_dir: Path | None = None) -> str:
    """写入草稿箱，返回 draft media_id。封面必须从当前文章/指定 URL 解析，禁止硬编码。"""
    token = get_access_token(appid, appsecret)
    resolved_cover, _cover_src = resolve_cover(
        html_content=content_html,
        cover_url=cover_url,
        cover_path=cover_path,
        source_htmls=source_htmls,
        work_dir=cover_work_dir,
    )
    thumb = upload_cover_image(token, str(resolved_cover))
    article = {
        "title": title,
        "author": author,
        "digest": digest[:120],
        "content": content_html,
        "thumb_media_id": thumb,
        "need_open_comment": 0,
        "only_fans_can_comment": 0,
    }
    if source_url:
        article["content_source_url"] = source_url
    payload = json.dumps({"articles": [article]}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.weixin.qq.com/cgi-bin/draft/add?access_token={token}",
        data=payload, method="POST",
    )
    req.add_header("Content-Type", "application/json; charset=utf-8")
    resp = json.loads(urllib.request.urlopen(req, timeout=60).read())
    if resp.get("errcode") not in (None, 0) and "media_id" not in resp:
        raise_wechat_api_error(resp, "草稿发布")
    return resp["media_id"]


def compose_hotspot_article(sources: list[dict], title: str, digest: str) -> str:
    """将多来源摘要合成为热点推送 HTML。sources: [{name, title, url, bullets: [str]}]"""
    parts = [
        f'<p style="color:#666;line-height:1.8;border-left:3px solid #4a90d9;'
        f'padding:8px 16px;background:#f9f9f9;">{digest}</p>',
        '<h2 style="font-size:18px;margin:24px 0 12px;">📌 本期看点</h2><ul style="line-height:1.9;">',
    ]
    for s in sources:
        parts.append(f'<li><strong>{s["name"]}</strong>：{s.get("highlight", s.get("title", ""))}</li>')
    parts.append("</ul>")
    for s in sources:
        parts.append(f'<h2 style="font-size:18px;margin:24px 0 12px;">{s.get("heading", s["name"])}</h2>')
        for p in s.get("paragraphs", []):
            parts.append(f'<p style="font-size:15px;line-height:1.8;text-align:justify;">{p}</p>')
        if s.get("url"):
            parts.append(
                f'<p style="font-size:13px;color:#888;">来源：<a href="{s["url"]}">'
                f'{s["name"]}｜{s.get("title", "")}</a></p>'
            )
    parts.append('<hr/><p style="font-size:12px;color:#999;">信息来源见上文链接，仅供行业汇总。</p>')
    return "\n".join(parts)


def run_pipeline(article_url: str, output_dir: Path,
                 title: str = "", digest: str = "",
                 publish_draft: bool = False, author: str = "",
                 appid: str = "", appsecret: str = "",
                 cache_dir: Path | None = None,
                 force_refresh: bool = False) -> dict:
    """完整 pipeline：抓文 → 本地化 → 优化 → 可选草稿发布。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    local_paths = [output_dir / "fetch.json"]
    cached = load_cached_article(article_url, cache_dir=cache_dir, local_paths=local_paths)
    if cached and not force_refresh:
        result = cached
        written = save_article_cache(article_url, result, cache_dir=cache_dir, local_paths=local_paths)
        if written:
            result = {**result, "cache_path": written[0]}
    else:
        cred = check_mp_login()
        ensure_token(cred["ws_url"], cred.get("token", ""))
        result = fetch_article_with_cache(
            cred["ws_url"], article_url,
            cache_dir=cache_dir,
            local_paths=local_paths,
            force_refresh=force_refresh,
        )
        if result.get("error"):
            raise RuntimeError(result["error"])

    final_title = title or result["title"]
    final_digest = digest or result["text"][:120]
    img_dir = output_dir / "images"
    url_map = download_images_hash(result["html"], img_dir)
    local_html = localize_images(result["html"], url_map)
    draft_html = prepare_draft_html(result["html"], final_digest, article_url)
    html_path = make_editable_html(final_title, final_digest, local_html, img_dir, output_dir)

    out = {
        "title": final_title,
        "digest": final_digest,
        "html_path": str(html_path),
        "images": len(url_map),
        "draft_media_id": None,
        "from_cache": result.get("from_cache", False),
        "cache_path": result.get("cache_path", ""),
    }
    if publish_draft:
        check_api_credentials(appid, appsecret)
        cover_dir = output_dir / "_cover"
        out["draft_media_id"] = draft_publish(
            final_title, draft_html,
            source_htmls=[result["html"]],
            author=author,
            digest=final_digest, source_url=article_url,
            appid=appid, appsecret=appsecret,
            cover_work_dir=cover_dir,
        )
    return out


def publish_html_draft(title: str, content_html: str,
                       digest: str = "", author: str = "",
                       appid: str = "", appsecret: str = "",
                       cover_path: str = "", cover_url: str = "",
                       source_htmls: list[str] | None = None,
                       cover_work_dir: Path | None = None) -> str:
    """纯 API 写入草稿箱（不需要 Chrome）。封面自动从 content/source_htmls 解析。"""
    check_api_credentials(appid, appsecret)
    return draft_publish(
        title=title, content_html=content_html,
        cover_path=cover_path, cover_url=cover_url,
        source_htmls=source_htmls, cover_work_dir=cover_work_dir,
        author=author, digest=digest, appid=appid, appsecret=appsecret,
    )


if __name__ == "__main__":
    import sys

    url = sys.argv[1] if len(sys.argv) > 1 else ""
    if not url:
        print("用法: python wechat_auto_workflow.py <文章URL> [--draft] [--refresh]")
        raise SystemExit(1)
    publish = "--draft" in sys.argv
    force_refresh = "--refresh" in sys.argv
    out_dir = Path("/Users/teddy/Documents/GitHub/公众号运营/data/pipeline_output")
    if out_dir.exists() and force_refresh:
        shutil.rmtree(out_dir)
    result = run_pipeline(url, out_dir, publish_draft=publish, force_refresh=force_refresh)
    print(json.dumps(result, ensure_ascii=False, indent=2))
