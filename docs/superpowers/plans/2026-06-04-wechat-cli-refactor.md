# 微信公众号合集 CLI 重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将多公众号合集流水线重构为 `wechat.py` CLI（login → fetch → build → preview → publish --confirm），Agent 仅通过固定子命令调用。

**Architecture:** 单一入口 `wechat.py` + `lib/` 五模块（session / mp_client / fetcher / builder / draft）；会话混合策略（httpx + cookie 优先，CDP XHR 回退）；状态写入 `state/`，用户 HTML 写入 `output/`。从 `scripts/wechat_auto_workflow.py` 抽取已验证逻辑，不重写草稿 API。

**Tech Stack:** Python 3.11+、`argparse`、`httpx`、`websocket-client`、`PyYAML`、现有 `urllib` 草稿 API

**Spec:** `docs/superpowers/specs/2026-06-04-wechat-cli-refactor-design.md`

---

## File Map（第一期）

| 文件 | 职责 |
|------|------|
| `wechat.py` | CLI 子命令路由、exit code |
| `lib/paths.py` | 项目根、`state/`、`output/`、`config/` 路径常量 |
| `lib/guides.py` | `LOGIN_GUIDE`、`ARTICLE_LIST_EMPTY_GUIDE`、`ENV_GUIDE`（从 monolith 迁出） |
| `lib/session.py` | CDP 检测、扫码等待、cookie/token 导出、`session.json` 读写 |
| `lib/cdp.py` | `_cdp_tabs`、`_cdp_eval`、`cdp_xhr`（ASI 安全）、`_cdp_open_tab`（PUT） |
| `lib/mp_client.py` | `MpClient.get()`：httpx 优先 → CDP 回退 |
| `lib/fetcher.py` | `search_account`、`list_articles`、`fetch_article_text`、`fetch_account_latest` |
| `lib/builder.py` | 合集 HTML + `draft_pending.json` |
| `lib/draft.py` | 读 `~/.wechat_draft_config.json`、`publish_draft()` |
| `config/accounts.yaml` | 默认三家公众号 |
| `tests/test_builder.py` | builder 快照/结构测试 |
| `tests/test_mp_client.py` | cookie 序列化、ret 判断 |
| `SKILL.md` | §6.5 改为 CLI 命令文档 |
| `scripts/digest_roundup.py` | deprecated 薄包装 |

**保留不删：** `scripts/wechat_auto_workflow.py`（第二期前兼容）

---

### Task 1: 脚手架与路径常量

**Files:**
- Create: `lib/__init__.py`
- Create: `lib/paths.py`
- Create: `config/accounts.yaml`
- Create: `.gitignore`（若无则创建；追加 `state/`）
- Create: `requirements.txt`

- [ ] **Step 1: 创建目录与 gitignore**

```bash
mkdir -p lib state output config tests
touch lib/__init__.py
```

在 `.gitignore` 追加：

```
state/
output/
__pycache__/
*.pyc
.pytest_cache/
```

- [ ] **Step 2: 写入 `lib/paths.py`**

```python
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "state"
OUTPUT_DIR = ROOT / "output"
CONFIG_DIR = ROOT / "config"

SESSION_FILE = STATE_DIR / "session.json"
ARTICLES_FILE = STATE_DIR / "articles.json"
DRAFT_PENDING_FILE = STATE_DIR / "draft_pending.json"
PUBLISH_RESULT_FILE = STATE_DIR / "publish_result.json"
ACCOUNTS_FILE = CONFIG_DIR / "accounts.yaml"
DIGEST_HTML = OUTPUT_DIR / "digest.html"

DRAFT_CONFIG_FILE = Path.home() / ".wechat_draft_config.json"
```

- [ ] **Step 3: 写入 `config/accounts.yaml`**

```yaml
accounts:
  - name: AI寒武纪
  - name: 赛博禅心
  - name: 新智元
```

- [ ] **Step 4: 写入 `requirements.txt`**

```
httpx>=0.27.0
websocket-client>=1.6.0
beautifulsoup4>=4.12.0
PyYAML>=6.0
```

- [ ] **Step 5: 安装依赖**

