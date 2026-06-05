# 图片本地化：URL Hash 方案（2026-05-27 实测）

## 核心问题

旧方案用 `imgIndex` 作为文件名锚点，但**实测新智元文章所有 img 的 imgIndex 都是 -1**：
```
imgIndex=-1 出现 45 次 ← class 里根本没有 #imgIndex=N
```

微信文章 HTML 结构有两种：
- **赛博禅心型**：`class="... #imgIndex=0 ..."`（imgIndex 在 class 里）
- **新智元型**：URL 末尾 `#imgIndex=0`（在 URL hash 里，且 data-src 里的 URL 本身就有 #imgIndex 参数）
- **新智元（重新抓取后）**：imgIndex 全是 -1，class 里也没有

## 新方案：URL Hash 映射

```
HTML img 标签（原始 rawUrl，含 &amp; 实体编码）
       ↓ html.unescape() 解码
rawUrl 完整值（含 query string + #imgIndex fragment）
       ↓ split('?')[0] 取 urlKey
urlKey = "https://mmbiz.qpic.cn/mmbiz_jpg/.../abc.jpg"
       ↓ md5(urlKey) 取 hash 前 12 位
fname = "104a9bf08cce.jpg"
       ↓ 下载到本地
本地文件：104a9bf08cce.jpg
```

### 关键代码

```python
import hashlib, html

def build_url_to_fname(entries):
    """从 CDP 提取的 img 列表，建立 rawUrl → 本地文件名映射"""
    url_key_to_fname = {}
    for e in entries:
        raw_url = e["rawUrl"]
        if raw_url.startswith("data:") or not raw_url or e.get("isEmoji"):
            continue
        # 去掉 query string 作为 urlKey（去除变换参数）
        url_key = raw_url.split("?")[0]
        if url_key in url_key_to_fname:
            continue  # 重复 URL → 同一文件
        fname = hashlib.md5(url_key.encode()).hexdigest()[:12] + ".jpg"
        url_key_to_fname[url_key] = fname
    return url_key_to_fname

# rawUrl（HTML 中带 &amp;）→ 本地文件名的映射
def replace_imgs_in_html(html_str, url_to_local):
    """HTML 中的 img 标签 src 替换成本地文件名"""
    def replacer(m):
        img_tag = m.group(0)
        # 提取 raw URL（支持 HTML 实体解码后匹配）
        for attr in ['data-croporisrc', 'data-src', 'src']:
            raw = re.search(f'{attr}="([^"]*)"', img_tag)
            if not raw:
                continue
            decoded = html.unescape(raw.group(1))
            local = url_to_local.get(decoded, "")
            if local:
                # 替换 src（HTML 中所有 mmbiz URL → 本地文件名）
                img_tag = re.sub(r'\bsrc="[^"]*"', f'src="{local}"', img_tag)
                # 清理微信懒加载属性
                for attr2 in ['data-croporisrc', 'data-src', 'loading']:
                    img_tag = re.sub(rf'\s{attr2}="[^"]*"', '', img_tag)
                break
        return img_tag
    return re.sub(r'<img[^>]+>', replacer, html_str)
```

### 重复 URL 处理

微信文章中**同一张图片出现多次**（不同尺寸或占位符），`urlKey` 相同，映射到同一文件，后出现者覆盖先出现者的 img 标签内容：

```python
# urlKey 重复检测：同 URL 多处出现 → 同一本地文件
if url_key in url_key_to_fname:
    url_to_fname[raw_url] = url_key_to_fname[url_key]  # 复用已有文件名
else:
    url_key_to_fname[url_key] = fname
    url_to_fname[raw_url] = fname
```

## 失败案例与纠正

| 错误方法 | 问题 | 正确方法 |
|---------|------|---------|
| 按 HTML 遍历顺序编号 | emoji 跳过导致序号跳空 | md5(urlKey) hash 自动处理重复 |
| 用 `imgIndex` 直接映射 | 新智元 imgIndex 全是 -1 | urlKey hash 更通用 |
| 精确匹配 rawUrl | HTML 里 `&amp;` 无法匹配 `&` | `html.unescape()` 解码后查表 |
| 用 URL path 最后一段 | 大量同名 `640` 冲突 | md5(urlKey) 保证唯一性 |

## 完整流程

```
CDP Runtime.evaluate → js_content.innerHTML
       ↓
BeautifulSoup 提取所有 <img> 标签
       ↓
entries = [{rawUrl, isEmoji, urlKey}, ...]
       ↓
urlKey_to_fname = {urlKey: md5_hash + ".jpg"}
       ↓ 并发下载（ThreadPoolExecutor, max_workers=8）
       ↓
保存映射表（JSON）: rawUrl → 本地文件名
       ↓
html.unescape() 解码 + 查表替换 img src
       ↓
生成可编辑 HTML（0 个 mmbiz 残留）
```

## 实测数据（新智元文章，45张图）

- 非 emoji 图片：45 张（全部有 mmbiz URL）
- md5 hash 唯一命名：45 个文件，0 重复
- HTML 生成后 mmbiz URL 残留：**0 个** ✓
- 下载耗时：~13 秒（并发 8 线程）