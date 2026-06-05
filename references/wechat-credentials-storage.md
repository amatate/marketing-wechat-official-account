# 微信公众号草稿箱凭证存储规范

## 凭证清单

| 凭证 | 来源 | 用途 |
|------|------|------|
| AppID | mp.weixin.qq.com → 基本配置 | 草稿箱 API |
| AppSecret | mp.weixin.qq.com → 基本配置（仅显示一次） | 草稿箱 API，生成 access_token |
| Token | 草稿箱 API 返回的 access_token | 所有 API 调用 |
| IP 白名单 | 需将服务器公网 IP 加入白名单 | errcode 40164 防护 |

## 存储位置

在 `~/.wechat_draft_config.json` 存储（**不要硬编码在脚本或记忆里**）：

```json
{
  "appid": "wx9f69f8f3c6a54d5e",
  "appsecret": "YOUR_APP_SECRET_HERE",
  "ip_whitelist": ["YOUR_PUBLIC_IP"],
  "note": "获取公网IP: curl -4 -s ifconfig.me"
}
```

加载方式（在 pipeline 脚本开头）：
```python
import json
from pathlib import Path

cfg = json.loads(Path.home() / ".wechat_draft_config.json").read_text())
appid = cfg["appid"]
appsecret = cfg["appsecret"]
```

## 常见错误

- **errcode 40125**：`appsecret` 无效。AppSecret 重置后会失效，需更新配置文件。
- **errcode 40164**：当前服务器公网 IP 不在白名单。添加方法：`curl -4 -s ifconfig.me` 获取 IP → mp.weixin.qq.com → 基本配置 → IP 白名单。
- **errcode 40013**：`appid` 格式错误，应以 `wx` 开头。

## AppSecret 泄露风险

AppSecret 相当于公众号密码。**不要**写入 Git 仓库、`data/` 目录或任何同步到网络的配置文件。