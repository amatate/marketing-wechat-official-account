# 微信公众号合集流水线 — 成功路径手册（2026-06 实测）

> 经 AI寒武纪/赛博禅心/新智元合集、中国电力报单号测试验证。

## 一句话总结

**专用调试 Chrome 手动登录一次 → `fetch` 实时附着 CDP 发 XHR → `build` 整合 → `publish --confirm` 写草稿箱。**

禁止：搜狗/RSS 兜底、对后台 Tab `Page.navigate`、`httpx` 直调后台 API、双重 URL 编码 query。

---

## 环境清单

| 组件 | 要求 |
|------|------|
| macOS + Chrome 148+ | 须独立 `--user-data-dir`（见 `cdp-session-attach.md`） |
| Python 3.11+ | `pip install -r requirements.txt` |
| mp 后台登录 | 调试 Chrome 内扫码，URL 含 `token=` |
| 草稿 API | `~/.wechat_draft_config.json` + IP 白名单（40164） |

---

## 标准命令（Agent 唯一入口）

```bash
cd marketing-wechat-official-account

# 1. 启动调试 Chrome（与日常 Chrome 并行）
./scripts/start_chrome.sh
# 在弹出窗口登录 mp.weixin.qq.com，保持 Tab 不关

# 2. 采集（每次自动附着，无需先 login）
python wechat.py fetch
# 单号测试：python wechat.py fetch --accounts 中国电力报

# 3. 整合 + 预览
python wechat.py build
python wechat.py preview

# 4. 写草稿箱（须 --confirm）
python wechat.py publish --confirm
```

`login` 可选，仅缓存 session；**fetch 不依赖过期 session.json**。

---

## 采集规则（fetch）

1. **最新发布日全量**：每个公众号拉最近 30 篇，取 `update_time` 最大日期当天的**全部**文章（含统计推送）。
2. **API 仅 CDP XHR**：微信拒绝 httpx/curl（`200003 invalid session`），必须在浏览器上下文 `XMLHttpRequest`。
3. **query 禁止预编码**：`urlencode` 一次即可；`quote(query)` 再 encode 会导致 `list:[]`。
4. **正文新 Tab 抓**：`fetch_article_text` 开新 Tab，不污染后台 Tab token。
5. **被动附着**：不 `Page.navigate`，避免踢登录态。

---

## 整合规则（build）

- 按文章标题分节，附发布时间、导读、原文链接
- 标题自动：`单号 → {名}精选｜日期`；多号 → `{A·B·C}精选｜日期`
- 合集 HTML：`output/digest.html`；元数据：`state/draft_pending.json`

---

## 发布规则（publish）

- 凭证：`~/.wechat_draft_config.json`（`appid` / `appsecret`）
- IP 白名单：API 报错中的 IPv4 加入 mp 基本配置（非 127.0.0.1）
- 封面：合集无图时，从首篇来源文 CDP 抓 HTML 提取 `mmbiz` 封面
- 成功标志：输出 `media_id`，后台草稿箱可见

---

## 故障对照

| 现象 | 原因 | 处理 |
|------|------|------|
| CDP 502 / 不可用 | Chrome 未开或默认 Profile | `./scripts/start_chrome.sh` |
| 登录超时 / token=777 | Session 过期或 navigate 踢出 | 重扫；禁止 login 跳转 |
| `list:[]` ret=0 | query 双重编码 | 已修：`query` 原文传入 |
| `200003 invalid session` | httpx 直调 | 走 CDP XHR（`cdp_only=True`） |
| `export_cookies` 超时 | Network.getCookies 卡住 | fetch 跳过 cookie 导出 |
| `40164` | IP 未白名单 | 加 API 报错中的 IPv4 |
| 封面失败 | 合集 HTML 无图 | publish 自动抓来源文封面 |

---

## 账号配置

`config/accounts.yaml`：

```yaml
accounts:
  - name: AI寒武纪
  - name: 赛博禅心
  - name: 新智元
  - name: 中国电力报   # 单号测试示例
```

临时覆盖：`python wechat.py fetch --accounts 中国电力报`
