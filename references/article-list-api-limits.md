# 微信公众号文章列表 API 限制（2026-05 实测）

## 核心发现

`action=list` API **只能获取当前登录账号的文章列表**，无法跨账号获取。

```python
# 从「蓝色方块的海滩」账号的 Tab 调用自己的 fakeid → 有数据
fakeid="蓝色方块的海滩的fakeid" → app_msg_sent_cnt=2, app_msg_list=2条 ✅

# 从同一 Tab 调用新智元的 fakeid → app_msg_cnt=0 ❌
fakeid="新智元的fakeid" → app_msg_cnt=0
```

## 根本原因

微信文章列表 API 在后端校验 `fakeid` 与 `wxuin`（从 cookie 中的 uins 字段派生）是否属于同一账号。不同账号的 fakeid 调自己的列表 API 返回空，而非报错。

## 实测结论

| 场景 | 结果 | 说明 |
|------|------|------|
| 登录账号自己的文章列表 | ✅ | action=list 返回实际文章 |
| 跨账号获取别人文章列表 | ❌ | app_msg_cnt=0，无法通过 fakeid 绕过 |
| 从页面导航到列表页后读取 DOM | ❌ | 列表内容由 JS 动态渲染，无静态 HTML |
| 从 Network 监听 XHR 响应 | ⚠️ | 需要手动触发列表加载才能捕获 |
| 用 __biz 参数（从文章 URL 提取） | ❌ | 同样被后端拦截，返回 app_msg_info（非 app_msg_list）|

## 工作流影响

```
正确路径：
  自己账号 list_articles → 获取自己文章列表 ✅
  → fetch_article_text → 抓取单篇文章正文 ✅
  → LLM 改写 → 草稿箱发布 ✅

不可行路径：
  list_articles(fakeid=目标账号) → 企图获取别人文章列表 ❌
```

## 正确的「找目标公众号文章 URL」方法

### 方法 1：Google 搜索（最可靠）
```
site:mp.weixin.qq.com "新智元" "2026"
```
结果直接是文章 URL，可直接用于 `fetch_article_text()`。

### 方法 2：appmsgpublish 完整列表（搜自己账号，含非群发）⚠️ 2026-05-27
```python
list_published_articles(token, count=20, ws_url=ws_url)
# type=101_1，publish_page 内嵌 JSON，含单独发布文章
```
详见 `appmsgpublish-api.md`。

### 方法 3：list_ex query 参数（搜自己账号内群发文章）
type=9 支持 `query=` 参数搜索标题/摘要关键词：

```python
list_articles(token, cookie, fakeid, query="教皇", ws_url=ws_url)
# 在新智元账号下搜索 → cnt=7, got=5 ✅
```

### ~~方法 3：搜狗微信~~（Agent 禁止）
2026-05 实测不稳定；且 skill 规定无后台登录时**不得**改用搜狗，应指引用户登录 mp.weixin.qq.com。

### 方法 5：目标公众号官网/社交媒体（人类备选，Agent 禁止自动）
从官网、微博等获取链接，非 Agent 默认路径。

### 方法 6：直接让用户粘贴文章 URL
用户从微信客户端分享文章链接 → `fetch_article_text` 抓正文（仍需 CDP）。

## 正确的 Pipeline 架构（Agent）

```
check_mp_login() → searchbiz + list_ex → 得到 article URL
       ↓
fetch_article_text(ws_url, article_url) ← CDP 抓任意公众号文章 ✅
       ↓
download_images + generate_editable_html
       ↓
LLM 摘要/改写
       ↓
draft_publish (自己账号) ✅
```

**关键（已更新 2026-06）**：Agent 自动化时文章 URL **必须**经方法 A（CDP 登录后台）；无登录则停止并指引用户，**禁止**外部工具兜底。