```bash
cd /Users/teddy/.hermes/skills/marketing/marketing-wechat-official-account
pip install -r requirements.txt
```

Expected: 无报错

- [ ] **Step 6: Commit**

```bash
git add lib/paths.py lib/__init__.py config/accounts.yaml requirements.txt .gitignore
git commit -m "chore: scaffold wechat CLI directories and paths"
```

---

### Task 2: 用户指引常量（guides）

**Files:**
- Create: `lib/guides.py`
- Reference: `scripts/wechat_auto_workflow.py:35-95`

- [ ] **Step 1: 从 monolith 复制并精简 `lib/guides.py`**

将 `LOGIN_GUIDE`、`ARTICLE_LIST_EMPTY_GUIDE`、`ENV_GUIDE`、`IP_WHITELIST_GUIDE` 原样迁入（文案已与 SKILL 对齐）。追加：

```python
PUBLISH_CONFIRM_MSG = """
拒绝发布：缺少 --confirm 标志。
请先运行: python wechat.py preview
确认内容后: python wechat.py publish --confirm
""".strip()

CDP_START_CMD = '''
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \\
  --remote-debugging-port=9222 \\
  --user-data-dir="$HOME/Library/Application Support/Google/Chrome" \\
  --profile-directory="Default" \\
  "https://mp.weixin.qq.com"
'''.strip()
```

- [ ] **Step 2: Commit**

```bash
git add lib/guides.py
git commit -m "chore: extract user-facing guides from monolith"
```

---

### Task 3: CDP 底层（lib/cdp.py）

**Files:**
- Create: `lib/cdp.py`
- Reference: `scripts/wechat_auto_workflow.py:113-233`

- [ ] **Step 1: 抽取 CDP 函数到 `lib/cdp.py`**

从 `wechat_auto_workflow.py` 迁移并保留以下修复：

- `_cdp_tabs()`、`check_cdp_available()`
- `_cdp_open_tab(url)` 使用 **`urllib.request.Request(url, method="PUT")`**
- `_cdp_close_tab(tab_id)`
- `_cdp_eval(ws_url, expression)`
- `cdp_xhr(ws_url, js)` 使用 `var __r=...; return __r`（防 ASI）
- `ensure_token(ws_url, token)` 导航 home 提取 token

常量：`CDP_HOST = "localhost"`, `CDP_PORT = 9222`

- [ ] **Step 2: 手动验证 CDP 可用**

```bash
curl -s http://127.0.0.1:9222/json/version | head -3
```

Expected（Chrome 已开）: `"Browser": "Chrome/..."`  
Expected（未开）: connection refused → `check_cdp_available()` 应抛带 `CDP_START_CMD` 的异常

- [ ] **Step 3: Commit**

```bash
git add lib/cdp.py
git commit -m "refactor: extract CDP helpers to lib/cdp.py"
```

---

### Task 4: 会话层（lib/session.py）

**Files:**
- Create: `lib/session.py`
- Modify: `lib/cdp.py`（如需 `get_mp_tab_ws()` 辅助）

- [ ] **Step 1: 实现 session 读写**

```python
# lib/session.py 核心接口
def load_session() -> dict | None: ...
def save_session(data: dict) -> Path: ...
def session_age_hours(data: dict) -> float: ...

def export_session_from_cdp(*, host: str = "localhost", port: int = 9222) -> dict:
    """导航 mp 后台，提取 token + cookies，返回 session dict。"""

def validate_session(data: dict) -> bool:
    """token 非空且非 777/EMPTY。"""

def wait_for_login(ws_url: str, timeout_sec: int = 180, poll_sec: int = 5) -> str:
    """轮询 ensure_token，成功返回 token，超时抛 RuntimeError(LOGIN_GUIDE)。"""
```

`export_session_from_cdp` 实现要点：

1. `cdp.ensure_token(ws, "")`
2. CDP `Network.getCookies` 或 `document.cookie` + 已知域名补全 → `cookies` 列表
3. 写 `exported_at` ISO8601、`cdp_host`、`cdp_port`

- [ ] **Step 2: 实现 `cmd_login` 逻辑（暂在 session 模块）**

