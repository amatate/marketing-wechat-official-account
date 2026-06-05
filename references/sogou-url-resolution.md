# 搜狗微信加密 URL 逆向解析笔记

> **Agent 禁用**：本 skill 不允许以搜狗/Google/RSS 等替代 mp.weixin.qq.com 后台登录采集。本文档仅保留调研记录，见 `SKILL.md` §6.5.1。

> 本文档记录本次研究中发现的关键技术细节，基于实测验证。

## Sogou URL 加密机制

搜狗微信搜索结果中的文章链接 (`href`) 不是直接的 `mp.weixin.qq.com` URL，而是经过 Sogou 自定义加密的中间 URL，格式如下：

```
/link?url=dn9a_-gY295K0Rci_xozVXfdMkSQTLW6...
```

加密段包含 Base64 变体 + 自定义 XOR 变换，而非标准 base64（`base64 decode` 得到随机乱码字节）。

## 关键发现（2026-05-26 实测）

**Sogou antispider 是硬性拦截，无法通过 curl follow 绕过。**

通过 `curl_requests.get(url, allow_redirects=False)` 跟随搜狗加密链接：

```
请求: GET https://weixin.sogou.com/link?url=dn9a_-gY295K0Rci_...
响应: 302 → location: http://weixin.sogou.com/antispider/?from=%2Flink%3Furl%3D...
```

**100% 的请求均被拦截**，无论用什么浏览器指纹（chrome/edge/safari 均测试）。这是 Sogou 的主动防御机制，不是验证码能绕过的问题。

## base64 解码尝试（本次实测）

```python
encoded = "dn9a_-gY295K0Rci_xozVXfdMkSQTLW6cwJThYulHEtVjXrGTiVgS7801PrF8t1iWyZw5vh1g2OTiFDSOunxQ1qXa8Fplpd9BUdyVx5Ufe0vnp"
base64.b64decode(encoded + "==")
# → b'v\x7fZ\x81\x8d\xbd\xe4\xad\x11r,h\xcdU...' (随机字节乱码)
```

**结论**：这不是标准 base64，是 Sogou 自定义编码，需要逆向 Sogou JS 才能解码。

## 实用结论

| 需求 | 可行方案 | 备注 |
|------|---------|------|
| 获取公众号文章标题列表 | ✅ 搜狗搜索（curl_cffi 直接请求） | 无需登录，免费 |
| 从标题列表获取真实 mp.weixin URL | ❌ Sogou follow 100%被 antispider 拦截 | 无法通过 curl follow 绕过 |
| 从零发现新文章的 article ID | ❌ 需要逆向 Sogou JS 或微信客户端 | 无法通过爬虫从零获取 |
| 获取已知 article URL 的文章内容 | ⚠️ curl_cffi 返回 ret=-2 空壳 | mp.weixin.qq.com 需要 JS 渲染 |
| 通过第三方平台获取 mp.weixin URL | ✅ | 次幂数据/极致了数据（付费） |
| BAAI 智源社区获取文章全文 | ✅ | hub.baai.ac.cn 可直接获取，无需登录 |

## 推荐工具链

```
数据采集：
  - 搜狗搜索 → 标题列表（免费）
  - BAAI 智源社区 → 部分文章全文（免费）
  - 次幂数据/新榜 API → 完整数据（付费）

文章内容获取：
  - 方法A：微信公众号搜索 API（需 cookie，过期需刷新）
  - 方法B：NewsCrawler + 有效 article URL（需 Playwright）
  - 方法C：第三方平台 API（新榜/次幂）
```