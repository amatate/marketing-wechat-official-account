# 微信公众号合集流水线 CLI 重构设计

**日期**: 2026-06-04  
**状态**: 待实现（第一期：合集流）  
**关联技能**: `marketing-wechat-official-account`

---

## 1. 背景与目标

### 1.1 现状问题

- 核心逻辑集中在 `scripts/wechat_auto_workflow.py`（1000+ 行），职责混杂
- Agent 可直接 `import` 底层函数即兴拼装，流程不可复现
- 登录态依赖 CDP Tab，易与普通 Chrome 混淆；Session 过期后错误信息分散
- 已知技术债：`cdp_xhr` ASI、`fakeid` 误解码、正文抓取污染后台 Tab、标题缓存与 `list_ex` 不一致

### 1.2 重构目标

以**脚本为主导**的固定流水线：

```
login → fetch → build → preview → publish --confirm
```

- 用户：在**受监控的 Chrome**（`--remote-debugging-port=9222`）扫码登录公众号后台
- 系统：导出 session（cookie + token），搜索指定公众号、抓取内容
- 本地：构建 HTML，用户确认后再用 AppID/AppSecret 写入草稿箱
- Agent：**仅允许**调用 CLI 子命令，禁止绕过脚本直调底层

### 1.3 分期范围

| 期次 | 范围 |
|------|------|
| **第一期（本文档）** | 多公众号合集流（原 `digest_roundup.py` 场景） |
| **第二期** | 单篇 pipeline（图片本地化、封面、`run_pipeline`）迁入同一 CLI 框架 |

---

## 2. 架构选型

**选定方案**：单一 CLI 入口 + 内部分模块（`lib/`）。

**未选方案及原因**：

- 多独立脚本编排：Agent 入口过多，状态格式易漂移
- 仅薄封装 monolith：无法解决可维护性与历史 bug 根因

### 2.1 目录结构（第一期）

```
marketing-wechat-official-account/
├── wechat.py                 # CLI 入口
├── lib/
│   ├── session.py            # login、session 导出/校验
│   ├── mp_client.py          # httpx 优先 + CDP 回退
│   ├── fetcher.py            # searchbiz / list_ex / 正文
│   ├── builder.py            # 合集 HTML
│   └── draft.py              # 草稿箱 API
├── config/
│   └── accounts.yaml         # 目标公众号列表
├── state/                    # 运行时状态（gitignore）
├── output/                   # 用户可见 HTML
├── scripts/
│   └── wechat_auto_workflow.py  # 标 deprecated，第二期前保留
└── SKILL.md                  # 仅文档化 CLI 命令
```

### 2.2 数据流

```mermaid
flowchart LR
  login["wechat login"]
  fetch["wechat fetch"]
  build["wechat build"]
  preview["wechat preview"]
  publish["wechat publish --confirm"]

  login -->|session.json| fetch
  fetch -->|articles.json| build
  build -->|digest.html + draft_pending.json| preview
  preview --> publish
  publish -->|publish_result.json| done[完成]
```

---

## 3. CLI 命令契约

Agent 与人类共用同一套命令；**禁止** Agent `import lib.*` 或 `wechat_auto_workflow` 即兴调用。

| 命令 | 作用 | 读取 | 写入 | 退出码 |
|------|------|------|------|--------|
| `wechat login` | 启动/检测 CDP Chrome，引导扫码，导出会话 | CDP `:9222` | `state/session.json` | 0 成功；2 需用户操作 |
| `wechat status` | 报告 CDP、session、草稿凭证状态 | session + config | 终端输出 | 0/2 |
| `wechat fetch` | 按配置搜索公众号并抓取最新文 | `session.json`, `accounts.yaml` | `state/articles.json` | 0/2 |
| `wechat build` | 生成合集 HTML 与待发草稿元数据 | `articles.json` | `output/digest.html`, `state/draft_pending.json` | 0/1 |
| `wechat preview` | 只读展示预览路径与摘要 | `draft_pending.json` | 无（可选 `open` 系统浏览器） | 0 |
| `wechat publish --confirm` | 写入微信公众号草稿箱 | `draft_pending.json`, `~/.wechat_draft_config.json` | `state/publish_result.json` | 0/1/2 |

