from __future__ import annotations

import json

import pytest

from core.web_tools import (
    WEB_TOOL_SCHEMAS,
    WebSearchResult,
    WebToolbox,
    WebToolError,
    _anysearch_http_error_message,
    filter_relevant_results,
    get_weather_text,
    parse_anysearch_response,
    parse_bing_html,
    search_anysearch,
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
    toolbox = WebToolbox(fetch=fake_fetch, provider="bing")
    weather = toolbox.execute("get_weather", {"city": "上海"})
    assert "4.5°C" in weather
    search = toolbox.execute("web_search", {"query": "上海天气"})
    assert "上海天气预报" in search
    assert "未知工具" in toolbox.execute("unknown", {})

    def failing(url, timeout):
        raise RuntimeError("network down")

    failing_toolbox = WebToolbox(fetch=failing, provider="bing")
    assert "搜索失败" in failing_toolbox.execute(
        "web_search", {"query": "x"}
    )
    assert "天气查询失败" in failing_toolbox.execute(
        "get_weather", {"city": "上海"}
    )


ANYSEARCH_JSON = json.dumps(
    {
        "code": 0,
        "message": "success",
        "request_id": "req-1",
        "data": {
            "results": [
                {
                    "title": "上海马陆房价走势2026年",
                    "url": "https://example.com/fangjia",
                    "snippet": "马陆 62921元/㎡",
                    "content": "更长的正文内容",
                    "published_at": "2026-12-20T00:00:00Z",
                },
                {
                    "title": "只有正文的结果",
                    "url": "https://example.com/content-only",
                    "content": "  来自 content 的摘要  ",
                },
                {"title": "无链接结果", "snippet": "应跳过"},
                {
                    "title": "非 http 链接",
                    "url": "ftp://example.com/x",
                    "snippet": "应跳过",
                },
            ],
            "metadata": {"total_results": 4, "search_time_ms": 42},
        },
    },
    ensure_ascii=False,
)


def test_parse_anysearch_response_extracts_results():
    results = parse_anysearch_response(ANYSEARCH_JSON, max_results=5)
    assert len(results) == 2
    assert results[0].title == "上海马陆房价走势2026年"
    assert results[0].url == "https://example.com/fangjia"
    assert results[0].snippet == "马陆 62921元/㎡"
    assert results[0].published_at == "2026-12-20T00:00:00Z"
    assert results[1].snippet == "来自 content 的摘要"


def test_parse_anysearch_response_respects_max_results():
    results = parse_anysearch_response(ANYSEARCH_JSON, max_results=1)
    assert len(results) == 1


def test_parse_anysearch_response_rejects_error_and_invalid_json():
    with pytest.raises(WebToolError):
        parse_anysearch_response(
            json.dumps({"code": -1, "message": "Invalid API key."}),
            max_results=5,
        )
    with pytest.raises(WebToolError):
        parse_anysearch_response("not json", max_results=5)
    with pytest.raises(WebToolError):
        parse_anysearch_response(
            json.dumps({"code": 0, "data": {}}),
            max_results=5,
        )


def test_search_anysearch_builds_request_and_passes_key():
    seen = {}

    def post(url, payload, timeout, api_key):
        seen.update(
            url=url, payload=payload, timeout=timeout, api_key=api_key
        )
        return ANYSEARCH_JSON

    results = search_anysearch(
        "马陆 房价",
        max_results=3,
        timeout=6,
        api_key="as_sk_test",
        base_url="https://api.example.com/",
        post=post,
    )
    assert seen == {
        "url": "https://api.example.com/v1/search",
        "payload": {"query": "马陆 房价", "max_results": 3},
        "timeout": 6,
        "api_key": "as_sk_test",
    }
    assert results[0].url == "https://example.com/fangjia"


def test_toolbox_uses_anysearch_before_bing():
    calls = []

    def post(url, payload, timeout, api_key):
        calls.append(("anysearch", url, payload, api_key))
        return ANYSEARCH_JSON

    def fetch(url, timeout):
        calls.append(("bing", url))
        return BING_HTML

    toolbox = WebToolbox(
        provider="anysearch",
        anysearch_api_key="as_sk_test",
        anysearch_post=post,
        fetch=fetch,
    )
    text = toolbox.web_search("马陆 房价")
    assert "上海马陆房价走势2026年" in text
    assert "来源：example.com" in text
    assert "2026-12-20" in text
    assert "https://example.com/fangjia" not in text
    assert "归纳" in text
    assert [call[0] for call in calls] == ["anysearch"]
    assert calls[0][2] == {"query": "马陆 房价", "max_results": 5}
    assert calls[0][3] == "as_sk_test"


def test_toolbox_falls_back_to_bing_when_anysearch_fails():
    calls = []

    def post(url, payload, timeout, api_key):
        calls.append("anysearch")
        raise WebToolError("AnySearch 请求失败（HTTP 402）：quota")

    def fetch(url, timeout):
        calls.append("bing")
        return BING_HTML

    toolbox = WebToolbox(
        provider="anysearch", anysearch_post=post, fetch=fetch
    )
    text = toolbox.web_search("上海天气")
    assert "上海天气预报" in text
    assert calls == ["anysearch", "bing"]


def test_toolbox_falls_back_when_anysearch_has_no_results():
    calls = []
    empty = json.dumps(
        {
            "code": 0,
            "data": {
                "results": [],
                "metadata": {"total_results": 0, "search_time_ms": 1},
            },
        }
    )

    def post(url, payload, timeout, api_key):
        calls.append("anysearch")
        return empty

    def fetch(url, timeout):
        calls.append("bing")
        return BING_HTML

    toolbox = WebToolbox(
        provider="anysearch", anysearch_post=post, fetch=fetch
    )
    text = toolbox.web_search("上海天气")
    assert "上海天气预报" in text
    assert calls == ["anysearch", "bing"]


def test_toolbox_bing_provider_skips_anysearch():
    calls = []

    def post(url, payload, timeout, api_key):
        calls.append("anysearch")
        return ANYSEARCH_JSON

    toolbox = WebToolbox(
        provider="bing", anysearch_post=post, fetch=fake_fetch
    )
    text = toolbox.web_search("上海天气")
    assert "上海天气预报" in text
    assert calls == []


def test_toolbox_reports_error_when_all_providers_fail():
    def post(url, payload, timeout, api_key):
        raise WebToolError("anysearch down")

    def failing_bing(url, timeout):
        raise RuntimeError("bing down")

    toolbox = WebToolbox(
        provider="anysearch",
        anysearch_post=post,
        fetch=failing_bing,
    )
    assert "搜索失败" in toolbox.web_search("上海天气")


def test_filter_relevant_results_drops_unrelated_bing_results():
    garbage = [
        WebSearchResult(
            "张（汉语汉字）_百度百科",
            "https://baike.baidu.com/item/张",
            "张为形声字，从弓，长声。",
        )
    ]
    assert (
        filter_relevant_results(
            garbage, "张震岳 金曲奖 2025 第36届 获奖"
        )
        == []
    )


def test_filter_relevant_results_keeps_matching_results():
    results = [
        WebSearchResult(
            "张震岳获第37届金曲奖",
            "https://example.com/news",
            "张震岳凭借专辑获金曲奖最佳华语男歌手。",
        ),
        WebSearchResult(
            "上海天气预报",
            "https://example.com/weather",
            "上海今天晴。",
        ),
    ]
    filtered = filter_relevant_results(results, "张震岳 金曲奖")
    assert [item.title for item in filtered] == ["张震岳获第37届金曲奖"]


def test_toolbox_does_not_paste_bing_garbage_when_anysearch_fails():
    def post(url, payload, timeout, api_key):
        raise WebToolError(
            "AnySearch 请求失败（HTTP 402）：Free quota exhausted."
        )

    def bing(url, timeout):
        return BING_HTML

    toolbox = WebToolbox(
        provider="anysearch", anysearch_post=post, fetch=bing
    )
    text = toolbox.web_search("张震岳 金曲奖 2025 第36届 获奖")
    assert "张（汉语汉字）" not in text
    assert "上海天气预报" not in text
    assert "搜索失败" in text
    assert "402" in text


def test_web_search_schema_tells_model_to_summarize_results():
    schema = next(
        item
        for item in WEB_TOOL_SCHEMAS
        if item["function"]["name"] == "web_search"
    )
    description = schema["function"]["description"]
    assert "归纳" in description
    assert "不要" in description


def test_anysearch_http_error_message_402_is_actionable():
    message = _anysearch_http_error_message(
        402,
        "Free quota exhausted. Please register at https://www.anysearch.com",
    )
    assert "402" in message
    assert "ANYSEARCH_API_KEY" in message
    assert "https://" not in message
    assert "Invalid API key." in _anysearch_http_error_message(
        401, "Invalid API key."
    )