```python
def run_login(*, wait: bool = True) -> int:
    check_cdp_available()  # exit 2 指引
    ws = get_mp_tab_ws()   # 无 tab 则 navigate 到 mp.weixin.qq.com
    if wait:
        token = wait_for_login(ws)
    else:
        token = ensure_token(ws, "")
    if not token or token in ("777", "EMPTY"):
        print(LOGIN_GUIDE); return 2
    session = export_session_from_cdp()
    save_session(session)
    print(f"✓ session 已写入 {SESSION_FILE}")
    return 0
```

- [ ] **Step 3: 手动验证（需用户已在调试 Chrome 登录）**

```bash
python -c "from lib.session import run_login; import sys; sys.exit(run_login(wait=False))"
cat state/session.json | python -m json.tool | head -20
```

Expected: `token` 为数字字符串，`cookies` 非空数组

- [ ] **Step 4: Commit**

```bash
git add lib/session.py
git commit -m "feat: session export and login flow"
```

---

### Task 5: MpClient 混合请求（lib/mp_client.py）

**Files:**
- Create: `lib/mp_client.py`
- Create: `tests/test_mp_client.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_mp_client.py
from lib.mp_client import cookies_to_httpx, should_fallback_cdp, parse_mp_json

def test_cookies_to_httpx():
    raw = [{"name": "a", "value": "1", "domain": ".weixin.qq.com", "path": "/"}]
    jar = cookies_to_httpx(raw)
    assert jar.get("a", domain="mp.weixin.qq.com") == "1"

def test_should_fallback_cdp_empty():
    assert should_fallback_cdp("", {}) is True

def test_should_fallback_cdp_csrf():
    assert should_fallback_cdp('{"base_resp":{"ret":200040}}', {}) is True

def test_parse_mp_json_ok():
    data = parse_mp_json('{"base_resp":{"ret":0},"list":[]}')
    assert data["base_resp"]["ret"] == 0
```

- [ ] **Step 2: 运行测试确认 FAIL**

```bash
pytest tests/test_mp_client.py -v
```

Expected: FAIL `ModuleNotFoundError` 或函数未定义

- [ ] **Step 3: 实现 `lib/mp_client.py`**

```python
class MpClient:
    def __init__(self, session: dict):
        self.token = session["token"]
        self.cookies = session["cookies"]
        self._ws_url = ...  # 从 cdp 获取 mp tab ws，可选

    def get(self, path: str, params: dict | None = None) -> dict:
        # 1. httpx GET https://mp.weixin.qq.com{path}?...&token={self.token}
        # 2. 若 should_fallback_cdp → cdp_xhr 同步 GET
        # 3. parse_mp_json → dict；仍失败抛 RuntimeError(LOGIN_GUIDE)
```

`should_fallback_cdp(raw_text, parsed)` 条件：

- `raw_text` 为空
- JSON 解析失败
- `base_resp.ret` in `(200040, -1)` 或 `ret != 0` 且非预期空列表场景

- [ ] **Step 4: 运行测试 PASS**

```bash
pytest tests/test_mp_client.py -v
```

- [ ] **Step 5: Commit**

```bash
git add lib/mp_client.py tests/test_mp_client.py
git commit -m "feat: MpClient httpx-first with CDP fallback"
```

---

### Task 6: 采集层（lib/fetcher.py）

**Files:**
- Create: `lib/fetcher.py`
- Reference: `scripts/wechat_auto_workflow.py:256-370, 416-440`

- [ ] **Step 1: 实现 search + list（fakeid 不解码）**

```python
def search_account(client: MpClient, query: str) -> dict:
    # GET /cgi-bin/searchbiz?action=search_biz&query=...&token=...
    # 匹配 nickname 或 alias

def list_articles(client: MpClient, fakeid: str, count: int = 8) -> list:
    # GET /cgi-bin/appmsg?action=list_ex&fakeid={fakeid}&type=9&count=...
    # fakeid 直接使用 searchbiz 返回值，禁止 base64.b64decode
```

- [ ] **Step 2: 实现正文抓取（新 Tab）**

从 monolith 迁移 `fetch_article_text`：

