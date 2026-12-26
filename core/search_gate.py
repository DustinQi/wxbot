from __future__ import annotations

import re
import unicodedata

_EXPLICIT_NO_SEARCH_RE = re.compile(
    r"不用搜|别搜|不要搜|不用查|别查|不需要联网|别联网|"
    r"不用联网|不要联网|别上网|不要上网|无需联网|无需搜索|"
    r"不用上网"
)
_EXPLICIT_SEARCH_RE = re.compile(
    r"搜索|搜一下|搜下|搜搜|搜一搜|搜资料|搜信息|去搜|网上搜|"
    r"上网搜|帮我搜|联网|上网查|网上查|网上找|上网找|网上查询|"
    r"查一下|查一查|查下|查查|查资料|查信息|找资料|找信息|"
    r"帮我查|帮我找|百度一下|谷歌一下|百度搜|谷歌搜|去百度|"
    r"去谷歌|google一下|bing一下|google it|search online|"
    r"search the web|look it up|最新消息|最新进展|实时"
)
_SHORT_CHAT_RE = re.compile(
    r"^(?:你好|您好|嗨|hi|hello|在吗|早上好|早安|早|晚上好|晚安|"
    r"谢谢|多谢|辛苦了|哈哈+|hhh+|6+|加油|嗯+|哦+|好|好的|行|可以|"
    r"收到|知道了|ok)[!！。.,，~～\s]*$"
)
_PERSONA_OR_CREATIVE_RE = re.compile(
    r"你是(?:谁|什么|不是|机器人|ai|人工智能)|"
    r"你是不是(?:机器人|ai|人工智能)|介绍一下你|你是谁|"
    r"写(?:一?首|个)?诗|作诗|来首诗|写诗|讲(?:个)?笑话|讲个故事|"
    r"唱(?:首)?歌|说句|来句|情话|骂醒|安慰|夸夸|哄哄|在干嘛|"
    r"吃了吗|睡了吗"
)
_WRITING_TASK_RE = re.compile(
    r"帮我写|写个|写一份|写一下|润色|改写|翻译"
)
_GROUP_HISTORY_RE = re.compile(
    r"群聊|群成员|聊天记录|聊天内容|刚才聊|上面聊|大家刚才|今天聊|"
    r"(?:总结|回顾|梳理|概括).{0,8}(?:群|聊天|今天|刚才|大家)|"
    r"(?:群|聊天|大家).{0,8}(?:总结|回顾|梳理|概括)|"
    r"群里.{0,8}(?:在?聊|说|讨论|发|问|提)(?:了|过)?(?:些)?(?:什么|啥)|"
    r"群(?:里|友).{0,6}(?:最近|今天|刚才).{0,6}(?:聊|说|讨论)"
)
_TIME_ONLY_RE = re.compile(
    r"^(?:现在|今天|明天)?(?:几点了?|几点钟|星期几|周几|几号|"
    r"什么日子)[?？。!！]*$"
)
_WEATHER_RE = re.compile(
    r"天气|气温|温度|下雨|下雪|降雨|降雪|降温|升温|空气质量|台风|"
    r"预报|冷不冷|热不热|风大"
)
_TOPIC_RE = re.compile(
    r"新闻|热搜|热点|消息|动态|进展|结果|比分|赛程|比赛|联赛|"
    r"nba|cba|世界杯|奥运|球队|球员|冠军|排名|排行榜|榜单|销量|"
    r"价格|房价|股价|汇率|金价|油价|行情|走势|财报|营收|发布|"
    r"发布会|上市|开售|发售|上映|定档|票房|演唱会|巡演|专辑|新歌|"
    r"获奖|得奖|提名|颁奖|名单|预测|民调|大选|选举|政策|数据|统计|"
    r"招聘|就业|岗位|行业|经济|市场|航班|高铁|票价|门票|开放时间|"
    r"攻略|口碑|评分|短剧|电影|电视剧|综艺|动漫|手机|汽车|新能源|"
    r"股票|基金|证券|利率|降息|加息|统计局|央行|国际|美国|日本|"
    r"欧洲|冬奥|春晚|金曲奖|奥斯卡|诺贝尔|格莱美|金马奖|金鸡奖|"
    r"a股|港股|美股|股市|比特币|deepseek|chatgpt|openai|人工智能|"
    r"大模型|火箭|湖人|勇士|凯尔特人|76人|热火|掘金|雄鹿|快船|"
    r"独行侠|雷霆|太阳|马刺|灰熊|森林狼|尼克斯|篮网|猛龙|公牛|"
    r"骑士|活塞|步行者|魔术|奇才|黄蜂|老鹰|国王|鹈鹕|开拓者|爵士|"
    r"news|price|prices|score|scores|schedule|stock|stocks|market|"
    r"election|ranking|rankings|box office|release|trailer|tour|"
    r"album|match|game"
)
_TIME_RE = re.compile(
    r"今天|今日|明天|明日|昨天|昨日|今晚|明晚|现在|目前|当前|最新|"
    r"最近|近期|刚才|这周|本周|上周|下周|今年|去年|明年|"
    r"(?<!\d)20\d{2}(?!\d)|\d{1,2}月\d{1,2}[日号]?|"
    r"\d{1,2}[/.]\d{1,2}|today|tomorrow|yesterday|latest|recent|"
    r"current|now"
)
_ASK_RE = re.compile(
    r"多少|几[点时个部]?|什么|啥|怎么|怎样|如何|哪[里个家]?|谁|"
    r"为什么|为啥|吗|呢|有没有|是不是|能不能|可不可以|求推荐|帮我|"
    r"想买|想了解|想知道|问下|问一下|请问|情况|怎么了|怎么回事|"
    r"值得|好不好|行不行|靠谱|"
    r"\b(?:what|who|when|where|how|which|why|is|are|did|does|do|"
    r"will|can|could|should)\b"
)
_STRONG_QUERY_RE = re.compile(
    r"谁赢|谁胜|谁获|几比几|比分|赛程|战况|战绩|"
    r"几点(?:开始|开赛|开打|打|开)"
)

