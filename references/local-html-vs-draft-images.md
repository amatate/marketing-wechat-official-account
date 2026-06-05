# 本地 HTML 缺图 vs 草稿箱完整：为什么？（2026-05-27 实测）

## 现象

- **草稿箱**：图片完整显示 ✅
- **本地可编辑 HTML**：部分图片缺失 ❌

## 根本原因：两条不同的图片路径

| 输出 | 图片来源 | 渲染环境 |
|------|----------|----------|
| 草稿箱 `draft/add` | 正文保留 **mmbiz CDN URL**（`prepare_draft_html`） | 微信服务器，CDN 鉴权通过 |
| 本地 HTML | **下载到 `images/` 本地路径**（`download_images_hash` + `localize_images`） | 浏览器打开本地文件 |

这是**设计上的两条并行路径**，不是 bug。

## 本地 HTML 缺图的常见原因

### 1. 懒加载 SVG 占位符

微信文章初始 HTML 中大量图片 `src="data:image/svg+xml..."`，真实 URL 在 `data-src`。

- `prepare_draft_html`：读取 `data-src`，保留 mmbiz URL → 草稿完整
- `localize_images`：若下载时只抓到占位符或未等 JS 渲染，会漏图

### 2. 下载失败但替换已发生

`download_images_hash` 静默跳过失败 URL（网络/Referer/超时），`localize_images` 仍可能把 URL 替换成不存在的本地路径。

### 3. 微信 CDN 防盗链

mmbiz 图片带 Referer 校验。草稿在微信内打开天然通过；本地 HTML 若仍引用远程 mmbiz URL 可能显示失败（若未完全本地化）。

### 4. 视频卡片 / 装饰图

`mp-common-videosnap`、135编辑器装饰图在 `prepare_draft_html` 中被移除或保留策略不同。

## 推荐做法

```python
# 草稿发布：用 prepare_draft_html（保留 CDN URL）
draft_html = prepare_draft_html(raw_html, digest, source_url)

# 本地预览编辑：用 download_images_hash + localize_images
# 并在保存前校验：
missing = [u for u in extract_mmbiz_urls(html) if u not in url_map]
if missing:
    print(f"⚠ 未下载 {len(missing)} 张图片")
```

## 若要求本地 HTML 与草稿一致

优先方案：本地 HTML 也使用 `prepare_draft_html` 的输出（远程 mmbiz URL），而非 `localize_images` 路径。
