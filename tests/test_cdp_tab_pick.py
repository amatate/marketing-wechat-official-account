import re

from lib.cdp import get_mp_tab


def test_get_mp_tab_prefers_token_url(monkeypatch):
    tabs = [
        {"url": "https://mp.weixin.qq.com/", "webSocketDebuggerUrl": "ws://a"},
        {
            "url": "https://mp.weixin.qq.com/cgi-bin/home?token=123456&lang=zh_CN",
            "webSocketDebuggerUrl": "ws://b",
        },
    ]
    monkeypatch.setattr("lib.cdp.check_cdp_available", lambda: None)
    monkeypatch.setattr("lib.cdp._cdp_tabs", lambda: tabs)
    tab = get_mp_tab()
    assert "token=123456" in tab["url"]
    assert tab["webSocketDebuggerUrl"] == "ws://b"


def test_get_mp_tab_require_mp_raises(monkeypatch):
    monkeypatch.setattr("lib.cdp.check_cdp_available", lambda: None)
    monkeypatch.setattr(
        "lib.cdp._cdp_tabs",
        lambda: [{"url": "about:blank", "webSocketDebuggerUrl": "ws://x"}],
    )
    try:
        get_mp_tab(require_mp=True)
        assert False, "expected RuntimeError"
    except RuntimeError as e:
        assert "mp.weixin.qq.com" in str(e)