_DEEP_CANDIDATE_PATTERN = (
    r"(?:"
    r"深度思考|深入思考|深度地思考|深入地思考|深度推理|深度分析|深入分析|"
    r"深度研究|深入研究|深度调研|调研深入|深度研判|深度剖析|深入剖析|"
    r"深层分析|深度挖掘|深度求解|深思熟虑|充分论证|严谨推理|严谨分析|"
    r"认真思考|仔细思考|认真分析|仔细分析|系统分析|仔细研究|仔细推敲|"
    r"深入推敲|深入论证|"
    r"好好想(?:一想|想)|认真想(?:一想|想)|仔细想(?:一想|想)|"
    r"多想一步|多想想|多想一下|多想一层|想深一点|想得深一点|"
    r"往深了想|往深处想|"
    r"deep thought|deep think(?:ing)?|think deeply|think hard|"
    r"think carefully|reason carefully|reason step by step|"
    r"think step[- ]by[- ]step|deep dive|dive deep|think it through|"
    r"deep(?:ly)? analy(?:sis|ze|se)|thorough(?:ly)? analy(?:sis|ze|se)|"
    r"analyze deeply"
    r")"
)
_DEEP_CANDIDATE_RE = re.compile(_DEEP_CANDIDATE_PATTERN)
_DEEP_SELF_STATEMENT_RE = re.compile(
    r"(?:^|[，。！？,.!?；;：:\s])"
    r"(?:我|他|她|他们|她们|大家|别人)"
    r"(?:自己|也|又|昨晚|昨天|刚才|刚刚|之前|以前|一直|早就|已经|先|再|"
    r"只|就|都|真的|确实|在|正在|有){0,4}\s*"
    + _DEEP_CANDIDATE_PATTERN
)
_DEEP_PAST_AFTER_RE = re.compile(
    _DEEP_CANDIDATE_PATTERN + r"(?:了|过|着)(?:一下|一番|一会儿|一会)?"
)
_DEEP_DISABLE_BEFORE_RE = re.compile(
    r"(?:"
    r"不用|不要|不需要|不必|无需|没必要|不允许|禁止|严禁|别|"
    r"关闭|关掉|关了|取消|停用|禁用|不开|不启用|不使用|别用|别开|"
    r"don't|do not|no need to|without|stop|disable|turn off"
    r")"
    r"[^，。！？,.!?\n]{0,8}"
    + _DEEP_CANDIDATE_PATTERN
)
_DEEP_DISABLE_AFTER_RE = re.compile(
    _DEEP_CANDIDATE_PATTERN
    + r"(?:模式|功能)?(?:就|也|先|还是)?"
    r"(?:不用|不要|不需要|不必|算了|免了|关掉|关闭|取消|停用|禁用|"
    r"off|disabled)"
)
_DEEP_META_BEFORE_RE = re.compile(
    r"(?:"
    r"什么是|啥是|什么叫|啥叫|解释(?:一下)?|介绍(?:一下)?|说明(?:一下)?|"
    r"定义(?:一下)?|讲讲|聊聊|谈谈|科普(?:一下)?|"
    r"你(?:怎么|如何)(?:看待|看|理解|评价)|"
    r"what is|what's|how does|how do you|how to|why use|explain|"
    r"meaning of|tell me about"
    r")"
    r"[^，。！？,.!?\n]{0,8}"
    + _DEEP_CANDIDATE_PATTERN
)
_DEEP_META_AFTER_RE = re.compile(
    _DEEP_CANDIDATE_PATTERN
    + r"(?:模式|功能|能力)?"
    r"(?:是什么|是什么意思|什么意思|啥意思|是啥|是啥意思|是怎么|"
    r"怎么用|如何用|怎么开启|如何开启|怎么开|怎么关|怎么关闭|如何关闭|"
    r"有什么区别|有啥区别|什么区别|的原理|的工作原理|的英文|"
    r"用英语怎么说|是干嘛的|是做什么的|有什么用|有用吗|有用么|"
    r"有哪些用|有哪些好处|有什么好处|有什么缺点|有什么坏处|有什么优点|"
    r"有啥用|有啥好处|有啥缺点|好不好|怎么样|如何理解|怎么理解|"
    r"的(?:看法|理解|定义|意义|重要性|作用|区别|原理)|是一种|属于|"
    r"真的有用|到底|究竟|吗|么|"
    r"(?:和|与|跟)[^，。！？,.!?\n]{1,12}"
    r"(?:有什么区别|有啥区别|的区别)|"
    r"work(?:s|ing)?|means|definition|vs\b|versus)"
)


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").casefold().strip()


