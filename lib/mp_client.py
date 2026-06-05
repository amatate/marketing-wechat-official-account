"""微信公众平台 API 客户端：httpx 优先，CDP 回退。"""

from __future__ import annotations

import json
import urllib.parse
import httpx

from lib.cdp import cdp_get_json, get_mp_tab_ws
from lib.guides import LOGIN_GUIDE


def cookies_to_httpx(cookies: list[dict]) -> httpx.Cookies:
    jar = httpx.Cookies()
    for c in cookies:
        jar.set(
            c.get("name", ""),
            c.get("value", ""),
            domain=c.get("domain") or "mp.weixin.qq.com",
            path=c.get("path") or "/",
        )
    return jar


def parse_mp_json(raw: str) -> dict:
    return json.loads(raw)


def should_fallback_cdp(raw: str, parsed: dict | None) -> bool:
    if not raw or not raw.strip():
        return True
    if parsed is None:
        return True
    ret = parsed.get("base_resp", {}).get("ret")
    # 200003 invalid session：httpx cookie 过期或与浏览器不同步，须回退 CDP XHR
    if ret in (200003, 200040, -1):
        return True
    return False


class MpClient:
    def __init__(self, session: dict, *, cdp_only: bool = False):
        self.token = str(session.get("token") or "")
        raw_cookies = session.get("cookies") or []
        self._cookies = cookies_to_httpx(raw_cookies)
        # 微信 API 须浏览器 XHR 上下文；有 CDP 时默认不走 httpx（见 wechat-cdp-extraction.md）
        self._use_httpx = bool(raw_cookies) and not cdp_only
        self._ws_url = session.get("ws_url") or ""

    def _mp_params(self, params: dict) -> dict:
        return {**params, "token": self.token, "lang": "zh_CN", "f": "json", "ajax": "1"}

    def _httpx_get(self, path: str, params: dict) -> tuple[str, dict | None]:
        params = self._mp_params(params)
        url = f"https://mp.weixin.qq.com{path}"
        try:
            with httpx.Client(cookies=self._cookies, timeout=30, follow_redirects=True) as client:
                r = client.get(url, params=params)
                raw = r.text
        except httpx.HTTPError:
            return "", None
        try:
            return raw, json.loads(raw)
        except json.JSONDecodeError:
            return raw, None

    def get(self, path: str, params: dict | None = None) -> dict:
        params = params or {}
        # 微信 API session 校验严格，无 cookie 时直接用 CDP XHR（见 references/wechat-cdp-extraction.md）
        if self._use_httpx:
            raw, parsed = self._httpx_get(path, params)
            if not should_fallback_cdp(raw, parsed):
                return parsed  # type: ignore[return-value]

        ws_url = self._ws_url or get_mp_tab_ws()
        raw2, parsed2 = cdp_get_json(ws_url, path, self._mp_params(params))
        if should_fallback_cdp(raw2, parsed2):
            raise RuntimeError(LOGIN_GUIDE)
        return parsed2  # type: ignore[return-value]

    def search_biz(self, query: str) -> dict:
        data = self.get("/cgi-bin/searchbiz", {
            "action": "search_biz",
            "begin": "0",
            "count": "5",
            "session_token": self.token,
            "query": query,
        })
        if data.get("base_resp", {}).get("ret") != 0 or not data.get("list"):
            raise RuntimeError(f"未找到公众号: {query} → {data.get('base_resp')}")
        for item in data["list"]:
            if query in item.get("nickname", "") or query in item.get("alias", ""):
                return item
        return data["list"][0]

    def list_ex(self, fakeid: str, count: int = 8) -> list:
        data = self.get("/cgi-bin/appmsg", {
            "action": "list_ex",
            "begin": "0",
            "count": str(count),
            "fakeid": fakeid,
            "type": "9",
        })
        if data.get("base_resp", {}).get("ret") != 0:
            return []
        return data.get("app_msg_list", [])