- `_cdp_open_tab(article_url)` via PUT
- sleep `wait_sec`（默认 18）
- 评估 `#js_content`；失败返回 `{"error": "NO_CONTENT"}`

- [ ] **Step 3: 实现 `fetch_account_latest`**

```python
def fetch_account_latest(client: MpClient, account_name: str, ws_url: str) -> dict:
    account = search_account(client, account_name)
    articles = list_articles(client, account["fakeid"], count=8)
    ranked = sorted(articles, key=lambda a: a.get("update_time", 0), reverse=True)
    body, latest, link = {}, {}, ""
    for candidate in ranked[:6]:
        link = candidate.get("link", "")
        if not link:
            continue
        latest = candidate
        body = fetch_article_text(ws_url, link, wait_sec=18)
        if body.get("error") == "NO_CONTENT":
            body = fetch_article_text(ws_url, link, wait_sec=25)
        if not body.get("error"):
            break
    title = (latest.get("title") or "").strip()
    digest = (latest.get("digest") or "").strip()
    if not body.get("error"):
        if not digest:
            digest = _digest_from_article_text(body.get("text", ""))
        return {"name": account_name, "title": title, "url": link,
                "digest": digest, "body_skipped": False, "nickname": account.get("nickname", account_name)}
    # 元数据兜底
    list_digest = digest or title
    return {"name": account_name, "title": title, "url": link,
            "digest": list_digest, "body_skipped": True, "nickname": account.get("nickname", account_name)}
```

**关键：** `title` 永远来自 `list_ex`，不用 `body["title"]`。

- [ ] **Step 4: 实现 `run_fetch`**

```python
def run_fetch(accounts: list[str] | None = None) -> int:
    session = load_session()
    if not session or not validate_session(session):
        print(LOGIN_GUIDE); return 2
    names = accounts or load_accounts_from_yaml()
    client = MpClient(session)
    ws = get_mp_tab_ws()
    sources = [fetch_account_latest(client, n, ws) for n in names]
    write_articles_json(sources)
    for s in sources:
        print(f"■ {s['name']}: {s['title'][:50]}")
    return 0
```

- [ ] **Step 5: 集成验证（需 live session）**

```bash
python wechat.py fetch   # Task 8 完成后；或 python -c "from lib.fetcher import run_fetch; ..."
python -m json.tool state/articles.json
```

Expected: 三家 `title`/`url` 互不相同

- [ ] **Step 6: Commit**

```bash
git add lib/fetcher.py
git commit -m "feat: fetch accounts via MpClient with multi-article retry"
```

---

### Task 7: 构建层（lib/builder.py）

**Files:**
- Create: `lib/builder.py`
- Create: `tests/test_builder.py`
- Reference: `scripts/digest_roundup.py:42-52`, `wechat_auto_workflow.py:933-953`

- [ ] **Step 1: 写 builder 测试**

```python
# tests/test_builder.py
from lib.builder import build_roundup_html, build_draft_pending

SAMPLE_SOURCES = [
    {"name": "A", "title": "标题A", "url": "http://a", "digest": "摘要A"},
    {"name": "B", "title": "标题B", "url": "http://b", "digest": "摘要B"},
]

def test_build_roundup_contains_all_sources():
    html = build_roundup_html(SAMPLE_SOURCES, "汇总导语")
    assert "标题A" in html and "标题B" in html
    assert "http://a" in html and "摘要A" in html

def test_build_draft_pending_title_date():
    meta = build_draft_pending(SAMPLE_SOURCES, html_path="output/digest.html")
    assert meta["title"].startswith("AI公众号精选｜")
    assert meta["html_path"] == "output/digest.html"
    assert len(meta["sources"]) == 2
```

- [ ] **Step 2: 运行 FAIL**

```bash
pytest tests/test_builder.py -v
```

- [ ] **Step 3: 实现 `lib/builder.py`**

迁移 `compose_hotspot_article` + `digest_roundup.build_roundup_html` 的「原文直达」列表：

