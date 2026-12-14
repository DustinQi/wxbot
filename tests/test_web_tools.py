from __future__ import annotations

import json

from core.web_tools import (
    WebToolbox,
    get_weather_text,
    parse_bing_html,
    search_web,
)

BING_HTML = """
<html><body><ol id="b_results">
<li class="b_algo" data-id="1">
  <h2><a href="https://example.com/weather">上海天气预报</a></h2>
  <div class="b_caption"><p>上海今天晴，20度。 阅读更多</p></div>
</li>
<li class="b_algo" data-id="2">
  <h2><a href="https://www.bing.com/ck/a?u=a1aHR0cHM6Ly9leGFtcGxlLmNvbS9i">第二条结果</a></h2>
  <p>摘要二</p>
</li>
</ol></body></html>
"""

GEO_JSON = json.dumps(
    {
        "results": [
            {
                "name": "上海",
                "latitude": 31.22,
                "longitude": 121.46,
                "admin1": "上海市",
            }
        ]
    },
    ensure_ascii=False,
)

FORECAST_JSON = json.dumps(
    {
        "current": {
            "time": "2026-12-14T22:30",
            "temperature_2m": 4.5,
            "relative_humidity_2m": 79,
            "apparent_temperature": 0.9,
            "weather_code": 3,
            "wind_speed_10m": 11.1,
        },
        "daily": {
            "time": ["2026-12-14", "2026-12-15"],
            "temperature_2m_max": [9.6, 6.9],
            "temperature_2m_min": [4.4, 3.0],
            "precipitation_probability_max": [100, 8],
            "weather_code": [51, 3],
        },
    },
    ensure_ascii=False,
)


def fake_fetch(url, timeout):
    if "geocoding-api" in url:
        return GEO_JSON
    if "api.open-meteo.com" in url:
        return FORECAST_JSON
    return BING_HTML


def test_parse_bing_html_extracts_results():
    results = parse_bing_html(BING_HTML, max_results=5)
    assert len(results) == 2
    assert results[0].title == "上海天气预报"
    assert results[0].url == "https://example.com/weather"
    assert results[0].snippet == "上海今天晴，20度。"
    assert results[1].url == "https://example.com/b"
    assert results[1].snippet == "摘要二"


def test_search_web_builds_bing_url():
    seen = []

    def fetch(url, timeout):
        seen.append(url)
        return BING_HTML

    results = search_web("上海 天气", max_results=1, fetch=fetch)
    assert len(results) == 1
    assert seen and "cn.bing.com/search" in seen[0]
    assert "setlang=zh-Hans" in seen[0]


def test_get_weather_text_formats_current_and_forecast():
    text = get_weather_text("上海", fetch=fake_fetch)
    assert "上海" in text
    assert "4.5°C" in text
    assert "阴" in text
    assert "毛毛雨" in text
    assert "明天" in text
    assert "Open-Meteo" in text


def test_get_weather_text_unknown_city():
    def fetch(url, timeout):
        return json.dumps({"results": []})

    assert "未找到城市" in get_weather_text("不存在市", fetch=fetch)


def test_toolbox_execute_dispatches_and_handles_errors():
    toolbox = WebToolbox(fetch=fake_fetch)
    weather = toolbox.execute("get_weather", {"city": "上海"})
    assert "4.5°C" in weather
    search = toolbox.execute("web_search", {"query": "上海天气"})
    assert "上海天气预报" in search
    assert "未知工具" in toolbox.execute("unknown", {})

    def failing(url, timeout):
        raise RuntimeError("network down")

    failing_toolbox = WebToolbox(fetch=failing)
    assert "搜索失败" in failing_toolbox.execute(
        "web_search", {"query": "x"}
    )
    assert "天气查询失败" in failing_toolbox.execute(
        "get_weather", {"city": "上海"}
    )
