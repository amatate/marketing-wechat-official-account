# 微信文章正文抓取：Chrome CDP 方案（2026-05-26 实测）

## 核心发现

`mp.weixin.qq.com/s?...` 直接 HTTP 请求，无论带什么 UA、cookie、TLS 指纹，全部返回 verify.js 验证码页面（ret=-2）。

**关键**：不是「浏览器检测」，而是「导航来源检测」。

微信 verify.js 检测 HTTP 请求的 referer 和导航方式：
- 直接 URL 输入 或 curl → 触发验证码
- 站内链接点击（如从公众号列表页点击） → 不触发
- `window.location.replace()` 从另一个 mp.weixin 页面内部导航 → 不触发

## 技术方案：CDP + window.location.replace()

通过 Chrome Remote Debugging Port 在已登录的浏览器中执行 JS，绕过验证码：

```python
import json, subprocess, websocket

# 1. 获取 CDP WebSocket URL
tabs = json.loads(subprocess.run(
    ["curl", "-s", "http://localhost:9222/json"], capture_output=True
).stdout)
wechat_tab = next(t for t in tabs if "mp.weixin.qq.com" in t.get("url",""))
ws_url = wechat_tab["webSocketDebuggerUrl"]

# 2. 连接 CDP
ws = websocket.create_connection(ws_url, suppress_origin=True)
send_json(ws, "Page.enable")
send_json(ws, "Runtime.enable")

# 3. 先导航到 mp.weixin.qq.com（建立干净的 token context）
send_json(ws, "Page.navigate", {"url": "https://mp.weixin.qq.com/"})
wait_load(ws)
sleep(2)

# 4. 获取 token
r = send_json(ws, "Runtime.evaluate", {
    "expression": "new URLSearchParams(location.search).get('token')",
    "returnByValue": True
})
token = r["result"]["result"]["value"]  # 9位数字

# 5. window.location.replace 导航到文章（绕过 verify.js）
send_json(ws, "Runtime.evaluate", {
    "expression": f"window.location.replace('{article_url}')"
})
wait_load(ws)
sleep(5)  # 等 JS 渲染完成

# 6. 读取 js_content DOM
r = send_json(ws, "Runtime.evaluate", {
    "expression": """
    (function(){
        var e = document.getElementById('js_content');
        if (!e) return JSON.stringify({error: 'NOT_FOUND'});
        var t = document.querySelector('h1,.rich_media_title') || document.title;
        return JSON.stringify({
            html: e.innerHTML,
            title: t.innerText || t.textContent || document.title
        });
    })()
    """,
    "returnByValue": True
})
data = json.loads(r["result"]["result"]["value"])
```

## 失败模式分析

| 方法 | 结果 | 原因 |
|------|------|------|
| curl + full cookie | ret=200003 invalid session | session 校验 |
| curl_cffi + impersonate | ret=-2 verify.js | 触发人机验证 |
| Page.navigate + CDP | 触发 verify.js captcha frame | Page.navigate 触发检测 |
| 搜狗 follow | anti-spider 拦截 | Sogou anti-spider |
| BAAI 智源 | 成功获取部分文章全文 | 第三方平台绕过 |
| `window.location.replace()` | ✅ 成功 | 站内导航不触发验证 |

## wait_load 实现

```python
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
```

## 关键参数

- `article_url`：完整文章 URL，包含 `__biz`、`mid`、`idx`、`sn` 参数
- `token`：9位数字，从 mp.weixin.qq.com URL 参数获取
- 注意：不能用 poc_token（40+ 位），要用 URL 中的 token 参数