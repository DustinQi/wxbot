from core.image_intent import (
    infer_image_request,
    looks_like_image_candidate,
)
from core.image_search import ImageRequest


class FakeClient:
    def __init__(self, response):
        self._response = response
        self.calls = []

    def reply(self, messages, allowed_tools=None):
        self.calls.append((messages, allowed_tools))
        return self._response


def test_infer_image_request_extracts_conversational_query():
    client = FakeClient(
        '{"intent":"send_image","query":"色色","sticker":true}'
    )
    text = "这种时候你应该配一个色色的表情"
    request = infer_image_request(text, client)
    assert request == ImageRequest(
        query="色色", sticker=True, original=text
    )
    assert len(client.calls) == 1
    assert client.calls[0][1] == ()


def test_infer_image_request_carries_also_text_flag():
    client = FakeClient(
        '{"intent":"send_image","query":"撒娇","sticker":true,'
        '"also_text":true}'
    )
    request = infer_image_request(
        "写一篇100字以上检讨，再配一个撒娇表情", client
    )
    assert request is not None
    assert request.query == "撒娇"
    assert request.also_text is True


def test_infer_image_request_skips_llm_for_unrelated_text():
    client = FakeClient("{}")
    assert infer_image_request("今天天气不错", client) is None
    assert client.calls == []
    assert looks_like_image_candidate("今天天气不错") is False
    assert looks_like_image_candidate("来张表情") is True


def test_infer_image_request_returns_none_for_non_request():
    client = FakeClient(
        '{"intent":"none","query":"","sticker":false}'
    )
    assert infer_image_request("这张图片拍得真好", client) is None


def test_infer_image_request_handles_code_fenced_json():
    client = FakeClient(
        '```json\n{"intent":"send_image","query":"猫猫头","sticker":true}\n```'
    )
    request = infer_image_request("你就不能配个猫猫头表情吗", client)
    assert request is not None
    assert request.query == "猫猫头"
    assert request.sticker is True


def test_infer_image_request_returns_none_on_bad_json():
    client = FakeClient("我觉得应该发一张猫猫头")
    assert infer_image_request("来张猫猫头的图", client) is None


def test_infer_image_request_leaves_strict_parser_to_caller():
    client = FakeClient(
        '{"intent":"send_image","query":"猫猫头","sticker":true}'
    )
    assert infer_image_request("来张猫猫头的表情", client) is None
    assert client.calls == []


def test_infer_image_request_drops_echoed_noun_and_empty_query():
    echo = FakeClient(
        '{"intent":"send_image","query":"猫猫头表情包","sticker":true}'
    )
    request = infer_image_request("你给他配个猫猫头表情呗", echo)
    assert request is not None
    assert request.query == "猫猫头"

    empty = FakeClient(
        '{"intent":"send_image","query":"","sticker":true}'
    )
    assert infer_image_request("发个表情吧", empty) is None