```python
def build_roundup_html(sources: list[dict], digest: str) -> str: ...

def build_draft_pending(sources: list[dict], html_path: str) -> dict:
    tz = timezone(timedelta(hours=8))
    today = datetime.now(tz).strftime("%Y年%m月%d日")
    return {
        "title": f"AI公众号精选｜{today}",
        "digest": "汇总 AI寒武纪、赛博禅心、新智元最新推送，附原文链接与一句话导读。",
        "html_path": html_path,
        "sources": sources,
    }

def run_build() -> int:
    articles = load_articles_json()  # 无文件 return 1
    html = build_roundup_html(articles["sources"], "...")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    DIGEST_HTML.write_text(html, encoding="utf-8")
    pending = build_draft_pending(articles["sources"], str(DIGEST_HTML.relative_to(ROOT)))
    save_draft_pending(pending)
    print(f"✓ HTML: {DIGEST_HTML}")
    return 0
```

每个 source 传入 builder 前设置 `highlight = digest[:80]`。

- [ ] **Step 4: pytest PASS**

```bash
pytest tests/test_builder.py -v
```

- [ ] **Step 5: Commit**

```bash
git add lib/builder.py tests/test_builder.py
git commit -m "feat: build digest HTML and draft_pending metadata"
```

---

### Task 8: 草稿 API（lib/draft.py）

**Files:**
- Create: `lib/draft.py`
- Reference: `scripts/wechat_auto_workflow.py:860-930, 1014-1044`

- [ ] **Step 1: 实现凭证加载**

```python
def load_draft_credentials() -> tuple[str, str]:
    # 优先 ~/.wechat_draft_config.json，其次 WECHAT_APPID/SECRET
    # 缺失抛 RuntimeError(ENV_GUIDE)
```

- [ ] **Step 2: 迁移 `publish_html_draft` 简化版**

第一期合集：

- 复用 monolith 的 `get_access_token`、`upload_cover_image`、`resolve_cover`、`draft_publish`
- 或 `from scripts.wechat_auto_workflow import publish_html_draft` 作为临时桥接（第二期再内联）

推荐第一期桥接以减少风险：

```python
def run_publish(*, confirm: bool) -> int:
    if not confirm:
        print(PUBLISH_CONFIRM_MSG); return 1
    pending = load_draft_pending()
    html = Path(pending["html_path"]).read_text(encoding="utf-8")
    appid, secret = load_draft_credentials()
    from scripts.wechat_auto_workflow import publish_html_draft
    media_id = publish_html_draft(
        pending["title"], html, digest=pending["digest"],
        appid=appid, appsecret=secret,
    )
    save_publish_result({"media_id": media_id, "title": pending["title"]})
    print(f"✓ 草稿已写入 media_id={media_id}")
    return 0
```

- [ ] **Step 3: Commit**

```bash
git add lib/draft.py
git commit -m "feat: publish draft with --confirm gate"
```

---

### Task 9: CLI 入口（wechat.py）

**Files:**
- Create: `wechat.py`

- [ ] **Step 1: 实现 argparse 子命令**

```python
#!/usr/bin/env python3
"""微信公众号合集流水线 CLI。Agent 仅通过本脚本子命令操作。"""
import argparse, sys
from lib.session import run_login, run_status
from lib.fetcher import run_fetch
from lib.builder import run_build
from lib.draft import run_publish

def main():
    parser = argparse.ArgumentParser(prog="wechat")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("login", help="导出 mp 后台 session")
    sub.add_parser("status", help="检查 CDP / session / 草稿凭证")
    p_fetch = sub.add_parser("fetch", help="采集公众号最新文")
    p_fetch.add_argument("--accounts", nargs="+", help="覆盖 config/accounts.yaml")
    sub.add_parser("build", help="生成 output/digest.html")
    p_prev = sub.add_parser("preview", help="只读预览")
    p_prev.add_argument("--open", action="store_true", help="系统浏览器打开 HTML")
    p_pub = sub.add_parser("publish", help="写入草稿箱")
    p_pub.add_argument("--confirm", action="store_true", help="确认发布（必填）")

    args = parser.parse_args()
    # 映射到 run_* 返回 exit code
```

- [ ] **Step 2: 实现 `status`**

打印表格：

