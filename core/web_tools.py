from __future__ import annotations

import base64
import html
import json
import os
import re
import ssl
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

WEB_TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "搜索互联网获取最新或模型不确定的信息（新闻、事实、人物、事件等）。"
                "返回若干条标题、摘要和链接。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "搜索关键词，尽量具体",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": (
                "查询指定城市当前天气和今明两天的预报"
                "（温度、体感、天气、湿度、风速、降水概率）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "城市名，例如上海",
                    }
                },
                "required": ["city"],
            },
        },
    },
]

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
)

WEATHER_CODES = {
    0: "晴",
    1: "晴间多云",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "雾凇",
    51: "小毛毛雨",
    53: "毛毛雨",
    55: "大毛毛雨",
    56: "冻毛毛雨",
    57: "强冻毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "强冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "小阵雨",
    81: "阵雨",
    82: "强阵雨",
    85: "小阵雪",
    86: "大阵雪",
    95: "雷雨",
    96: "雷雨伴冰雹",
    99: "强雷雨伴冰雹",
}


class WebToolError(RuntimeError):
    pass


@dataclass(frozen=True)
class WebSearchResult:
    title: str
    url: str
    snippet: str


def _strip_tags(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", text)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _unwrap_bing_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if "bing.com" not in parsed.netloc or not parsed.path.startswith("/ck/"):
        return url
    params = urllib.parse.parse_qs(parsed.query)
    encoded = params.get("u", [""])[0]
    if encoded.startswith("a1"):
        encoded = encoded[2:]
    if not encoded:
        return url
    padding = "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode(
            encoded + padding
        ).decode("utf-8", "replace")
    except Exception:
        return url


def parse_bing_html(
    html_text: str, max_results: int = 5
) -> list[WebSearchResult]:
    results: list[WebSearchResult] = []
    blocks = re.findall(
        r'<li[^>]*class="[^"]*b_algo[^"]*"[^>]*>.*?</li>',
        html_text,
        flags=re.S,
    )
    for block in blocks:
        heading = re.search(r"<h2[^>]*>(.*?)</h2>", block, flags=re.S)
        if heading is None:
            continue
        link = re.search(
            r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            heading.group(1),
            flags=re.S,
        )
        if link is None:
            continue
        url = _unwrap_bing_url(html.unescape(link.group(1)))
        title = _strip_tags(link.group(2))
        if not title or not url:
            continue

        snippet = ""
        paragraph = re.search(r"<p[^>]*>(.*?)</p>", block, flags=re.S)
        if paragraph is not None:
            snippet = _strip_tags(paragraph.group(1))
        if not snippet:
            caption = re.search(
                r'class="b_caption[^"]*"[^>]*>(.*?)</div>',
                block,
                flags=re.S,
            )
            if caption is not None:
                snippet = _strip_tags(caption.group(1))
        snippet = re.sub(r"\s*阅读更多\s*$", "", snippet).strip()
        results.append(WebSearchResult(title, url, snippet))
        if len(results) >= max_results:
            break
    return results


def _ssl_context() -> ssl.SSLContext:
    for path in (
        "/etc/ssl/cert.pem",
        "/opt/homebrew/etc/openssl@3/cert.pem",
    ):
        if os.path.exists(path):
            try:
                return ssl.create_default_context(cafile=path)
            except Exception:
                pass
    return ssl.create_default_context()


def _default_fetch(url: str, timeout: float) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(
            request, timeout=timeout, context=_ssl_context()
        ) as response:
            raw = response.read(2_000_000)
            charset = response.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, errors="replace")
    except Exception as exc:  # noqa: BLE001 - report as WebToolError
        raise WebToolError(f"请求失败：{exc}") from exc


def search_web(
    query: str,
    max_results: int = 5,
    timeout: float = 8.0,
    fetch: Callable[[str, float], str] | None = None,
) -> list[WebSearchResult]:
    query = query.strip()
    if not query:
        return []
    params = urllib.parse.urlencode(
        {"q": query, "setlang": "zh-Hans", "cc": "cn"}
    )
    url = f"https://cn.bing.com/search?{params}"
    text = (fetch or _default_fetch)(url, timeout)
    return parse_bing_html(text, max_results=max_results)


def _weather_description(code: Any) -> str:
    try:
        return WEATHER_CODES.get(int(code), f"天气代码 {code}")
    except (TypeError, ValueError):
        return "未知天气"


