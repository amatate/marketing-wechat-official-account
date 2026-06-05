# 微信公众号自动化：技术方案参考手册

> 本文档基于实测数据，涵盖公众号数据采集（爬虫）与自动发布（API）两部分的技术可行性分析。

---

## 一、数据采集：公众号文章爬取

### 1.1 为什么 mp.weixin.qq.com 直接请求失败

**ret=-2 空壳现象**：curl_cffi 直接请求任意 `mp.weixin.qq.com/s/{id}` URL，返回 200 状态码但 HTML 体内只有 JS 脚本标签，没有任何文章内容（`js_content` 不存在，`__QMTPL_SSR_DATA__` 不存在）。

这不是传统反爬，而是微信文章页是**纯 JS 渲染页面**（SPA），服务器返回的 HTML 是一个空壳，真正的文章内容通过 JS 从后端 API 加载。没有有效登录 cookie 的请求会被微信服务端直接拒绝，返回错误页。

| 爬取方式 | 可行性 | 说明 |
|---------|--------|------|
| 直接请求 mp.weixin.qq.com | ❌ | 需要登录 cookie，无 cookie 返回「参数错误」或 ret=-2 空壳 |
| curl_cffi 多指纹模拟 | ❌ | TLS 指纹无法绕过微信身份验证层 |
| 搜狗微信搜索 | ⚠️ | 仅人类参考；**Agent 禁止**（见 SKILL.md §6.5.1） |
| Windows 微信 Hook | ✅ | 注入进程，抓取客户端渲染内容（仅限 Windows） |
| 第三方数据 API | ✅ | 新榜/次幂/极致了数据，按订阅付费 |
| BAAI 智源社区 | ✅ | hub.baai.ac.cn 可获取部分文章全文（免费，无视登录态） |

### 1.2 搜狗微信搜索：标题列表（免费，可定时）

```python
from curl_cffi import requests as curl_requests
from bs4 import BeautifulSoup

def sogou_search_articles(keyword: str, max_pages: int = 3) -> list:
    """
    搜狗微信搜索
    选择器：li → h3 → a（不用 li[d]，该属性不稳定）
    账号名：.s-p 元素
    """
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
                articles.append({'title': title, 'sogou_url': link, 'account': account})
    return articles
```

⚠️ **关键发现（2026-05-26 实测）**：搜狗加密链接（`/link?url=...`）follow 重定向后**100%被 antispider 拦截**——不是验证码，而是 Sogou 主动检测爬虫后直接 302 到拦截页，所有指纹模式均无效。

### 1.3 BAAI 智源社区：文章全文（免费，无需登录）

```python
from curl_cffi import requests as curl_requests
from bs4 import BeautifulSoup
from html import unescape

def extract_baai_article(url: str) -> dict:
    """从 BAAI 智源社区提取公众号文章全文（无需登录）"""
    r = curl_requests.get(url, impersonate="chrome", timeout=15)
    soup = BeautifulSoup(r.text, 'html.parser')

    title = soup.select_one('h1').get_text(strip=True) if soup.select_one('h1') else ''
    content_parts = [p.get_text(strip=True) for p in soup.select('p, section')
                     if len(p.get_text(strip=True)) > 30]
    content = '\n\n'.join([unescape(t) for t in content_parts])
    pub_date = next((m.get('content', '')[:20] for m in soup.select('meta')
                   if 'release_date' in (m.get('property') or '').lower()), '')
    return {'title': title, 'content': content, 'pub_date': pub_date, 'url': url}

# 示例：从 BAAI 获取新智元招聘文章
article = extract_baai_article("https://hub.baai.ac.cn/view/36507")
# → 成功获取完整正文（2024-04-18发布的招聘文章，1070字）
```

覆盖范围：主要收录科技类公众号（新智元、机器之心等），非全量实时，但内容质量高。

### 1.4 第三方数据 API（推荐生产环境）

| 平台 | 价格区间 | 数据完整性 |
|------|---------|-----------|
| 新榜 | ¥2000-5000/月 | 高（阅读/点赞/评论） |
| 次幂数据 | ¥500-2000/月 | 中高 |
| 极致了数据 | ¥500-1500/月 | 中 |

---

## 二、自动发布：微信公众号文章发布 API

### 2.1 微信官方草稿箱 API（个人订阅号可用）

```
1. 获取 access_token
   GET https://api.weixin.qq.com/cgi-bin/token?grant_type=client_credential&appid={APPID}&secret={APPSECRET}
2. 新建草稿（POST）
   POST https://api.weixin.qq.com/cgi-bin/draft/add?access_token={TOKEN}
   Body: { "articles": [ { "title": "...", "content": "...", "author": "...", "digest": "...", "thumb_media_id": "...", "need_open_comment": 1 } ] }
3. 获取永久素材 media_id（用于封面图）
   POST https://api.weixin.qq.com/cgi-bin/material/add_material?access_token={TOKEN}
```

⚠️ **封面图必填**：创建草稿前必须先上传封面图获取 `thumb_media_id`，无法跳过此步。

### 2.2 freepublish API 回收说明（2025年7月起）

| 能力 | 个人订阅号 | 认证企业订阅号 | 认证服务号 |
|------|-----------|--------------|-----------|
| 获取 access_token | ✅ | ✅ | ✅ |
| 素材管理（上传图片） | ✅ | ✅ | ✅ |
| 草稿箱 API | ✅ | ✅ | ✅ |
| **freepublish（自动群发）** | ❌ 已回收 | ❌ 已回收 | ✅ |
| 数据统计接口 | ❌ | ✅ | ✅ |

**结论**：个人账号完全可以自动化「写稿 → 排版 → 推草稿箱」，最终发布需手动在公众号后台或「公众号助手」App 点击。认证服务号可实现全流程自动发布。

---

## 三、已知陷阱

1. **搜狗 GBK 编码**：URL 参数层面的编码，`curl_cffi` 会自动处理中文字符，无需手动 `gbk_q = keyword.encode('gbk').decode('latin-1')`
2. **搜狗 antispider 拦截**：follow 搜狗加密链接 100% 被 302 重定向到 antispider 页面，无法拿到真实 mp.weixin URL
3. **微信 ret=-2 空壳**：mp.weixin.qq.com 需要 JS 渲染，curl_cffi 只能拿到 HTML 壳
4. **封面图 media_id 必填**：创建草稿前必须先上传封面图
5. **freepublish API 回收**：2025年7月起个人账号无法通过 API 自动群发

---

## 四、参考项目

- **NewsCrawler**：`https://github.com/NanmiCoder/NewsCrawler` — Python + curl_cffi + Playwright，检测 `window.__QMTPL_SSR_DATA__`
- **wcplusPro**：Windows 微信 Hook 方案，注入进程抓取公众号推送（仅 Windows）
- **artshooter/wechat-publisher**：`https://github.com/artshooter/wechat-publisher` — Markdown → 草稿箱
- **lucianaib0318/wechat-publisher**：`https://github.com/lucianaib0318/wechat-publisher` — 热榜驱动发布助手