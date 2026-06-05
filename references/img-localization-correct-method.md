# 微信公众号图片本地化：正确方法

## 核心原则

**`imgIndex` 是唯一稳定锚点。文件名必须直接由 `imgIndex` 计算，不能依赖 HTML 遍历顺序。**

```
imgIndex=N → 本地文件名 img_{N+1:03d}.{ext}
```

示例：
- `imgIndex=0` → `img_001.jpg`
- `imgIndex=11` → `img_012.jpg`（不是 `img_009.jpg`）
- `imgIndex=14` → `img_015.jpg`（不是 `img_012.jpg`）

## 两套序号体系区分

微信文章 HTML 中存在**两套独立的序号体系**，绝不能混淆：

| 字段 | 来源 | 范围 | 用途 |
|------|------|------|------|
| `#imgIndex=N` | img 标签 src 属性 URL 参数 | 0-17（跳过 emoji 8/9/10 后实际 15 个） | **唯一稳定锚点** |
| HTML 遍历顺序 | 遍历 `<img>` 标签 | 0-17（18 个，含 3 个 emoji） | **仅用于判断有没有 img** |

**关键**：`#imgIndex` 出现在 img 标签的 `src` 属性 URL 中（格式：`?wx_fmt=...#imgIndex=11`），而不在 img 标签开始处。

## 分类逻辑

```python
for img_tag in re.findall(r'<img[^>]+>', html):
    src = re.search(r'\bsrc="([^"]+)"', img_tag).group(1)

    # 1. Emoji（不下载，替换为 Unicode）
    if 'res.wx.qq.com' in src:
        kind = 'emoji'
        skip_download()
        replace_in_html('🐕')

    # 2. SVG placeholder（可能是真实图片）
    elif 'data:image/svg' in src:
        croporisrc = re.search(r'data-croporisrc="([^"]+)"', img_tag)
        if croporisrc and 'mmbiz' in croporisrc.group(1):
            kind = 'real_via_svg'  # 下载 croporisrc 的 URL
        else:
            kind = 'placeholder'    # 移除该 img 标签

    # 3. 真实图片（直接下载）
    else:
        kind = 'real'
        url = src  # 或用 data-croporisrc 的高清版本
        download(url)
```

## 从 content.html 提取映射的正确方法

`content.html` 中的 img 标签是原始微信数据源，包含完整的 `data-index` 和 `imgIndex` 信息。

```python
from bs4 import BeautifulSoup
import re, json

def extract_img_mapping(content_html: str, downloaded_dir: Path) -> dict:
    """
    从 content.html 提取 img 标签，建立 imgIndex → 本地文件的映射。
    
    返回: {imgIndex: "img_XXX.jpg", ...}
    """
    soup = BeautifulSoup(content_html, 'html.parser')
    mapping = {}

    for img in soup.find_all('img'):
        img_str = str(img)

        # 提取 imgIndex（稳定锚点）
        idx_m = re.search(r'#imgIndex=(\d+)', img_str)
        if not idx_m:
            continue
        img_idx = int(idx_m.group(1))

        src = img.get('src', '')

        # Emoji：不参与文件映射
        if 'res.wx.qq.com' in src:
            continue

        # SVG placeholder
        if 'data:image/svg' in src:
            croporisrc = img.get('data-croporisrc', '')
            if 'mmbiz' in croporisrc:
                src = croporisrc  # 用高清裁剪 URL
            else:
                continue  # 无 mmbiz 的 placeholder 跳过

        if not src or 'mmbiz' not in src:
            continue

        ext = 'jpg'
        if 'wx_fmt=png' in src or 'mmbiz_png' in src:
            ext = 'png'
        elif 'mmbiz_jpeg' in src:
            ext = 'jpg'

        local_file = f"img_{img_idx+1:03d}.{ext}"
        mapping[img_idx] = local_file

    return mapping
```

## 生成可编辑 HTML

```python
def generate_editable_html(content_html: str, mapping: dict, output_path: Path):
    """
    用 imgIndex 映射将 content.html 中的 mmbiz 图片替换为本地文件。
    mapping: {imgIndex: "img_XXX.jpg", ...}
    """
    soup = BeautifulSoup(content_html, 'html.parser')
    replaced = 0

    for img in soup.find_all('img'):
        img_str = str(img)

        idx_m = re.search(r'#imgIndex=(\d+)', img_str)
        if not idx_m:
            continue
        img_idx = int(idx_m.group(1))

        src = img.get('src', '')

        # Emoji
        if 'res.wx.qq.com' in src:
            emoji_char = {'8': '🎯', '9': '✨', '10': '🔮'}.get(str(img_idx), '✅')
            new_tag = soup.new_string(emoji_char)
            img.insert_after(new_tag)
            img.decompose()
            replaced += 1
            continue

        # 真实图片：替换所有属性中的 mmbiz URL
        if img_idx in mapping:
            local = f"images/{mapping[img_idx]}"
            for attr in ['src', 'data-src', 'data-croporisrc', 'data-original']:
                val = img.get(attr, '')
                if 'mmbiz' in val or val.startswith('data:'):
                    img[attr] = local
            replaced += 1

    output_path.write_text(str(soup), encoding='utf-8')
    return replaced
```

## 验证方法

```python
# 验证：检查可编辑 HTML 中是否还有 mmbiz 残留
def verify_no_mmbiz(html_path: Path) -> list:
    content = html_path.read_text()
    return re.findall(r'mmbiz[^\s"\'<>]*', content)

# 验证：检查每个 imgIndex 映射是否正确
def verify_mapping(html_path: Path, mapping: dict) -> bool:
    soup = BeautifulSoup(html_path.read_text(), 'html.parser')
    errors = []
    for img in soup.find_all('img'):
        idx_m = re.search(r'#imgIndex=(\d+)', str(img))
        if not idx_m:
            continue
        img_idx = int(idx_m.group(1))
        if img_idx in mapping:
            src = img.get('src', '')
            expected = f"images/{mapping[img_idx]}"
            if src != expected:
                errors.append(f"imgIndex={img_idx}: expected {expected}, got {src}")
    return len(errors) == 0, errors
```

## 常见错误总结

| 错误 | 原因 | 结果 |
|------|------|------|
| `imgIndex=14` 指向 `img_012.jpg` | 用文件遍历顺序编号，跳过 emoji 后序号跳空 | 图片错位 |
| emoji 图片被下载 | `res.wx.qq.com` 没判断直接下载 | 文件名混乱，序号全错 |
| SVG placeholder 被跳过 | 看到 `data:image/svg` 就跳过 | 真实高清图片丢失 |
| `data-index` 作为锚点 | `data-index` 从 3 开始，与 imgIndex 不同 | 映射错位 |