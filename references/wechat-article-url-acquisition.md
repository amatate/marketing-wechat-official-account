# 公众号文章链接获取：5条路实测对比

> 2026-05-26 实测结论。来源：天立与 HermesAgent 联合测试。

> **Agent 规则（2026-06）**：执行本 skill 的自动化任务时**只允许方法 A**（CDP + mp.weixin.qq.com 已登录）。方法 B–E 仅供人类运维参考，**禁止**在无后台登录时作为搜狗/Google/RSS 等兜底。见 `SKILL.md` §6.5.1。

---

## 快速决策树

### Agent 自动采集（唯一路径）

```
需要文章链接列表？
└─ 必须先有 mp.weixin.qq.com 后台登录态（Chrome CDP + 已登录 Profile）
       → 方法A：searchbiz + list_ex + fetch_article_text
       → 无登录：停止并指引用户扫码登录（输出 LOGIN_GUIDE）
       → 列表为空：停止并输出 ARTICLE_LIST_EMPTY_GUIDE（禁止改用搜狗等）
```

### 人类手动备选（Agent 不得自动使用）

```
├─ 有 Windows + 微信客户端 → 方法B（Fiddler Hook）
├─ 接受付费方案 → 方法C（次幂/新榜）
├─ 方法D（搜狗搜索）→ ❌ Agent 禁止
└─ 方法E（BAAI智源）→ ❌ Agent 禁止
```

---

## 方法A：微信公众平台 API（需临时 cookie）

**原理**：在 mp.weixin.qq.com 页面搜索公众号名时，浏览器会调用 `searchbiz` 和 `appmsg` 接口。F12 抓包拿到 `cookie` + `token` + `fakeid`，之后可直接用 API 调用文章列表。

**步骤**：
1. 浏览器打开 https://mp.weixin.qq.com 并扫码登录
2. F12 → Network → 搜索框搜索"新智元"
3. 找到 `searchbiz` 请求，记录 `cookie`、`token`
4. 找到返回结果中的 `fakeid`
5. 调用 `appmsg` API 拉取文章列表

**API 示例**：
```
# 搜索公众号
GET https://mp.weixin.qq.com/cgi-bin/searchbiz?
  action=search_biz&token={TOKEN}&lang=zh_CN&f=json&ajax=1
  &query=新智元&begin=0&count=5

# 获取文章列表
GET https://mp.weixin.qq.com/cgi-bin/appmsg?
  action=list_ex&token={TOKEN}&fakeid={FAKEID}&lang=zh_CN
  &f=json&ajax=1&count=5&type=9
```

**返回**：`app_msg_list[].link` 就是真实的 `mp.weixin.qq.com/s/xxx` URL。

**致命问题**：`cookie` + `token` 有效期只有几小时（通常 2-4 小时），过期后 API 返回 `invalid session`，需要重新扫码。**不适合无人值守的自动化流水线**。

---

## 方法B：Fiddler 导出法（一次性操作，长期可用）

**原理**：Fiddler 抓包导出的请求中包含微信用于签名的长参数串（`pass_token` / `cookie` 等），这些参数的有效期比浏览器 cookie 长得多，可以持续使用数周甚至数月。

**步骤**：
1. 安装 Fiddler Classic，打开监听
2. Filter 设置：`mp.weixin.qq.com` + URL 包含 `/mp/profile_ext?action=getmsg`
3. 打开目标公众号的历史文章列表页 `https://mp.weixin.qq.com/mp/profile_ext?action=getmsg&fakeid=...`
4. 不断向下滚动加载，Fiddler 捕获所有请求
5. **File → Export Sessions → Selected Sessions** → 保存为 `.saz` Raw File
6. 选中最后一个请求 → **File → Save → Request → Entire Request** → 保存为 `request.txt`
7. 爬虫脚本用 `request.txt` 里的完整请求头和参数调用 API

**优点**：一次导出可以持续抓取很久，是目前最接近"免登录但长期可用"的方案。**推荐个人运营者使用此方法**。

**项目**：`hzhu212/wechat-mp-crawler`（GitHub）专门处理这种导出格式。

---

## 方法C：第三方数据平台（付费，最稳）

