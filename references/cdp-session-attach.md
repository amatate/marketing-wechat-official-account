# CDP 附着已登录浏览器（Session 复用方案）

> 参考：[知乎专栏](https://zhuanlan.zhihu.com/p/2023365770478920344)及 Playwright `connect_over_cdp` 实践。  
> 与本项目 `wechat.py` 第一期合集流水线对齐（2026-06）。

## 核心原则

| 做法 | 说明 |
|------|------|
| 手动登录一次 | 用户在**调试 Chrome** 扫码登录 mp.weixin.qq.com |
| 脚本只「附着」 | 通过 CDP 读取 token / 发 XHR，**不** `Page.navigate` |
| 专用 Profile | `--user-data-dir=~/.wechat-mp-cdp-profile`，与日常 Chrome 隔离 |
| API 走浏览器 XHR | 微信后台 API 拒绝 httpx/curl 直调（`invalid session`） |
| 正文走新 Tab | 文章 URL 在新 Tab 抓取，不污染后台 Tab |

## 为什么不用默认 Chrome Profile

Chrome 148+ 政策（[官方说明](https://developer.chrome.com/blog/remote-debugging-port)）：

- 对**默认 User Data 目录**开启 remote debugging 会失败或行为异常
- 须指定**独立** `--user-data-dir`
- 日常 Chrome 与调试 Chrome **并行运行**，互不踢 Session

```bash
# ✅ 推荐
./scripts/start_chrome.sh

# 或手动
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/.wechat-mp-cdp-profile" \
  "https://mp.weixin.qq.com"
```

## 流水线（优化后）

```
start_chrome.sh → 用户扫码登录后台（URL 含 token=）
       ↓
python wechat.py fetch   # live_session_from_cdp：实时附着，无需先 login
       ↓
python wechat.py build → preview → publish --confirm
```

`login` 命令仍可用，作用是把当前附着状态写入 `state/session.json`（缓存）；  
**`fetch` 每次会自动重新附着**，不依赖过期 JSON。

## 禁止事项（会导致踢登录）

1. `login` / `fetch` 里对后台 Tab 做 `Page.navigate`（已移除）
2. `killall Chrome` 后指望旧 session.json 仍有效
3. 日常 Chrome 与调试 Chrome 同时登录同一公众号
4. 用 httpx 直调 searchbiz / list_ex（返回 200003）

## 验证 CDP

```bash
curl -s http://127.0.0.1:9222/json/version   # 应返回 Browser 字段
curl -s http://127.0.0.1:9222/json | python3 -c "
import sys,json
for t in json.load(sys.stdin):
    if 'mp.weixin.qq.com' in t.get('url',''):
        print(t['url'][:100])
"
# 已登录时 URL 应含 token=数字
```

## 与 wechat-reader 思路对比

[wechat-reader](https://github.com/xiguawang/wechat-reader) 强调「复用用户已验证的浏览器会话」；  
本项目合集场景在此基础上增加：

- `searchbiz` + `list_ex` 发现他人公众号最新文（须 mp 后台登录）
- 结构化 CLI：`fetch → build → preview → publish`
- 被动附着 + CDP XHR，避免踢登录
