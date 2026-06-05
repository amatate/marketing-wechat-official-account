import urllib.parse

from lib.mp_client import cookies_to_httpx, parse_mp_json, should_fallback_cdp


def test_cookies_to_httpx():
    raw = [{"name": "a", "value": "1", "domain": ".weixin.qq.com", "path": "/"}]
    jar = cookies_to_httpx(raw)
    assert jar.get("a") == "1"


def test_should_fallback_cdp_empty():
    assert should_fallback_cdp("", {}) is True


def test_should_fallback_cdp_csrf():
    assert should_fallback_cdp('{"base_resp":{"ret":200040}}', {"base_resp": {"ret": 200040}}) is True


def test_should_fallback_cdp_invalid_session():
    assert should_fallback_cdp(
        '{"base_resp":{"ret":200003,"err_msg":"invalid session"}}',
        {"base_resp": {"ret": 200003, "err_msg": "invalid session"}},
    ) is True


def test_parse_mp_json_ok():
    data = parse_mp_json('{"base_resp":{"ret":0},"list":[]}')
    assert data["base_resp"]["ret"] == 0


def test_search_biz_query_not_double_encoded():
    from lib.mp_client import MpClient
    from lib.cdp import cdp_get_json

    captured: list[dict] = []

    def fake_cdp(ws, path, params):
        captured.append(params)
        return '{"base_resp":{"ret":0},"list":[{"nickname":"AI寒武纪","fakeid":"x"}]}', {"base_resp": {"ret": 0}, "list": [{"nickname": "AI寒武纪", "fakeid": "x"}]}

    import lib.mp_client as mc

    orig = mc.cdp_get_json
    mc.cdp_get_json = fake_cdp
    try:
        client = MpClient({"token": "99", "cookies": []}, cdp_only=True)
        client.search_biz("AI寒武纪")
        assert captured[0]["query"] == "AI寒武纪"
        assert "%25" not in urllib.parse.urlencode(captured[0])
    finally:
        mc.cdp_get_json = orig


def test_mp_client_mp_params_includes_token():
    from lib.mp_client import MpClient

    client = MpClient({"token": "12345", "cookies": []}, cdp_only=True)
    params = client._mp_params({"action": "search_biz"})
    assert params["token"] == "12345"
    assert params["ajax"] == "1"
