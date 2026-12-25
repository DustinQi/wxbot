import pytest

from core.search_gate import needs_web_search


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