def _format_weather(city: str, data: dict[str, Any]) -> str:
    current = data.get("current") or {}
    daily = data.get("daily") or {}
    lines = [f"{city}当前天气（{str(current.get('time', '')).replace('T', ' ')}）："]
    if current:
        temp = current.get("temperature_2m")
        feels = current.get("apparent_temperature")
        humidity = current.get("relative_humidity_2m")
        wind = current.get("wind_speed_10m")
        desc = _weather_description(current.get("weather_code"))
        lines.append(
            f"- {desc}，{temp}°C（体感 {feels}°C），"
            f"湿度 {humidity}%，风速 {wind} km/h"
        )
    dates = daily.get("time") or []
    max_temps = daily.get("temperature_2m_max") or []
    min_temps = daily.get("temperature_2m_min") or []
    precip = daily.get("precipitation_probability_max") or []
    codes = daily.get("weather_code") or []
    for index, label in enumerate(("今天", "明天")):
        if index >= len(dates):
            break
        hi = max_temps[index] if index < len(max_temps) else "?"
        lo = min_temps[index] if index < len(min_temps) else "?"
        chance = precip[index] if index < len(precip) else "?"
        desc = (
            _weather_description(codes[index])
            if index < len(codes)
            else "?"
        )
        lines.append(
            f"- {label}（{dates[index]}）：{desc}，"
            f"{lo}~{hi}°C，降水概率 {chance}%"
        )
    lines.append("数据来源：Open-Meteo。")
    return "\n".join(lines)


def get_weather_text(
    city: str,
    timeout: float = 8.0,
    fetch: Callable[[str, float], str] | None = None,
) -> str:
    city = city.strip()
    if not city:
        return "请提供城市名。"
    fetch_fn = fetch or _default_fetch
    geo_params = urllib.parse.urlencode(
        {"name": city, "count": 1, "language": "zh", "format": "json"}
    )
    geo_raw = fetch_fn(
        f"https://geocoding-api.open-meteo.com/v1/search?{geo_params}",
        timeout,
    )
    try:
        geo = json.loads(geo_raw)
    except json.JSONDecodeError as exc:
        raise WebToolError("地理编码返回无效 JSON") from exc
    results = geo.get("results") or []
    if not results:
        return f"未找到城市：{city}。"
    place = results[0]
    latitude = place.get("latitude")
    longitude = place.get("longitude")
    display = str(place.get("name") or city)
    admin = str(place.get("admin1") or "").strip()
    if admin and admin != display:
        display = f"{display}（{admin}）"

    forecast_params = urllib.parse.urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "current": (
                "temperature_2m,relative_humidity_2m,"
                "apparent_temperature,weather_code,wind_speed_10m"
            ),
            "daily": (
                "temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max,weather_code"
            ),
            "timezone": "Asia/Shanghai",
            "forecast_days": 2,
        }
    )
    forecast_raw = fetch_fn(
        f"https://api.open-meteo.com/v1/forecast?{forecast_params}",
        timeout,
    )
    try:
        forecast = json.loads(forecast_raw)
    except json.JSONDecodeError as exc:
        raise WebToolError("天气接口返回无效 JSON") from exc
    return _format_weather(display, forecast)


class WebToolbox:
    def __init__(
        self,
        max_results: int = 5,
        timeout: float = 8.0,
        logger=None,
        fetch: Callable[[str, float], str] | None = None,
    ) -> None:
        self._max_results = max(1, max_results)
        self._timeout = max(1.0, timeout)
        self._logger = logger
        self._fetch = fetch

    def web_search(self, query: str) -> str:
        try:
            results = search_web(
                query,
                max_results=self._max_results,
                timeout=self._timeout,
                fetch=self._fetch,
            )
        except Exception as exc:  # noqa: BLE001 - tool errors go back to model
            if self._logger is not None:
                self._logger.warning("web_search failed: %s", exc)
            return f"搜索失败：{exc}"
        if not results:
            return "没有搜索到相关结果。"
        lines = [f"搜索：{query}"]
        for index, result in enumerate(results, start=1):
            lines.append(
                f"{index}. {result.title}\n{result.url}\n{result.snippet}"
            )
        return "\n".join(lines)

    def get_weather(self, city: str) -> str:
        try:
            return get_weather_text(
                city, timeout=self._timeout, fetch=self._fetch
            )
        except Exception as exc:  # noqa: BLE001 - tool errors go back to model
            if self._logger is not None:
                self._logger.warning("get_weather failed: %s", exc)
            return f"天气查询失败：{exc}"

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        if name == "web_search":
            return self.web_search(str(arguments.get("query", "")))
        if name == "get_weather":
            return self.get_weather(str(arguments.get("city", "")))
        return f"未知工具：{name}"
