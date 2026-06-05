# CDP XHR 注入模式：绕过微信反爬的核心机制

## 为什么 CDP 注入能绕过微信反爬

微信的后端 API 不是检测「浏览器指纹」，而是验证请求来源（wxuin、data_ticket 等 cookie，以及 referer）。

通过 CDP 在浏览器 JS 上下文中执行 XHR 请求：
- 天然携带正确的登录 cookie（已认证的浏览器 session）
- referer 为 `mp.weixin.qq.com`（站内请求）
- 没有跨域 CORS 问题（XMLHttpRequest 同域请求）

## CDP XHR 封装（最小可用版本）

```python
import json, websocket, threading, time

_CDP_TID = [1]
def cdp_send(ws, method, params=None):
    """发送 CDP 命令，同步等待响应（非阻塞）"""
    result = []
    def recv_loop():
        while True:
            try:
                m = ws.recv()
                d = json.loads(m)
                if d.get("id") == _CDP_TID[0]:
                    result.append(d)
                    break
            except:
                break
    _CDP_TID[0] += 1
    msg_id = _CDP_TID[0]
    ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
    t = threading.Thread(target=recv_loop, daemon=True)
    t.start()
    t.join(timeout=15)
    return result[0] if result else {}

def cdp_xhr(ws_url: str, xhr_js: str, token: str) -> str:
    """
    在浏览器 JS 上下文中执行 XHR，返回 responseText。
    xhr_js: 形如 "(function(){var x=new XMLHttpRequest();...})()"
    """
    ws = websocket.create_connection(ws_url, suppress_origin=True)
    ws.send(json.dumps({"id": 1, "method": "Runtime.enable"}))
    ws.recv()  # drain enable 响应

    expr = f"(function(){{var _token='{token}'; return {xhr_js}; }})()"
    r = cdp_send(ws, "Runtime.evaluate", {
        "expression": xhr_js,
        "returnByValue": True
    })
    ws.close()
    return r.get("result", {}).get("result", {}).get("value", "")
```

## wait_load 陷阱与正确用法

**错误**：在 `Page.enable` 后直接调用 `_wait_load`，可能匹配到「tab 初始化时的旧 load event」导致立即返回：

```python
# ❌ 错误：旧的 load event 在队列里，wait_load 立即返回
ws.send(json.dumps({"method": "Page.enable"}))
_wait_load(ws)  # 旧 event 可能早就被消费了，这里匹配不到
```

**正确**：在 `Page.enable` 和 `Runtime.enable` 之后 drain 所有积压消息：

```python
# ✅ 正确：drain → navigate → wait
ws.send(json.dumps({"id": 1, "method": "Page.enable"}))
ws.send(json.dumps({"id": 2, "method": "Runtime.enable"}))
ws.recv(); ws.recv()  # drain enable ACK

def _drain_messages(ws):
    def rl():
        while True:
            try: ws.recv()
            except: break
    t = threading.Thread(target=rl, daemon=True)
    t.start()
    t.join(timeout=3)

_drain_messages(ws)
time.sleep(0.5)

# 现在只接收本次 navigate 之后的 load event
ws.send(json.dumps({"method": "Page.navigate", "params": {"url": article_url}}))
_wait_load(ws)
time.sleep(8)  # 微信 JS 渲染需等待
```

## 常用 API 调用示例

```python
# 搜索公众号
xhr = (
    f"(function(){{"
    f"var x=new XMLHttpRequest();"
    f"x.open('GET','https://mp.weixin.qq.com/cgi-bin/searchbiz?"
    f"action=search_biz&lang=zh_CN&session_token={token}"
    f"&query={urllib.parse.quote(query)}&token={token}&f=json&ajax=1',false);"
    f"x.send(null);return x.responseText;"
    f"}})()"
)
raw = cdp_xhr(ws_url, xhr, token)

# 获取文章列表
xhr = (
    f"(function(){{"
    f"var x=new XMLHttpRequest();"
    f"x.open('GET','https://mp.weixin.qq.com/cgi-bin/appmsg?"
    f"action=list&fakeid={fakeid}&lang=zh_CN&session_token={token}"
    f"&token={token}&f=json&ajax=1&count=15',false);"
    f"x.send(null);return x.responseText;"
    f"}})()"
)

# 提取文章正文
xhr = (
    "(function(){"
    "var e=document.getElementById('js_content');"
    "return e ? e.innerHTML : '';"
    "})()"
)
r = cdp_send(ws, "Runtime.evaluate", {
    "expression": xhr,
    "returnByValue": True
})
html = r.get("result", {}).get("result", {}).get("value", "")
```

## 调试技巧

```python
# 1. 列出所有 Chrome tabs（确认 ws_url 正确）
import urllib.request, json
tabs = json.loads(urllib.request.urlopen("http://localhost:9222/json", timeout=5).read())
for i, t in enumerate(tabs):
    print(f"Tab {i}: {t['url'][:80]} → {t['webSocketDebuggerUrl'][:40]}...")

# 2. 检查当前页面的 JS 变量（快速诊断）
r = cdp_send(ws, "Runtime.evaluate", {
    "expression": "JSON.stringify({wxtoken: window.wxtoken, sessionid: window.sessionid, title: document.title})",
    "returnByValue": True
})

# 3. 检查 js_content 是否存在（文章抓取前必做）
r = cdp_send(ws, "Runtime.evaluate", {
    "expression": "String(!!document.getElementById('js_content'))",
    "returnByValue": True
})
```