### 3.1 `publish` 安全闸门

- **无 `--confirm`**：拒绝执行，exit 1，提示「请先 preview 后加 --confirm」
- **有 `--confirm`**：才调用草稿箱 API
- Agent 自动化发布必须显式传 `--confirm`（或由用户终端交互确认，第一期实现 `--confirm` 标志即可）

---

## 4. 会话层（混合策略）

### 4.1 `state/session.json` 格式

```json
{
  "exported_at": "2026-06-04T12:00:00+08:00",
  "token": "455368751",
  "cookies": [
    {"name": "...", "value": "...", "domain": ".weixin.qq.com", "path": "/"}
  ],
  "cdp_host": "localhost",
  "cdp_port": 9222
}
```

### 4.2 `MpClient` 请求策略

1. **优先**：`httpx` + 持久化 cookie + URL 参数 `token` 调用 `searchbiz`、`list_ex`
2. **回退**：若返回 `200040`（invalid csrf）、空 body、或 `base_resp.ret != 0`，且 CDP 可用 → 浏览器内同步 XHR（`cdp_xhr`，注意 ASI：`var __r=...; return __r`）
3. **失败**：打印 `LOGIN_GUIDE`，exit 2，提示 `wechat login`

### 4.3 `login` 子命令职责

- 验证 CDP 端口可连
- 导航至 `https://mp.weixin.qq.com`，检测「Please Log in again」等未登录文案
- 输出明确指引：**必须在带 remote debugging 的 Chrome 窗口扫码**（非日常浏览器）
- 文档化 Chrome 148 `user-data-dir` 限制（见 `references/chrome-profile-path.md`）
- 登录成功后从 CDP `Network.getCookies` 或等效方式导出 cookie，并从后台 URL 提取 `token`

---

## 5. 采集层（`fetch`）

### 5.1 配置 `config/accounts.yaml`

```yaml
accounts:
  - name: AI寒武纪
  - name: 赛博禅心
  - name: 新智元
```

支持环境变量或 CLI `--accounts` 覆盖（第一期可选，默认读 yaml）。

### 5.2 API 使用规范

| API | 用途 | 关键参数 |
|-----|------|----------|
| `searchbiz` | 按名称搜公众号 | `query`, `token` |
| `list_ex` type=9 | 群发列表 | `fakeid` = searchbiz 返回的 **base64 字符串**（禁止 base64 解码为数字 uin） |
| 文章页 | 正文 | 新 Tab `PUT /json/new?{url}`，抓取 `#js_content` |

### 5.3 正文与元数据规则

- **标题**：以 `list_ex` 返回的 `title` 为准（不用正文页 `window.msg_title` 覆盖）
- **简介**：优先 `list_ex.digest`；为空则从正文首段生成
- **最新一篇失败**：按 `update_time` 倒序最多尝试 6 篇；仍失败则用 list 元数据（title + digest/url）兜底并标记 `body_skipped: true`
- **禁止兜底**：搜狗 / Google / RSS / BAAI（延续 SKILL §6.5.1）

### 5.4 `state/articles.json` 格式

```json
{
  "fetched_at": "ISO8601",
  "sources": [
    {
      "name": "AI寒武纪",
      "title": "...",
      "url": "https://mp.weixin.qq.com/s?...",
      "digest": "...",
      "body_skipped": false
    }
  ]
}
```

---

## 6. 构建与确认

### 6.1 `build`

- 输入：`state/articles.json`
- 输出：
  - `output/digest.html` — 微信编辑器兼容 HTML（复用现有 `compose_hotspot_article` 逻辑或等价实现）
  - `state/draft_pending.json`：

```json
{
  "title": "AI公众号精选｜2026年06月04日",
  "digest": "汇总…附原文链接与一句话导读。",
  "html_path": "output/digest.html",
  "sources": []
}
```

### 6.2 `preview`

