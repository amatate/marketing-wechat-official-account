from lib.builder import build_draft_pending, build_roundup_html

SAMPLE_SOURCES = [
    {"name": "A", "title": "标题A", "url": "http://a", "digest": "摘要A", "highlight": "摘要A"},
    {"name": "B", "title": "标题B", "url": "http://b", "digest": "摘要B", "highlight": "摘要B"},
]


def test_build_roundup_contains_all_sources():
    html = build_roundup_html(SAMPLE_SOURCES, "汇总导语")
    assert "标题A" in html and "标题B" in html
    assert "http://a" in html and "摘要A" in html


def test_build_draft_pending_title_date():
    meta = build_draft_pending(SAMPLE_SOURCES, "output/digest.html")
    assert meta["title"].startswith("公众号精选｜") or "精选｜" in meta["title"]
    assert meta["html_path"] == "output/digest.html"
    assert len(meta["sources"]) == 2
