# Chrome CDP 启动方式（2026-06 更新）

> **推荐**：直接用 `./scripts/start_chrome.sh`（`~/.wechat-mp-cdp-profile`）。  
> Chrome 148+ 禁止对默认 User Data 开 remote debugging。

# 历史说明：已登录 Profile vs 临时 Profile（2026-05-27）

## 坑：临时 Profile 导致所有 API 返回空

```bash
# ❌ 错误：用 /tmp/chrome-debug（临时空 profile，所有账号未登录）
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port=9222 \
  --user-data-dir=/tmp/chrome-debug 2>/dev/null &

# 结果：
#   - searchbiz → biz_list=[]（账号未登录，无法调用后台 API）
#   - list_ex → app_msg_cnt=0（连自己的文章都没有）
#   - fetch_article_text → 正常（文章页无需登录），但无法调用列表 API
```

## 正确：使用已登录的真实 Chrome Profile

```bash
# ✅ 正确：用 "$HOME/Library/Application Support/Google/Chrome" + Default profile
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/Library/Application Support/Google/Chrome" \
  --profile-directory="Default"

# 如果用户有命名 profile（如 "Profile 1"）：
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/Library/Application Support/Google/Chrome" \
  --profile-directory="Profile 1"
```

**验证**：
```python
tabs = json.loads(urllib.request.urlopen("http://localhost:9222/json", timeout=5).read())
for t in tabs:
    if "mp.weixin.qq.com" in t.get("url", ""):
        print("已登录公众号后台")  # ✅
```

## 多 Tab 时 CDP 502 Bad Gateway

当 `--user-data-dir` 指向已有多实例的目录时，端口 9222 可能出现 502。等 2-3 秒重试通常有效。

```python
for i in range(10):
    try:
        tabs = json.loads(urllib.request.urlopen("http://localhost:9222/json", timeout=5).read())
        break
    except HTTPError:
        time.sleep(2)
```

## 区分：哪些功能需要已登录 Profile

| 功能 | 需要已登录 Profile |
|------|-------------------|
| fetch_article_text（抓正文）| ❌ 文章 URL 公开可直接抓 |
| list_articles（文章列表）| ✅ 需要登录态 |
| search_account（搜索公众号）| ✅ 需要登录态 |
| draft_publish（草稿箱发布）| ✅ API 独立校验（IP 白名单） |

## 建议的工作流

1. **确认 Chrome 已登录**：打开 `https://mp.weixin.qq.com`，检查右上角是否显示账号
2. **复用已有 Chrome 实例**：不要 kill 已打开的 Chrome，直接加 `--remote-debugging-port=9222` 参数
3. **如果必须重启**：用 `--profile-directory="Default"` 指向真实 profile 目录

## 错误排查清单

```bash
# 1. 检查 Chrome 是否以 remote-debugging 模式运行
lsof -i :9222

# 2. 检查当前打开的 Tab
curl -s http://localhost:9222/json | python3 -c "import sys,json; [print(t['url'][:80]) for t in json.load(sys.stdin)]"

# 3. 检查是哪个 Chrome 进程在监听 9222
ps aux | grep "remote-debugging" | grep -v grep

# 4. 验证已登录（公众号后台 Tab URL 含 token）
# 已有 Tab 没有 token 参数 → 用 Runtime.evaluate 从 JS 获取
```