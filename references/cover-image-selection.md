# 封面图选取规则（2026-05-27 修复）

## 事故复盘

电网热点稿封面误用新智元《壮丽人性》教皇图。

**根因**：
1. 热点稿脚本中 **hardcode** 了新智元文章的 mmbiz URL 作为封面
2. `run_pipeline` 用 `sorted(img_dir.glob("*"))[0]` 从**旧 img 目录**取第一张图
3. 热点合稿 `content_html` 无 `<img>`，未传入 `source_htmls` 作封面来源

## 正确逻辑

```python
from wechat_auto_workflow import resolve_cover, draft_publish

# 单篇转载：封面来自该文 HTML
cover_path, cover_url = resolve_cover(
    html_content=raw_html,
    work_dir=output_dir / "_cover",
)

# 热点合稿：正文可能无图，从来源原文 HTML 提取
cover_path, cover_url = resolve_cover(
    html_content=composed_html,
    source_htmls=[html_guojia, html_bao, html_shanghai],
    work_dir=output_dir / "_cover",
)
```

## 装饰图过滤

以下图片**不会**被选为封面（`_cover_score` 返回 -1）：
- 宽度 &lt; 150px（如新智元 85px 标题条）
- `data-ratio` &lt; 0.18（细长分隔线）
- `data-ratio` &gt; 3.0（极端长条）

## 禁止事项

- ❌ 硬编码任何 mmbiz URL
- ❌ 复用 `data/newzhiyuan_latest_images/` 等历史目录
- ❌ 多个 pipeline 任务共用同一 `img_dir` 而不清理

## work_dir 隔离

每次 `resolve_cover` 会先清空 `work_dir`，文件名带 `cover_{md5}.jpg`，与正文 `images/` 目录分离。