- 打印 `html_path`、三家标题与简介摘要
- 可选 `--open` 调用系统默认浏览器打开 HTML
- **不调用**草稿 API，不修改 state

### 6.3 `publish --confirm`

- 读取 `~/.wechat_draft_config.json`（`appid`, `appsecret`），规范见 `references/wechat-credentials-storage.md`
- 获取 `access_token` → 上传封面（若 HTML 含封面需求；合集第一期可用默认封面或从 HTML 提取首图）
- 调用草稿箱 `draft/add` API
- 写入 `state/publish_result.json`（`media_id`, `draft_id` 等）
- 处理 `40164` IP 白名单、`40125` secret 失效（见 references）

---

## 7. Agent 集成规则（SKILL 更新要点）

1. 多公众号合集任务执行顺序固定：

   ```
   wechat login → wechat status → wechat fetch → wechat build → wechat preview
   → （用户确认）→ wechat publish --confirm
   ```

2. Agent **不得** `import lib` 或 `wechat_auto_workflow` 绕过 CLI
3. CDP 不可用或未登录：输出 `LOGIN_GUIDE` 后**停止**，等待用户回复「已登录」再跑 `wechat login` / `wechat fetch`
4. 无 `~/.wechat_draft_config.json`：`publish` 失败并指向 credentials 文档

---

## 8. 错误处理

| 场景 | 行为 |
|------|------|
| CDP 未监听 | `login`/`status` 输出 Chrome 启动命令，exit 2 |
| Session 过期 | `fetch`/`mp_client` 提示 `wechat login`，exit 2 |
| 缺 AppID/Secret | `publish` 指向 credentials 文档，exit 2 |
| 单篇 NO_CONTENT | 多篇重试 → 元数据兜底 |
| `publish` 无 `--confirm` | 拒绝，exit 1 |
| list_ex 空列表 | 输出 `ARTICLE_LIST_EMPTY_GUIDE`，exit 2 |

---

## 9. 迁移与兼容

- 第一期完成后：`scripts/digest_roundup.py` 改为调用 `wechat fetch && wechat build` 的薄包装，或标 deprecated 并打印迁移提示
- `scripts/wechat_auto_workflow.py`：保留至第二期；模块内可复用经抽取的函数，但对外入口仅为 `wechat.py`
- `cache/` 目录：逐步迁移为 `state/` + `output/`；第一期可双写或一次性切换

---

## 10. 测试与验收标准（第一期）

| 验收项 | 标准 |
|--------|------|
| 登录 | `wechat login` 在调试 Chrome 扫码后生成有效 `session.json` |
| 采集 | `wechat fetch` 对三家公众号返回**不同** title/url |
| 构建 | `output/digest.html` 含链接 + 简介，三家内容不重复 |
| 预览 | `wechat preview` 不触发 API |
| 安全 | `wechat publish` 无 `--confirm` 失败；有凭证 + `--confirm` 草稿箱可见 |
| Agent | SKILL 文档仅描述 CLI；无搜狗兜底路径 |

---

## 11. 第二期预留（不在本期实现）

- `wechat fetch --url <单篇链接>` 模式
- 图片 URL hash 本地化、`resolve_cover`、`prepare_draft_html`
- 将 `run_pipeline` 迁入 `build --single` 子命令
- 单元测试：`mp_client` mock、`builder` 快照测试

---

## 12. 决策记录

| 决策 | 选项 | 理由 |
|------|------|------|
| 入口形态 | C：CLI 向导 + Agent 固定命令 | 可复现、可审计 |
| 会话策略 | C：httpx + CDP 回退 | cookie 过期时仍可回退；平时更快 |
| 发布确认 | C：preview 只读 + publish 需 `--confirm` | 防 Agent 误发 |
| 交付范围 | C：第一期合集，第二期单篇 | 降低重构风险 |

---

## Spec 自检（2026-06-04）

- [x] 无 TBD / TODO 占位
- [x] 架构与命令表、数据流一致
- [x] 范围限定第一期，第二期单独列出
- [x] `fakeid`、ASI、`--confirm` 等已知坑已写明
- [x] 单期可独立交付、可验收