def wants_deep_thinking(text: str) -> bool:
    """Whether the user explicitly asks the bot to think deeply.

    Only an explicit positive instruction counts; negations ("不用深度思考")
    and questions about the term itself ("什么是深度思考") do not.
    """
    content = _normalize(text)
    if not content or not _DEEP_CANDIDATE_RE.search(content):
        return False
    if _EXPLICIT_NO_SEARCH_RE.search(content):
        return False
    if _DEEP_DISABLE_BEFORE_RE.search(content):
        return False
    if _DEEP_DISABLE_AFTER_RE.search(content):
        return False
    if _DEEP_SELF_STATEMENT_RE.search(content):
        return False
    if _DEEP_PAST_AFTER_RE.search(content):
        return False
    if _DEEP_META_BEFORE_RE.search(content):
        return False
    if _DEEP_META_AFTER_RE.search(content):
        return False
    return True


def needs_web_search(text: str, quote_text: str = "") -> bool:
    """判断这条消息是否值得消耗联网搜索额度。

    默认保守：只有明确的实时/外部事实查询（时间或问句 + 动态主题）或
    显式要求搜索时才返回 True；闲聊、人设、创作、群聊总结、天气（走
    get_weather）等都不触发 web_search。
    """
    content = _normalize(f"{text} {quote_text}")
    if not content:
        return False
    if _EXPLICIT_NO_SEARCH_RE.search(content):
        return False
    if _EXPLICIT_SEARCH_RE.search(content):
        return True
    if wants_deep_thinking(text):
        return True
    if _SHORT_CHAT_RE.match(content):
        return False
    if _PERSONA_OR_CREATIVE_RE.search(content):
        return False
    if _WRITING_TASK_RE.search(content):
        return False
    if _GROUP_HISTORY_RE.search(content):
        return False
    if _TIME_ONLY_RE.match(content):
        return False
    if _WEATHER_RE.search(content) and not _TOPIC_RE.search(content):
        return False
    if _STRONG_QUERY_RE.search(content):
        return True
    has_time = bool(_TIME_RE.search(content))
    has_topic = bool(_TOPIC_RE.search(content))
    has_ask = bool(_ASK_RE.search(content))
    return bool(has_topic and (has_time or has_ask))
