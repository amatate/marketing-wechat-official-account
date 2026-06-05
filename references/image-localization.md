# 微信公众号图片本地化技术细节

## 2026-05-26 实测总结

### 图片类型识别

微信文章 HTML 中有两类图片：

| 类型 | 特征 | 处理 |
|------|------|------|
| 正文图片 | `mmbiz.qpic.cn` 域，含 `data-croporisrc`/`data-src` | 下载并替换 |
| Emoji 表情包 | `res.wx.qq.com` 域，`imgIndex` 属性 | 移除（`img.decompose()`） |
| SVG 占位图 | `data:image/svg+xml`，1×1px 透明图 | 替换为本地图片路径 |

**关键区分方式**：
- `mmbiz.qpic.cn` + `imgIndex` 在同一个 img 标签 → 这是正文大图的懒加载占位符（需本地化）
- `mmbiz.qpic.cn` + 无 `imgIndex` → 高清图（需本地化）
- `res.wx.qq.com` → 微信表情包，直接移除

### 属性优先级

微信文章 HTML 中图片 URL 出现在多个属性，优先级（从高到低）：
1. `data-croporisrc` — 裁剪后原图（最新格式）
2. `data-src` — 懒加载完整图
3. `src` — 立即加载图

正确做法：取优先级最高的那个作为 URL key，其余属性在 `localize_images()` 中一起替换。

### URL 编码问题

微信返回的 HTML 中，同一个 URL 可能同时出现 `&` 和 `&amp;` 编码：
```
data-croporisrc="https://mmbiz.qpic.cn/...?wx_fmt=png&from=appmsg"
data-croporisrc="https://mmbiz.qpic.cn/...?wx_fmt=png&amp;from=appmsg"
```
两个都必须替换，否则 HTML 中残留原始引用。`localize_images()` 同时处理 `url` 和 `url.replace("&", "&amp;")`。

### 图片扩展名判断

从 URL 中提取（优先级）：
1. `wx_fmt=<ext>` 参数 — 最可靠（PNG/JPEG/GIF/WEBP）
2. URL 尾部扩展名 `.jpg`/`.png` 等

```python
ext_m = re.search(r'wx_fmt=(\w+)', url)
if not ext_m:
    ext_m = re.search(r'\.(\w{3,4})(?:\?|&|$)', url)
ext = (ext_m.group(1) if ext_m else "jpg").lower()
```

### 微信图片 Referer

所有图片请求必须带：
```
Referer: https://mp.weixin.qq.com/
```
不带会 403（微信图片直链验证来源）。

### 替换策略：字符串替换 vs BeautifulSoup

实测结论：**字符串替换优于 BeautifulSoup**，原因：
- BeautifulSoup 会规范化 HTML（破坏微信特殊属性如 `data-aistatus`）
- 字符串替换精确控制每个属性的替换位置
- `localize_images()` 对每个 URL 替换所有属性（含 `&amp;` 版本），最后清除 emoji

### 验证清单

本地化后的 HTML 验证：
```python
assert saved.count('mmbiz.qpic.cn') == 0, "仍有远程图片"
assert saved.count('res.wx.qq.com') == 0, "仍有 emoji"
all_imgs = re.findall(r'<img[^>]+src="([^"]+)"', saved)
for src in all_imgs:
    assert src.startswith('images/'), f"未本地化: {src}"
```

### 已知问题

- `imgIndex` 是正则匹配而非显式判断：所有含 `imgIndex` 的 mmbiz 图片都是懒加载占位图
- emoji 表情包（res.wx.qq.com）直接移除，不下载（用户通常不需要表情包）
- 图片下载并发数 5（实测稳定），超过 5 可能触发限流