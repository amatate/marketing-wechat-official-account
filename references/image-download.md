# 微信文章图片下载：mmbiz 直链抓取（2026-05-26 实测）

## 核心发现

微信文章 HTML 中的图片有三层属性：

| 属性 | 含义 | 示例 |
|------|------|------|
| `data-croporisrc` | 裁剪后的原图 URL（最高优先级） | `https://mmbiz.qpic.cn/mmbiz_png/...` |
| `data-src` | 懒加载完整图 | `https://mmbiz.qpic.cn/mmbiz_png/...` |
| `src` | 占位图/缩略图 | 通常是 1px 或空 |

**优先级**：`data-croporisrc` > `data-src` > `src`

微信图片直链必须带 `Referer: https://mp.weixin.qq.com/` 请求头，否则 403。

## 下载代码

```python
import re, asyncio, httpx
from pathlib import Path

def extract_img_urls(html: str) -> list[str]:
    img_urls, seen = [], set()
    for m in re.finditer(r'<img[^>]+>', html):
        tag = m.group(0)
        url = (re.search(r'data-croporisrc="([^"]+)"', tag) or
               re.search(r'data-src="([^"]+)"', tag) or
               re.search(r' src="([^"]+)"', tag))
        if url:
            full = url.group(1)
            if full.startswith("//"):
                full = "https:" + full
            if full and full not in seen and not full.startswith("data:"):
                seen.add(full)
                img_urls.append(full)
    return img_urls

async def download_all_images(img_urls, out_dir, concurrency=5):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    semaphore = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient() as client:
        async def dl(i, url):
            async with semaphore:
                resp = await client.get(url,
                    headers={"Referer": "https://mp.weixin.qq.com/"},
                    timeout=15.0)
                resp.raise_for_status()
                ext = (re.search(r'wx_fmt=(\w+)', url) or
                       re.search(r'\.(\w{3,4})(?:\?|&|$)', url))
                ext = (ext.group(1) if ext else "jpg").lower()
                if ext not in ("jpg","jpeg","png","gif","webp","bmp"):
                    ext = "jpg"
                path = out_dir / f"img_{i:03d}.{ext}"
                path.write_bytes(resp.content)
                return url, f"images/img_{i:03d}.{ext}"
        results = await asyncio.gather(*[dl(i+1,u) for i,u in enumerate(img_urls)])
    return dict(results)
```

## 扩展名推断

微信图片 URL 通常包含 `wx_fmt=` 参数，直接指示图片格式：

```python
ext = re.search(r'wx_fmt=(\w+)', url).group(1)  # png, jpg, gif, webp
```

部分旧链接或表情包用 `mmbiz.qpic.cn/...` 直链，扩展名在 URL 路径末段。

## 表情包图片

微信内嵌表情包（`res.wx.qq.com/t/wx_fed/we-emoji/...`）也可下载，带 `imgIndex` 参数：

```
https://res.wx.qq.com/t/wx_fed/we-emoji/res/assets/newemoji/Yellowdog.png#imgIndex=8
```

下载后扩展名为 `.png`，Referer 同样必需。

## 常见错误

| 错误 | 原因 | 解决 |
|------|------|------|
| HTTP 403 | 缺少 Referer 请求头 | 添加 `Referer: https://mp.weixin.qq.com/` |
| `data:` URL | 懒加载占位符 | 跳过以 `data:` 开头的 URL |
| 扩展名空 | URL 无后缀 | 默认 `.jpg` |

## 实测结果

赛博禅心《怎么知道 Agent 真干完活了？》：
- HTML 中提取 18 张图片（含 3 个表情包）
- 并发 5，0.84 秒完成
- **18/18 全部成功，0 失败**