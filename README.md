# marketing-wechat-official-account

微信公众号**合集采集 → 整合 → 草稿箱发布** Skill 包。  
通过 Chrome CDP 附着已登录的 `mp.weixin.qq.com` 后台，抓取指定公众号**最新发布日**的全部文章，生成合集 HTML 并写入你自己的公众号草稿箱。

> Agent 使用说明见根目录 [`SKILL.md`](SKILL.md)。  
> 成功路径手册见 [`references/pipeline-success-playbook.md`](references/pipeline-success-playbook.md)。

---

## 功能

| 能力 | 说明 |
|------|------|
| 多号合集采集 | 按 `config/accounts.yaml` 批量抓取 |
| 单号测试 | `fetch --accounts 中国电力报` |
| 最新日全量 | 每个号取最近 30 篇，筛选**最新发布日当天全部文章** |
| 合集整合 | 导读 + 分节正文 + 原文链接 |
| 草稿箱 API | `publish --confirm` 写入你的公众号草稿箱 |

**已验证账号**：AI寒武纪、赛博禅心、新智元、中国电力报（2026-06 实测）。

---

## 环境要求

- macOS（Chrome CDP 方案在 macOS 实测）
- Google Chrome 148+
- Python 3.11+
- 已注册的微信公众号（AppID / AppSecret）
- 能登录 [微信公众平台](https://mp.weixin.qq.com) 后台（用于采集他人公众号列表）

---

## 安装

```bash
# 克隆或解压 skill 包后
cd marketing-wechat-official-account
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## 一次性配置

### 1. 草稿箱 API 凭证

创建 `~/.wechat_draft_config.json`（**不要提交到 Git**）：

```json
{
  "appid": "wx你的AppID",
  "appsecret": "你的AppSecret"
}
```

或设置环境变量：

```bash
export WECHAT_APPID=wx...
export WECHAT_APPSECRET=...
```

### 2. IP 白名单

在本机执行：

```bash
curl -4 -s ifconfig.me
```

将返回的 **IPv4** 添加到：  
mp.weixin.qq.com → **设置与开发** → **基本配置** → **IP 白名单**

若 `publish` 报 `40164`，按 API 报错中的 IP 添加。详见 `references/api-ip-whitelist.md`。

### 3. 待采集公众号

编辑 `config/accounts.yaml`：

```yaml
accounts:
  - name: AI寒武纪
  - name: 赛博禅心
  - name: 新智元
  - name: 中国电力报
```

`name` 须与微信公众平台后台搜索框能搜到的**公众号名称**一致。

---

## 标准工作流

### 第一步：启动调试 Chrome

```bash
./scripts/start_chrome.sh
```

- 使用独立 profile：`~/.wechat-mp-cdp-profile`
- 与日常 Chrome **并行**，互不踢 Session
- 在弹出窗口打开 https://mp.weixin.qq.com 并**扫码登录**
- 确认后台 URL 含 `token=`，**保持 Tab 不关**

验证 CDP：

```bash
curl -s http://127.0.0.1:9222/json/version
```

### 第二步：检查状态（可选）

```bash
python wechat.py status
```

应看到：CDP 可用、Session 有效（或 fetch 时自动附着）、草稿凭证已配置。

### 第三步：采集

```bash
# 采集 accounts.yaml 中全部账号
python wechat.py fetch

# 仅采集单个账号（测试用）
python wechat.py fetch --accounts 中国电力报
```

输出：`state/articles.json`（含标题、链接、导读、发布时间）。

**说明**：
- `fetch` 每次自动从调试 Chrome **实时附着**，一般**无需先** `login`
- `login` 仅用于被动导出 session 缓存，**不会跳转页面**

### 第四步：整合与预览

```bash
python wechat.py build
python wechat.py preview
python wechat.py preview --open   # 用系统浏览器打开 HTML
```

输出：
- `output/digest.html` — 合集正文
- `state/draft_pending.json` — 待发元数据（标题、摘要、来源列表）

标题规则：
- 单号：`{公众号名}精选｜2026年06月05日`
- 多号：`AI寒武纪·赛博禅心·新智元精选｜日期`

### 第五步：写入草稿箱

```bash
python wechat.py publish --confirm
```

成功标志：

```
✓ 草稿已写入 media_id=...
请在 mp.weixin.qq.com → 内容与互动 → 草稿箱 中预览并发布。
```

然后到公众号后台**手动群发**（个人订阅号 API 不支持自动推送粉丝）。

---

## CLI 命令速查

| 命令 | 作用 |
|------|------|
| `./scripts/start_chrome.sh` | 启动专用调试 Chrome |
| `python wechat.py status` | 检查 CDP / session / 凭证 |
| `python wechat.py login` | 可选，被动导出 session 缓存 |
| `python wechat.py fetch` | 采集文章 → `state/articles.json` |
| `python wechat.py fetch --accounts 名` | 覆盖账号列表 |
| `python wechat.py build` | 生成合集 HTML |
| `python wechat.py preview [--open]` | 预览待发草稿 |
| `python wechat.py publish --confirm` | 写入草稿箱（必须带 `--confirm`） |

---

## 目录结构

```
marketing-wechat-official-account/
├── SKILL.md                 # Agent 技能说明（Cursor/Hermes 读取）
├── README.md                # 人类用法（本文件）
├── wechat.py                # CLI 入口
├── requirements.txt
├── config/
│   └── accounts.yaml        # 待采集公众号列表
├── lib/                     # 核心模块（Agent 禁止直接 import）
├── scripts/
│   ├── start_chrome.sh      # 启动调试 Chrome
│   └── wechat_auto_workflow.py  # 草稿 API / 单篇 pipeline（第二期）
├── references/              # 技术参考文档
├── tests/                   # pytest
├── state/                   # 运行时状态（gitignore，不打包）
└── output/                  # 生成的 HTML（gitignore，不打包）
```

---

## 常见问题

### CDP 不可用 / 502

```bash
./scripts/start_chrome.sh
```

不要用 Chrome 默认 Profile 开 CDP（Chrome 148 会失败）。

### 未检测到登录态

1. 在**调试 Chrome**（非日常浏览器）重新扫码登录
2. 保持 mp.weixin.qq.com Tab 不关
3. 再执行 `python wechat.py fetch`

### searchbiz 返回空列表

- 确认公众号名称与后台搜索一致
- 确认已修复 query 双重编码（本包已内置）
- 确认 CDP XHR 路径可用（`status` 检查）

### invalid session (200003)

正常：httpx 直调会失败。本包 `fetch` 已改为 **CDP XHR only**。

### 40164 IP 白名单

将 API 报错中的 IPv4 加入公众平台白名单后重试 `publish --confirm`。

### 封面图失败

合集 HTML 通常无图；`publish` 会自动从首篇来源文 CDP 抓取封面。需保持调试 Chrome 运行。

---

## 开发

```bash
pip install -r requirements.txt
python -m pytest tests/ -q
```

---

## 参考文档

| 文档 | 内容 |
|------|------|
| `references/pipeline-success-playbook.md` | 成功路径手册 |
| `references/cdp-session-attach.md` | CDP 附着方案 |
| `references/wechat-credentials-storage.md` | 凭证存储 |
| `references/api-ip-whitelist.md` | IP 白名单 |
| `docs/superpowers/specs/2026-06-04-wechat-cli-refactor-design.md` | 架构设计 |

---

## 许可

MIT（见 SKILL.md frontmatter）
