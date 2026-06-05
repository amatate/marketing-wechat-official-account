# 文章抓取本地缓存（2026-05-27）

## 目的

避免重复 CDP 抓取同一篇文章（耗时长、依赖 Chrome 登录）。Agent 在调用 `fetch_article_with_cache` 前，应优先 `load_cached_article`。

## 缓存文件结构

```
{cache_root}/{slug}/
  fetch.json      # 完整抓取结果（title/html/text/url/fetched_at）
  content.html    # html 副本，便于人工查看
```

`slug` 来自 URL 路径 `/s/{slug}`，例如 `IColxYtSASQ8R_WaUDOJnA`。

## 读取优先级

1. `local_paths` 参数（如 pipeline 的 `{output_dir}/fetch.json`）
2. `$WECHAT_ARTICLE_CACHE_DIR/{slug}/fetch.json`
3. skill 默认 `{skill}/cache/articles/{slug}/fetch.json`

## API

| 函数 | 用途 |
|------|------|
| `load_cached_article(url, local_paths=...)` | 只读缓存，不启动 Chrome |
| `fetch_article_with_cache(ws_url, url, ...)` | 缓存命中返回；未命中 CDP 抓取并写回 |
| `save_article_cache(url, result, ...)` | 手动写入缓存 |
| `default_article_cache_dir()` | 查看默认缓存根目录 |

## 返回字段

除 `title` / `html` / `text` 外：

- `from_cache`: `True` 表示来自本地
- `cache_path`: 命中的 `fetch.json` 绝对路径
- `fetched_at`: ISO 时间（东八区）
- `url`: 规范化后的文章 URL

## 强制刷新

```python
fetch_article_with_cache(ws_url, url, force_refresh=True)
run_pipeline(url, output_dir, force_refresh=True)
```

CLI：`python wechat_auto_workflow.py <URL> --refresh`

## 有效缓存判定

`fetch.json` 必须同时满足：

- 无 `error` 字段
- `html` 非空
- `text` 去空白后非空
- `url` slug 与请求 URL 一致（若记录了 url）
