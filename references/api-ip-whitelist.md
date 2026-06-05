# 微信 API IP 白名单配置（errcode 40164）

## 现象

调用草稿箱 API 时出现：

```json
{"errcode": 40164, "errmsg": "invalid ip ... not in whitelist"}
```

或 Python 报错：`获取 access_token 失败: {'errcode': 40164, ...}`

## 原因

公众号 **AppID/AppSecret** 已配置，但当前机器的**公网出口 IP** 未加入微信公众平台 IP 白名单。

## 解决步骤

### 1. 获取当前公网 IP

在**运行 pipeline 的同一台机器**上执行：

```bash
curl -4 -s ifconfig.me
# 或
curl -4 -s ip.sb
```

记下返回的 IPv4 地址（如 `203.0.113.10`）。

> 家庭宽带 IP 可能变动；公司 VPN、云服务器、Cursor Agent 环境各自 IP 不同，需分别添加。

### 2. 在公众号后台添加白名单

1. 打开 [微信公众平台](https://mp.weixin.qq.com) 并登录
2. **设置与开发** → **基本配置**
3. 找到 **IP白名单** → 点击「修改」或「查看」
4. 添加步骤 1 获取的 IPv4
5. 保存（部分账号需管理员扫码确认）

### 3. 验证

```bash
export WECHAT_APPID=wx你的AppID
export WECHAT_APPSECRET=你的AppSecret

python3 -c "
import os, urllib.request, json
url = 'https://api.weixin.qq.com/cgi-bin/token?grant_type=client_credential&appid=%s&secret=%s' % (
    os.environ['WECHAT_APPID'], os.environ['WECHAT_APPSECRET'])
print(json.loads(urllib.request.urlopen(url, timeout=15).read()))
"
```

成功时应返回 `access_token` 和 `expires_in`，而非 `errcode: 40164`。

### 4. 重新运行 pipeline

白名单生效通常**立即**生效，无需等待。若仍失败：

- 确认 AppID/AppSecret 属于**目标公众号**
- 确认添加的是**公网 IP**，不是 `127.0.0.1` 或内网 `192.168.x.x`
- 若走代理/VPN，添加代理出口 IP
- 检查是否误用了测试号/其他公众号凭证

## Agent 处理规则

遇到 `40164` 时：

1. **停止**重试草稿 API（重试无效）
2. 输出 `IP_WHITELIST_GUIDE`（见 `wechat_auto_workflow.py`）
3. 帮用户执行 `curl -4 ifconfig.me` 获取待添加 IP
4. 等待用户确认已在后台添加白名单后再继续

## 相关 errcode

| errcode | 含义 | 处理 |
|---------|------|------|
| 40164 | IP 不在白名单 | 按本文添加 IP |
| 40013 | invalid appid | 检查 WECHAT_APPID |
| 40125 | invalid appsecret | 重置/更新 AppSecret |
| 48001 | api unauthorized | 账号未认证或接口权限不足 |
