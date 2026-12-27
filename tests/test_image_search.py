from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from config import load_config
from core.image_search import (
    DownloadedImage,
    ImageCandidate,
    ImageRequest,
    ImageSearchError,
    ImageSearchService,
    choose_image_with_vision,
    download_image_bytes,
    parse_anysearch_image_response,
    parse_image_request,
    search_anysearch_images,
    search_image_candidates,
)

BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "DustinQ",
}


def _anysearch_raw(results: list[dict]) -> str:
    return json.dumps(
        {
            "code": 0,
            "message": "success",
            "data": {"results": results},
        }
    )


def test_parse_image_request_accepts_explicit_phrases():
    request = parse_image_request("来张猫猫头的表情")
    assert request == ImageRequest(
        query="猫猫头",
        sticker=True,
        original="来张猫猫头的表情",
    )
    assert request is not None and request.search_query == "猫猫头 表情包"

    assert parse_image_request("能不能给我发一张猫猫头表情包").query == "猫猫头"
    assert parse_image_request("搜一张猫猫头图片").sticker is False
    assert parse_image_request("来张猫猫头").query == "猫猫头"
    for text in (
        "别发图了",
        "不要发猫猫头图",
        "发张图",
        "来张",
        "今天天气不错",
    ):
        assert parse_image_request(text) is None


def test_parse_anysearch_image_response_handles_asset_and_discover():
    asset = parse_anysearch_image_response(
        _anysearch_raw(
            [
                {
                    "title": "white kitten",
                    "url": "https://unsplash.com/photos/x",
                    "content": (
                        "https://images.unsplash.com/x.jpg "
                        "Author: Alice License: Unsplash License "
                        "Dimensions: 3035x5866"
                    ),
                }
            ]
        ),
        image_type="asset",
        max_results=5,
    )
    assert len(asset) == 1
    assert asset[0].image_url == "https://images.unsplash.com/x.jpg"
    assert asset[0].page_url == "https://unsplash.com/photos/x"
    assert asset[0].license == "Unsplash License"
    assert (asset[0].width, asset[0].height) == (3035, 5866)

    discover = parse_anysearch_image_response(
        _anysearch_raw(
            [
                {
                    "title": "猫猫头表情包",
                    "url": "https://cdn.example/cat.jpg",
                    "content": (
                        "https://cdn.example/cat.jpg Source: 花瓣 "
                        "Domain: huaban.com Dimensions: 440x413"
                    ),
                }
            ]
        ),
        image_type="discover",
        max_results=5,
    )
    assert discover[0].image_url == "https://cdn.example/cat.jpg"
    assert discover[0].page_url == ""
    assert discover[0].source == "花瓣"
    assert (discover[0].width, discover[0].height) == (440, 413)


def test_anysearch_image_search_uses_resource_image_tag(monkeypatch):
    captured: dict = {}

    def fake_post(url, payload, timeout, api_key):
        captured.update(
            url=url, payload=payload, timeout=timeout, api_key=api_key
        )
        return _anysearch_raw(
            [
                {
                    "title": "猫猫头",
                    "url": "https://cdn.example/cat.jpg",
                    "content": "https://cdn.example/cat.jpg",
                }
            ]
        )

    monkeypatch.setattr(
        "core.image_search._default_anysearch_post", fake_post
    )
    result = search_anysearch_images(
        "猫猫头 表情包",
        api_key="test-key",
        base_url="https://api.example",
        max_results=3,
        timeout=5,
    )
    assert result[0].image_url == "https://cdn.example/cat.jpg"
    assert captured["payload"]["tag"] == "resource.image"
    assert captured["payload"]["params"] == {"type": "discover"}
    assert captured["payload"]["max_results"] == 3
    assert captured["url"] == "https://api.example/v1/search"


def test_search_image_candidates_falls_back_to_ddgs(monkeypatch):
    def fail_anysearch(*args, **kwargs):
        raise ImageSearchError("anysearch down")

    def fake_ddgs(*args, **kwargs):
        return [
            ImageCandidate(
                title="猫猫头",
                image_url="https://img.example/cat.jpg",
                provider="ddgs",
            )
        ]

    monkeypatch.setattr(
        "core.image_search.search_anysearch_images", fail_anysearch
    )
    monkeypatch.setattr(
        "core.image_search.search_ddgs_images", fake_ddgs
    )
    config = load_config(
        {**BASE, "ANYSEARCH_API_KEY": "test-key"}
    )
    result = search_image_candidates(
        "猫猫头", config=config, logger=None
    )
    assert [item.provider for item in result] == ["ddgs"]


def test_download_rejects_non_public_urls():
    for url in (
        "http://127.0.0.1/a.jpg",
        "http://169.254.169.254/a.jpg",
        "file:///etc/passwd",
    ):
        with pytest.raises(ImageSearchError):
            download_image_bytes(url, timeout=1)


def test_choose_image_with_vision_requires_safe_json(monkeypatch):
    monkeypatch.setattr(
        "core.image_search._image_file_data_url",
        lambda path: "data:image/jpeg;base64,AAA",
    )
    images = [
        DownloadedImage(
            Path(f"/tmp/{index}.jpg"),
            ImageCandidate(title=str(index), image_url="https://x/x.jpg"),
        )
        for index in (1, 2)
    ]

    class Client:
        def __init__(self, reply):
            self._reply = reply

        def reply(self, messages):
            return self._reply

    assert choose_image_with_vision(
        "猫猫头",
        images,
        client=Client(
            "```json\n"
            '{"choice": 2, "safe": true, "reason": "最像"}'
            "\n```"
        ),
        logger=None,
    ) == 1
    assert choose_image_with_vision(
        "猫猫头",
        images,
        client=Client(
            '{"choice": 1, "safe": false, "reason": "不合适"}'
        ),
        logger=None,
    ) is None


def test_image_search_service_downloads_and_selects(tmp_path, monkeypatch):
    candidates = [
        ImageCandidate(
            title="猫猫头 1",
            image_url="https://img.example/1.jpg",
            provider="anysearch",
        ),
        ImageCandidate(
            title="猫猫头 2",
            image_url="https://img.example/2.jpg",
            provider="anysearch",
        ),
    ]
    search_queries = []
    monkeypatch.setattr(
        "core.image_search.download_image_bytes",
        lambda url, **kwargs: (b"\xff\xd8\xfffake", ".jpg"),
    )

    def search_fn(query, **kwargs):
        search_queries.append(query)
        return candidates

    selected = []

    def chooser(query, images, **kwargs):
        selected.extend(images)
        return 0

    config = load_config(
        {
            **BASE,
            "IMAGE_SEARCH_ENABLED": "true",
            "IMAGE_SEARCH_MAX_RESULTS": "3",
        }
    )
    service = ImageSearchService(
        config=config,
        logger=logging.getLogger("test"),
        vision_client=object(),
        image_chooser=chooser,
        search_fn=search_fn,
    )
    request = ImageRequest(
        query="猫猫头", sticker=True, original="来张猫猫头的表情"
    )
    prepared = service.prepare(request)

    assert prepared is not None
    assert search_queries == ["猫猫头 表情包"]
    assert prepared.candidate.title == "猫猫头 1"
    assert prepared.path.read_bytes() == b"\xff\xd8\xfffake"
    assert len(selected) == 2
    assert not (prepared.temp_dir / "candidate-2.jpg").exists()
    prepared.cleanup()
    assert not prepared.temp_dir.exists()
