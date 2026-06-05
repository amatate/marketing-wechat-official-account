from datetime import datetime, timezone, timedelta

from lib.fetcher import articles_on_latest_day

_CN = timezone(timedelta(hours=8))


def test_articles_on_latest_day_returns_all_same_day():
    morning = int(datetime(2026, 6, 5, 10, 0, tzinfo=_CN).timestamp())
    afternoon = int(datetime(2026, 6, 5, 16, 0, tzinfo=_CN).timestamp())
    yesterday = int(datetime(2026, 6, 4, 10, 0, tzinfo=_CN).timestamp())
    ranked = [
        {"title": "stats", "update_time": afternoon},
        {"title": "article", "update_time": morning},
        {"title": "old", "update_time": yesterday},
    ]
    got = articles_on_latest_day(ranked)
    assert len(got) == 2
    assert got[0]["title"] == "stats"
    assert got[1]["title"] == "article"


def test_articles_on_latest_day_keeps_stats_push():
    ts = int(datetime(2026, 6, 5, 12, 0, tzinfo=_CN).timestamp())
    ranked = [{"title": "Kimi Work：「赛博禅心，共发稿 887 篇」", "update_time": ts}]
    got = articles_on_latest_day(ranked)
    assert len(got) == 1
    assert "Kimi Work" in got[0]["title"]