| 平台 | 价格 | 接口稳定性 | 数据完整性 |
|------|------|-----------|-----------|
| 次幂数据 | ¥500-2000/月 | 高 | 文章列表+阅读+点赞+评论 |
| 极致了数据 | ¥500-1500/月 | 高 | 文章列表+基础数据 |
| 新榜 | ¥2000-5000/月 | 高 | 全网监控+完整统计 |

接入方式：注册后获取 API Key，调用 `/account/articles` 接口返回文章列表（包含真实 mp.weixin URL）。

**适合**：有预算的生产环境自动化流水线。

---

## 方法D：搜狗微信搜索（免费，只能获取标题）

**结论**：可获取标题 + 账号名 + 发布时间，**无法获取真实的 `mp.weixin.qq.com/s/xxx` 链接**。

**原因**：搜狗返回的 `/link?url=dn9a...` 格式是 Sogou 自定义加密，follow 重定向 100% 被 antispider 拦截。

**代码（实测可用）**：
```python
from curl_cffi import requests as curl_requests
from bs4 import BeautifulSoup

def sogou_search_articles(keyword: str, max_pages: int = 2) -> list:
    """搜狗微信搜索标题列表（2026-05-26 实测可用）"""
    articles = []
    for page in range(1, max_pages + 1):
        url = f"https://weixin.sogou.com/weixin?type=2&query={keyword}&ie=gbk&page={page}"
        r = curl_requests.get(url, impersonate="chrome", timeout=15)
        soup = BeautifulSoup(r.text, 'html.parser')
        for li in soup.select('li'):
            h3 = li.select_one('h3')
            if not h3 or not h3.find('a'):
                continue
            a = h3.find('a')
            title = h3.get_text(strip=True)
            link = a.get('href', '')
            account = li.select_one('.s-p').get_text(strip=True) if li.select_one('.s-p') else ''
            if link and title:
                articles.append({
                    'title': title,
                    'sogou_url': link,
                    'account': account,
                })
    return articles
```

**HTML 结构注意**：选择器用 `li → h3 → a`，不要用 `li[d]`（属性不稳定）。

---

## 方法E：BAAI 智源社区（免费，部分全文）

`hub.baai.ac.cn` 收录了大量科技类公众号（新智元、机器之心等）文章的镜像。

**优点**：无需登录，可直接获取完整正文。  
**缺点**：覆盖有限，非所有公众号都有镜像，且收录有延迟。

```python
def extract_baai_article(url: str) -> dict:
    """从 BAAI 提取文章全文（2026-05-26 实测成功）"""
    from curl_cffi import requests as curl_requests
    from bs4 import BeautifulSoup
    from html import unescape

    r = curl_requests.get(url, impersonate="chrome", timeout=15)
    soup = BeautifulSoup(r.text, 'html.parser')
    title = (soup.select_one('h1') or soup.select_one('h2') or
             soup.select_one('[class*="title"]'))
    title_text = title.get_text(strip=True) if title else ''
    paragraphs = [p.get_text(strip=True) for p in soup.select('p, section')
                 if len(p.get_text(strip=True)) > 30]
    content = '\n\n'.join([unescape(t) for t in paragraphs])
    return {'title': title_text, 'content': content, 'url': url}
```

---

## 结论汇总

| 方法 | 文章链接 | 全文内容 | 自动化可行 | 成本 |
|------|---------|---------|-----------|------|
| A：微信API（cookie） | ✅ | ✅ | ⚠️ 需定期刷新cookie | 免费 |
| B：Fiddler导出 | ✅ | ✅ | ✅ 有效期长 | 免费 |
| C：第三方平台 | ✅ | ✅ | ✅ | ¥500+/月 |
| D：搜狗搜索 | ❌ | ❌ | ⚠️ 仅标题 | 免费 |
| E：BAAI智源 | ❌ | ✅ | ✅ | 免费 |

**实用建议（人类）**：
- Agent 自动化 → **仅方法 A**，见 `scripts/wechat_auto_workflow.py` 中 `fetch_latest_article_via_mp`
- 一次性需求 → 方法B（Fiddler导出一次，长期可用）
- 完整内容采集 → 方法C（次幂数据，有免费额度）
- 方法D/E → 不得作为 Agent 无登录时的兜底