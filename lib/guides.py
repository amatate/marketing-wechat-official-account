LOGIN_GUIDE = """
❌ 未检测到微信公众号后台登录态。

请按以下步骤操作：
1. 用 Chrome 打开 https://mp.weixin.qq.com 并扫码登录你的公众号
2. 启动专用调试 Chrome（与日常 Chrome 并行）：
   ./scripts/start_chrome.sh
3. 在弹出窗口扫码登录，确认后台 URL 含 token=
4. 保持 Tab 不关，运行: python wechat.py fetch

说明：
- 发现他人公众号文章列表、抓取正文：必须先完成上述登录（CDP + mp.weixin.qq.com Session）
- 写入草稿箱：仅需 AppID/AppSecret（见 ~/.wechat_draft_config.json），与后台登录无关
- 禁止使用搜狗/Google/第三方 RSS 等路径替代后台登录（见 SKILL.md §6.5.1）
""".strip()

ARTICLE_LIST_EMPTY_GUIDE = """
❌ 已通过后台登录，但无法拉取目标公众号「{account}」的文章列表（app_msg_list 为空）。

请按以下步骤排查（不要改用搜狗等外部搜索）：
1. 确认 Chrome Tab 仍停留在 https://mp.weixin.qq.com 且 Session 未过期（重新扫码登录）
2. 在后台「内容与互动」→ 素材库/草稿箱，用顶部搜索框搜索该公众号名，确认能搜到账号
3. 完全退出 Chrome 后，用 SKILL.md §6.5 的命令重新启动 remote-debugging（必须用已登录 Profile）
4. 若仍为空：在 Chrome 打开该号历史消息页后重试，或请用户从微信客户端复制文章链接交给 pipeline

Agent 不得在此情况下自动改用搜狗、Google、今天看啥、BAAI 等兜底方案。
""".strip()

ENV_GUIDE = """
❌ 未找到草稿箱凭证。

写入草稿箱前请先配置 ~/.wechat_draft_config.json：
  {"appid": "wx...", "appsecret": "..."}

或设置环境变量 WECHAT_APPID / WECHAT_APPSECRET。
详见 references/wechat-credentials-storage.md
""".strip()

IP_WHITELIST_GUIDE = """
❌ 微信 API 返回 errcode 40164：当前 IP 不在公众号白名单。

1. curl -4 -s ifconfig.me  获取公网 IP
2. mp.weixin.qq.com → 设置与开发 → 基本配置 → IP白名单
详见 references/api-ip-whitelist.md
""".strip()

PUBLISH_CONFIRM_MSG = """
拒绝发布：缺少 --confirm 标志。
请先运行: python wechat.py preview
确认内容后: python wechat.py publish --confirm
""".strip()

CDP_START_CMD = '''
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \\
  --remote-debugging-port=9222 \\
  --user-data-dir="$HOME/.wechat-mp-cdp-profile" \\
  "https://mp.weixin.qq.com"
'''.strip()
