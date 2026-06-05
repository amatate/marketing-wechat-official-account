# MiniMax Coding Plan API 认证问题（2026-06 实测）

## 问题现象

`coding-plan-monitor` 工具查询 MiniMax Coding Plan 用量时，显示"已用尽 / 0 prompts"，但用户登录官网实际只用了 5%。

## 根本原因

GitHub Issue 确认：[github.com/MiniMax-AI/MiniMax-M2/issues/88](https://github.com/MiniMax-AI/MiniMax-M2/issues/88)

`/coding_plan/remains` 是一个**Web 平台端点**，不支持标准 API Key 认证：

| 认证方式 | 结果 |
|---------|------|
| `Authorization: Bearer sk-cp-a-...` | ❌ `cookie is missing, log in again` |
| `Cookie: api_key=sk-cp-a-...` | ❌ 同上 |
| `x-api-key: sk-cp-a-...` | ❌ 同上 |
| 浏览器 Session Cookie | ✅ 需要这个 |

API 返回 `status_code: 1004`，这是一个专门绑定浏览器 Cookie 的 Web Session 端点。

## 受影响的 Key 类型

- `sk-cp-a-...` — Coding Plan Key：**只支持 Web Session Cookie**，不支持 API Key 认证
- `sk-api-...` — 普通 API Secret Key：**不支持 Coding Plan API**，但可用于标准 API 调用

## 可行方案

| 方案 | 可行性 | 备注 |
|------|--------|------|
| API Key 认证 | ❌ | 端点只支持 Web Cookie |
| CDP 提取 Cookie | ✅ | 需要 Chrome remote debugging + 已登录 MiniMax |
| CDP 读后台 DOM | ✅ | 从 MiniMax Web 后台页面直接读用量 |
| 手动查看官网 | ✅ | 不需要额外技术配置 |