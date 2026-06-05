# Chrome Remote Debugging Port + 微信公众号 API 获取

> 2026-05-26 实测。自动化微信公众号数据采集的最可行路径。

## 核心发现

微信文章页的 verify.js 是「从外部 URL 点击进入」触发的中间验证页，但用 `window.location.replace()` 导航时可以绕过它（不产生历史记录，verify.js 无法区分是内部导航还是外部直接访问）。Page.loadEventFired 后等 5 秒，`js_content` 元素正常渲染，直接读 DOM 即可获取文章正文 HTML。

## 为什么这是目前最优解

微信公众平台（mp.weixin.qq.com）的 API 需要登录态 cookie + token，这些参数只能从已登录的浏览器会话中提取。纯 HTTP 无法绕过微信的登录验证（所有直接请求返回 ret=-2 空壳）。Chrome Remote Debugging Port 方案：

- ✅ 不需要 cua-driver / computer_use 工具
- ✅ 不需要安装 Puppeteer / Playwright / Selenium
- ✅ 不需要 pychrome 等第三方库（只需 stdlib + websocket-client）
- ✅ 一次性手动操作，之后全自动化
- ✅ cookie/token 有效期足够长（数小时）

## 完整流程

### Step 1 — 启动带调试端口的 Chrome（一次性手动）

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port=9222 \
  --user-data-dir=/tmp/chrome-debug
```

这会启动一个**独立 Chrome 实例**，不影响正常浏览会话。

### Step 2 — 验证 CDP 端点可用

```bash
curl -s http://localhost:9222/json/version
```

成功返回 JSON（含 `webSocketDebuggerUrl`）即表示正常。

### Step 3 — 手动扫码登录

在打开的 Chrome 窗口访问 https://mp.weixin.qq.com，用公众号管理员微信扫码登录。

### Step 4 — 自动化提取 cookie / token（仅需 websocket-client）

关键发现：必须使用 **tab 级别**的 `webSocketDebuggerUrl`（不是 browser 级别 WS URL）。

```python
import json, urllib.request, websocket

# 1. 通过 CDP HTTP 获取 tab 列表
tabs = json.loads(urllib.request.urlopen("http://localhost:9222/json").read())

# 2. 找到 mp.weixin.qq.com 的 tab
target = next(
    (t for t in tabs if "mp.weixin.qq.com" in t.get("url", "")),
    tabs[0]
)

# 3. 连接 tab 级别的 WS（不是 browser 级别）
ws = websocket.create_connection(target["webSocketDebuggerUrl"], suppress_origin=True)

def send(cmd, params=None):
    result = [None]
    def recv():
        try:
            while True:
                msg = ws.recv()
                evt = json.loads(msg)
                if isinstance(evt, dict) and evt.get("id") == 1:
                    result[0] = evt
                    return
        except Exception:
            pass
    import threading
    t = threading.Thread(target=recv, daemon=True)
    t.start()
    ws.send(json.dumps({"id": 1, "method": cmd, "params": params or {}}))
    t.join(timeout=10)
    return result[0]

def get(expr):
    r = send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
    return r.get("result", {}).get("result", {}).get("value", "")

send("Page.enable")
send("Runtime.enable")

# 4. 提取 token（从 URL 参数）
token = get("new URLSearchParams(location.search).get('token')")
# 5. 提取完整 cookie（包含 httpOnly）
send("Network.enable")
r = send("Network.getCookies", {"urls": ["https://mp.weixin.qq.com"]})
cookies = r.get("result", {}).get("cookies", [])
full_cookie = "; ".join(f"{c['name']}={c['value']}" for c in cookies)

ws.close()
# → full_cookie 包含所有 cookie，包括 httpOnly 的 data_ticket 等
```

### Step 5 — 调用文章列表 API

**关键**：微信 API 的 session 校验非常严格，直接 curl 带完整 cookie 仍然返回 `invalid session`。必须通过**浏览器 JS 上下文的 XMLHttpRequest** 调用 API，才能通过 session 验证。

```python
import urllib.request, json

# 必须通过浏览器 XHR 调用（不能直接 curl）
# 用上面步骤得到的 tab WS_URL，执行以下 JS：

xhr_js = f"""
(function(){{
    var x=new XMLHttpRequest();
    x.open('GET','https://mp.weixin.qq.com/cgi-bin/appmsg?action=list_ex&begin=0&count=15&fakeid={fakeid}&type=9&token={token}&lang=zh_CN&f=json&ajax=1',false);
    x.send(null);
    return x.responseText;
}})()
"""
# 通过 CDP Runtime.evaluate 执行上述 JS，返回 JSON

