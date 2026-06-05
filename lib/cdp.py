"""Chrome DevTools Protocol 底层封装。"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request

import websocket

from lib.guides import CDP_START_CMD, LOGIN_GUIDE

CDP_HOST = "localhost"
CDP_PORT = 9222


def _cdp_tabs() -> list:
    last_err: Exception | None = None
    for attempt in range(8):
        try:
            with urllib.request.urlopen(f"http://{CDP_HOST}:{CDP_PORT}/json", timeout=5) as r:
                return json.loads(r.read())
        except Exception as e:
            last_err = e
            # Chrome 刚启动或多 Tab 时 /json 可能短暂 502
            time.sleep(1.5 if attempt < 3 else 2)
    raise last_err  # type: ignore[misc]


def check_cdp_available() -> None:
    try:
        tabs = _cdp_tabs()
    except Exception as e:
        raise RuntimeError(
            f"Chrome CDP 不可用（{CDP_HOST}:{CDP_PORT}）。\n\n"
            f"请启动 Chrome：\n{CDP_START_CMD}\n\n原始错误: {e}"
        ) from e
    if not tabs:
        raise RuntimeError(f"Chrome CDP 无 Tab。\n{CDP_START_CMD}")


def get_mp_tab(*, require_mp: bool = False) -> dict:
    check_cdp_available()
    tabs = _cdp_tabs()
    mp_tabs = [t for t in tabs if "mp.weixin.qq.com" in t.get("url", "")]
    if not mp_tabs:
        if require_mp:
            raise RuntimeError(
                "未找到 mp.weixin.qq.com Tab。\n"
                "请先在调试 Chrome 中打开并登录公众号后台，保持该 Tab 不关，再运行 login。"
            )
        return tabs[0]
    # 优先选 URL 已带 token 的后台 Tab，避免误操作其他 Tab
    for tab in mp_tabs:
        if re.search(r"token=\d+", tab.get("url", "")):
            return tab
    return mp_tabs[0]


def get_mp_tab_ws() -> str:
    return get_mp_tab()["webSocketDebuggerUrl"]


def navigate_mp_home(ws_url: str) -> None:
    ws = websocket.create_connection(ws_url, suppress_origin=True, timeout=30)
    ws.send(json.dumps({
        "id": 1,
        "method": "Page.navigate",
        "params": {"url": "https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN"},
    }))
    time.sleep(3)
    ws.close()


def _cdp_open_tab(url: str) -> tuple[str, str]:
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


def _cdp_eval(ws_url: str, expression: str, await_promise: bool = False) -> str:
    ws = websocket.create_connection(ws_url, suppress_origin=True, timeout=15)
    ws.settimeout(15)
    params: dict = {"expression": expression, "returnByValue": True}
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
    expr = js.strip()
    wrapped = (
        f"(function(){{ try {{ var __r={expr}; return __r; }}"
        f" catch(e) {{ return JSON.stringify({{error:String(e)}}); }} }})()"
    )
    return _cdp_eval(ws_url, wrapped)


def ensure_token(ws_url: str, token: str = "") -> str:
    if token and token not in ("777", "EMPTY"):
        return token
    ws = websocket.create_connection(ws_url, suppress_origin=True, timeout=30)
    ws.send(json.dumps({
        "id": 1,
        "method": "Page.navigate",
        "params": {"url": "https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN"},
    }))
    time.sleep(5)
    ws.send(json.dumps({
        "id": 2,
        "method": "Runtime.evaluate",
        "params": {"expression": "location.href", "returnByValue": True},
    }))
    href = ""
    for _ in range(30):
        r = json.loads(ws.recv())
        if r.get("id") == 2:
            href = r.get("result", {}).get("result", {}).get("value", "")
            break
    ws.close()
    m = re.search(r"token=(\d+)", href or "")
    return m.group(1) if m else token or "777"


def read_token_from_tab(ws_url: str, *, navigate: bool = True) -> str:
    """读取 token。login 场景须 navigate=False，避免 Page.navigate 踢出登录态。"""
    token = _cdp_eval(ws_url, """
(function(){
  var p=new URLSearchParams(location.search);
  return String(p.get('token')||window.wxtoken||'');
})()
""") or ""
    if token and token not in ("777", "EMPTY"):
        return token
    if navigate:
        return ensure_token(ws_url, token)
    return token or ""


def is_logged_in_body(ws_url: str) -> bool:
    body = _cdp_eval(ws_url, 'String(document.body&&document.body.innerText||"").slice(0,120)')
    text = body or ""
    logout_markers = (
        "Please Log in again",
        "登录超时",
        "请重新登录",
        "扫码登录",
    )
    return not any(m in text for m in logout_markers)


def export_cookies(ws_url: str) -> list[dict]:
    ws = websocket.create_connection(ws_url, suppress_origin=True, timeout=10)
    ws.settimeout(8)
    for cmd_id, method in ((1, "Page.enable"), (2, "Runtime.enable"), (3, "Network.enable")):
        ws.send(json.dumps({"id": cmd_id, "method": method, "params": {}}))
    for _ in range(15):
        try:
            json.loads(ws.recv())
        except Exception:
            break
    ws.send(json.dumps({
        "id": 4,
        "method": "Network.getCookies",
        "params": {"urls": ["https://mp.weixin.qq.com"]},
    }))
    cookies: list[dict] = []
    for _ in range(30):
        try:
            r = json.loads(ws.recv())
        except Exception:
            break
        if r.get("id") == 4:
            cookies = r.get("result", {}).get("cookies", [])
            break
    ws.close()
    return [
        {
            "name": c.get("name", ""),
            "value": c.get("value", ""),
            "domain": c.get("domain", ""),
            "path": c.get("path", "/"),
        }
        for c in cookies
        if c.get("name")
    ]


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
    """在新 Tab 抓取文章正文。"""
    art_ws, tab_id = _cdp_open_tab(article_url)
    try:
        ws = websocket.create_connection(art_ws, suppress_origin=True, timeout=60)
        time.sleep(wait_sec)
        ws.send(json.dumps({
            "id": 2,
            "method": "Runtime.evaluate",
            "params": {"expression": _ARTICLE_EVAL_JS, "returnByValue": True},
        }))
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


def cdp_get_json(ws_url: str, path: str, params: dict) -> tuple[str, dict | None]:
    """在浏览器上下文同步 GET，返回 (raw, parsed)。"""
    qs = urllib.parse.urlencode(params)
    url = f"https://mp.weixin.qq.com{path}?{qs}"
    js = f"""
(function(){{
  var x=new XMLHttpRequest();
  x.open('GET','{url}',false);
  x.withCredentials=true;
  x.send(null);
  return x.responseText;
}})()
"""
    raw = cdp_xhr(ws_url, js)
    if not raw:
        return raw, None
    try:
        return raw, json.loads(raw)
    except json.JSONDecodeError:
        return raw, None
