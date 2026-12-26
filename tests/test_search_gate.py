import pytest

from core.search_gate import needs_web_search, wants_deep_thinking


@pytest.mark.parametrize(
    "text",
    [
        "张震岳金曲奖什么情况",
        "上海嘉定马陆 房价 2026 走势",
        "2026年中国经济形势 最新数据 消费 房地产",
        "2026年 最有前景的行业 就业 吃香 岗位",
        "2028 美国总统大选 候选人 最新",
        "红果短剧 热门 AI短剧 推荐 2026",
        "平湖买羽绒服去哪里 平湖中国服装城 攻略",
        "明天火箭打76人几点",
        "火箭 76人 12月24日 比赛 结果",
        "帮我搜一下今天有什么新闻",
        "最近有什么新闻",
        "DeepSeek 最新模型是什么",
        "今天A股怎么样",
        "金曲奖今年谁拿歌王",
        "比特币现在价格多少",
        "今天有什么电影上映",
        "帮我查一下明天会不会下雨",
        "最近有什么好电影推荐",
        "群里大佬们对张震岳金曲奖怎么看",
    ],
)
def test_search_needed(text):
    assert needs_web_search(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "你好",
        "你是谁",
        "你是不是机器人",
        "写首诗来听听，讽刺职场内卷",
        "讲个笑话",
        "今天心情不好",
        "最近怎么样",
        "总结一下今天群里的聊天内容",
        "回顾一下大家刚才聊了什么",
        "群里最近在聊什么",
        "上海明天天气怎么样",
        "明天会下雨吗",
        "现在几点了",
        "今天星期几",
        "一加一等于几",
        "帮我翻译一下这段话",
        "不用搜，就随便聊聊",
        "你觉得爱情是什么",
        "推荐一部电影",
        "帮我写个周报",
        "今天午饭吃什么",
        "Python 怎么读取文件",
        "明天要开会吗",
        "我最近在学吉他",
        "你吃饭了吗",
    ],
)
def test_search_not_needed(text):
    assert needs_web_search(text) is False


def test_quote_text_can_trigger_search():
    assert needs_web_search(
        "回答这个问题", "张震岳今年拿了金曲奖三个奖，去年是不是也拿了？"
    )
    assert not needs_web_search("什么意思", "今天中午吃什么")


def test_empty_text_does_not_search():
    assert needs_web_search("") is False
    assert needs_web_search("   ") is False


@pytest.mark.parametrize(
    "text",
    [
        "没奶狗味，你去网上搜搜别的奶狗怎么说话的",
        "去网上搜搜",
        "搜搜看",
        "你去搜搜",
    ],
)
def test_informal_sousou_triggers_search(text):
    assert needs_web_search(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "需要联网搜索一下这个人的背景",
        "帮我查下这个演员是谁",
        "你上网找找资料",
        "去查资料看看",
        "网上查询一下这家公司",
        "google it",
        "帮我搜资料",
    ],
)
def test_explicit_search_instruction_triggers_search(text):
    assert needs_web_search(text) is True


def test_explicit_no_search_still_wins():
    assert needs_web_search("不用联网搜索，直接回答") is False
    assert needs_web_search("别查资料了，随便说说") is False


@pytest.mark.parametrize(
    "text",
    [
        "请深度思考一下：嘉定马陆的房价未来会跌吗",
        "开启深度思考模式再回答",
        "深度思考",
        "能不能开启深度思考？",
        "帮我深入思考一下火箭还能不能进季后赛",
        "请深入地思考这个问题",
        "认真思考一下再回答",
        "请仔细想想马陆的房子还能不能买",
        "好好想一想，这件事到底怎么回事",
        "认真想一想这个问题",
        "请深入分析一下这份财报",
        "认真分析一下这只股票",
        "仔细分析一下这份数据",
        "请深思熟虑后再答复",
        "往深了想，这个行业前景如何",
        "Think deeply about the latest AI news",
        "Please think hard and answer carefully",
        "Let's do a deep dive into this market",
        "Can you think step by step about this latest result?",
        "Please provide a deep analysis of this report",
        "请深度思考模式回答",
    ],
)
def test_explicit_deep_thinking_directives(text):
    assert wants_deep_thinking(text) is True
    assert needs_web_search(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "不用深度思考，简单回答就行",
        "不要开启深度思考模式",
        "别开启深度思考",
        "关闭深度思考模式",
        "请关闭深度思考模式",
        "不要用深度思考模式，直接回答",
        "深度思考不用了，正常回答",
        "深度思考模式关掉吧",
        "不要深入分析，直接说结论",
        "不用认真思考，随便答",
        "别往深了想，简单说",
        "don't think deeply, just answer briefly",
        "no need to think hard about this",
        "disable deep thinking mode",
    ],
)
def test_negated_deep_thinking_is_not_enabled(text):
    assert wants_deep_thinking(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "深度思考是什么",
        "深度思考是什么意思",
        "什么是深度思考",
        "解释一下深度思考",
        "深度思考模式怎么开启",
        "深度思考模式和普通模式有什么区别",
        "深度思考模式的原理是什么",
        "深度思考模式有什么缺点",
        "你支持深度思考吗",
        "你怎么看待深度思考",
        "深度思考是一种什么能力",
        "what is deep thinking",
        "how does deep thinking work",
        "explain deep thinking",
    ],
)
def test_questions_about_deep_thinking_are_not_directives(text):
    assert wants_deep_thinking(text) is False
    assert needs_web_search(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "我昨晚深度思考了一下这个问题，还是没想明白",
        "我刚才认真分析了一下数据，发现不对劲",
        "他自己仔细想过这个方案",
        "别多想，我就是感慨一下",
    ],
)
def test_self_reflection_or_past_statement_does_not_enable(text):
    assert wants_deep_thinking(text) is False


def test_deep_thinking_directive_adds_search_trigger_but_no_search_still_wins():
    # Original gate alone would not search a generic request for deep thought.
    assert needs_web_search("请深入分析一下这个行业前景") is True
    assert needs_web_search("不用搜，深度思考一下就好") is False
    assert wants_deep_thinking("不用搜，深度思考一下就好") is False
    assert needs_web_search("深度思考是什么", "请介绍深度思考") is False


def test_deep_thought_phrase_in_quote_does_not_enable_deep_mode():
    assert wants_deep_thinking("是什么意思") is False
    assert wants_deep_thinking("回答这个问题") is False