- CDP `:9222` 是否可连
- `session.json` 是否存在、token、`exported_at` 距今小时数
- `~/.wechat_draft_config.json` 是否存在

- [ ] **Step 3: 实现 `preview`**

读 `draft_pending.json`，打印 title、html_path、每家 title+digest；`--open` 时 `webbrowser.open(file://...)`

- [ ] **Step 4: 验证 CLI 帮助**

```bash
python wechat.py --help
python wechat.py publish
```

Expected: `publish` 无 `--confirm` → exit 1 + `PUBLISH_CONFIRM_MSG`

- [ ] **Step 5: Commit**

```bash
git add wechat.py
git commit -m "feat: wechat.py CLI with login/fetch/build/preview/publish"
```

---

### Task 10: 文档与迁移

**Files:**
- Modify: `SKILL.md`（§6.5、§6.5.1）
- Modify: `scripts/digest_roundup.py`

- [ ] **Step 1: 更新 SKILL.md §6.5**

将执行流程改为：

```bash
python wechat.py login
python wechat.py status
python wechat.py fetch
python wechat.py build
python wechat.py preview
python wechat.py preview --open   # 可选
python wechat.py publish --confirm
```

§6.5.1 追加：**Agent 禁止 import lib / wechat_auto_workflow**，只能调用上述命令。

- [ ] **Step 2: deprecated `digest_roundup.py`**

文件头加警告；`main()` 改为：

```python
print("deprecated: 请使用 python wechat.py fetch && python wechat.py build")
# 可选：subprocess 调用 wechat.py 保持向后兼容
```

- [ ] **Step 3: monolith 文件头加 deprecated 注释**

`scripts/wechat_auto_workflow.py` 顶部：

```python
# DEPRECATED as public API — use wechat.py CLI. Internal import only until phase 2.
```

- [ ] **Step 4: Commit**

```bash
git add SKILL.md scripts/digest_roundup.py scripts/wechat_auto_workflow.py
git commit -m "docs: SKILL and scripts point to wechat.py CLI"
```

---

### Task 11: 端到端验收

- [ ] **Step 1: 全流水线（需用户配合登录 + 可选草稿凭证）**

```bash
python wechat.py login
python wechat.py status
python wechat.py fetch
python wechat.py build
python wechat.py preview
python wechat.py publish          # 应 exit 1
python wechat.py publish --confirm  # 有 ~/.wechat_draft_config.json 时 exit 0
```

- [ ] **Step 2: 对照 spec §10 验收表逐项勾选**

| 验收项 | 命令 | 预期 |
|--------|------|------|
| 登录 | `login` | `state/session.json` 有效 token |
| 采集 | `fetch` | 三家 title/url 不同 |
| 构建 | `build` | `output/digest.html` 含链接+简介 |
| 预览 | `preview` | 无 API 调用 |
| 安全 | `publish` vs `publish --confirm` | 无 confirm 失败 |

- [ ] **Step 3: 跑单元测试**

```bash
pytest tests/ -v
```

Expected: 全部 PASS

- [ ] **Step 4: Commit（若有验收中修复）**

```bash
git add -A
git commit -m "test: e2e verification and fixes for wechat CLI phase 1"
```

---

## Spec Coverage Self-Review

| Spec 章节 | 对应 Task |
|-----------|-----------|
| §3 CLI 命令契约 | Task 9 |
| §4 混合会话 | Task 4, 5 |
| §5 采集层 fakeid/重试 | Task 6 |
| §6 build/preview/publish | Task 7, 8, 9 |
| §7 Agent 规则 | Task 10 |
| §8 错误处理 | Task 2, 4, 5, 8, 9 |
| §9 迁移 | Task 10 |
| §10 验收 | Task 11 |

无 TBD；第二期单篇 pipeline 明确不在本 plan。

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-06-04-wechat-cli-refactor.md`.

**两种执行方式：**

1. **Subagent-Driven（推荐）** — 每个 Task 派发独立 subagent，任务间做 review，迭代快  
2. **Inline Execution** — 本会话按 Task 顺序执行，每 2–3 个 Task 设检查点

你选哪种？回复「subagent」或「inline」即可开始实现。