# 搜索公众号同理
search_xhr_js = f"""
(function(){{
    var x=new XMLHttpRequest();
    x.open('GET','https://mp.weixin.qq.com/cgi-bin/searchbiz?action=search_biz&lang=zh_CN&session_token={token}&query={urllib.parse.quote('新智元')}&token={token}&f=json&ajax=1',false);
    x.send(null);
    return x.responseText;
}})()
"""
```

### Step 6 — 获取文章正文（核心突破）

**问题**：直接请求 `mp.weixin.qq.com/s?...` 触发 `wappoc_appmsgcaptcha` 验证码页，`js_content` 不渲染。

**解决方案**：用 `window.location.replace()` 触发 verify.js 但不产生历史记录，5 秒后 `js_content` 正常渲染。

```python
import json, websocket, time

def wait_load(ws, timeout=20):
    start = time.time()
    while time.time() - start < timeout:
        ws.settimeout(2.0)
        try:
            msg = ws.recv()
            evt = json.loads(msg)
            if evt.get("method") == "Page.loadEventFired":
                return True
        except Exception:
            pass
    return False

def fetch_article_text(ws_url: str, article_url: str) -> dict:
    """通过 CDP + window.location.replace 获取文章正文"""
    ws = websocket.create_connection(ws_url, suppress_origin=True)
    send(ws, "Page.enable")
    send(ws, "Runtime.enable")

    # 先导航到 mp.weixin.qq.com 建立正确 context
    send(ws, "Page.navigate", {"url": "https://mp.weixin.qq.com/"})
    wait_load(ws)
    time.sleep(3)

    # window.location.replace 绕过 verify.js 中间页
    send(ws, "Runtime.evaluate",
         {"expression": f"window.location.replace('{article_url}')"})
    wait_load(ws)
    time.sleep(5)  # 等 JS 渲染完成

    # 提取 js_content HTML
    r = send(ws, "Runtime.evaluate", {
        "expression": "(function(){"
        "var e=document.getElementById('js_content');"
        "if(!e) return JSON.stringify({error:'NOT_FOUND'});"
        "var t=document.querySelector('h1,rich_media_title')||document.title;"
        "return JSON.stringify({html:e.innerHTML,title:t.innerText||t.textContent||document.title});"
        "})()",
        "returnByValue": True
    })
    ws.close()

    from bs4 import BeautifulSoup
    data = json.loads(r["result"]["result"]["value"])
    text = BeautifulSoup(data["html"], "html.parser").get_text(separator="\n", strip=True)
    return {"html": data["html"], "text": text, "title": data["title"]}
```

完整脚本位置：`scripts/wechat_auto_workflow.py`

## 安装依赖

```bash
pip install websocket-client beautifulsoup4 markdownify
# 其他依赖（通常已有）: requests
```

## 关键陷阱（实测教训）

1. **必须用 tab 级别 WS URL**：browser 级别的 WS（`/devtools/browser/xxx`）执行 JS 返回空 cookie；必须用 tab 的 `webSocketDebuggerUrl`（`/devtools/page/xxx`）。
2. **必须用 Network.getCookies 获取完整 cookie**：普通 `document.cookie` 不包含 httpOnly 的 cookie（如 `data_ticket`、`rand_info`），微信 API 会返回 `invalid session` 或 `not supported`。
3. **必须通过浏览器 XHR 调用 API**：直接 curl 带完整 cookie 仍然返回 `invalid session`，微信 session 校验只认浏览器内发起的请求。
4. **导航后需要等待**：Page.navigate 后 JS 执行是异步的，需要等待 3-5 秒再提取数据。
5. **token 有效期**：微信 token 通常 2 小时过期，过期后 API 返回 `invalid session`。用 `searchbiz` 做探针检测有效期。
6. **`window.location.replace()` 绕过 verify.js**：直接 `window.location.href` 或 `Page.navigate` 会触发 verify.js 中间页（poc_token 出现在 URL 中），`window.location.replace()` 不产生历史记录，可以绕过。
7. **等 5 秒再读 DOM**：Page.loadEventFired 后 verify.js 仍在异步执行，需要等 5 秒才能读到渲染后的 `js_content`。

## 长期有效方案

- Fiddler 导出法（参考 `references/wechat-article-url-acquisition.md` 方法B）导出的请求参数有效期更长（数周），但需要 Windows + Fiddler。
- 认证服务号可用官方 freepublish API 实现全自动发布；个人订阅号只能推草稿箱后手动发布（2025年7月起个人账号 freepublish 已回收）。

## CDP 方案适合场景

- 临时/手动触发的工作流
- 开发调试阶段
- 一次性批量导出
- 不方便用 Windows 的 macOS/Linux 环境
