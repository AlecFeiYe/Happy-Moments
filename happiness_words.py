"""Find expressions of happiness in Chinese diary text, keeping the original spans."""

import re


# Each key is also a match. Keep distinct feelings separate; variants are ways of
# expressing the same feeling, so a reader can still find the source in the diary.
_EXPRESSIONS = {
    "开心": ("开开心心", "心里乐开了花", "笑得合不拢嘴"),
    "幸福": ("幸福感", "满满的幸福", "幸福满满"),
    "温暖": ("暖心", "暖在心里", "心里暖暖的", "心里暖暖", "心里暖乎乎", "心里暖洋洋", "心头一暖", "心里一暖"),
    "快乐": ("快快乐乐",),
    "高兴": ("高高兴兴",),
    "喜悦": ("满心欢喜", "心生欢喜", "心里欢喜", "微微欢喜", "欢喜"),
    "欣慰": (), "欣喜": (), "雀跃": (), "惊喜": (), "兴奋": (), "愉快": (), "愉悦": (),
    "满足": ("满足感", "心满意足"), "充实": ("充实感",),
    "安心": ("安安心心",), "踏实": ("踏踏实实", "心里有底"),
    "轻松": ("轻轻松松",), "放松": (), "自在": ("自由自在",),
    "舒心": (), "惬意": (), "舒畅": (), "平静": ("心平气和",),
    "释然": ("如释重负",), "治愈": ("被治愈",),
    "感动": (), "感激": (), "感恩": (), "喜欢": (), "心动": (), "鼓舞": ("备受鼓舞",),
    "幸运": (), "庆幸": (), "甜蜜": ("甜滋滋",), "温馨": (),
    "自豪": (), "成就感": (), "小确幸": (),
    "安全感": (), "归属感": (), "亲切": (), "默契": (), "被爱": ("被爱着",),
    "被理解": ("有人懂我", "有人理解我", "被人理解", "有人读懂我", "感觉被懂了", "被懂得"),
    "被看见": ("被认真看见",), "被支持": ("有人支持我", "被人支持"),
    "被惦记": ("有人惦记我", "被人惦记"), "被珍惜": ("被人珍惜",),
    "被接纳": ("被人接纳",), "被在乎": ("有人在乎我", "被人在乎"),
    "被关心": ("被人关心",), "被照顾": ("被人照顾",),
    "笑出声": ("忍不住笑", "笑出了声", "笑弯了眼", "笑得停不下来"),
    "心花怒放": (), "欢欣": (),
    "美好": (), "甜到心里": ("甜到了心里", "心里甜甜的"),
    "珍贵": ("弥足珍贵",), "心里亮堂": ("心里亮堂堂的", "心里亮堂堂"),
    "松了一口气": ("终于松口气", "松了口气", "松一口气"),
    "舒坦": (), "清爽": ("心里清清爽爽",), "平和": (), "恬静": (),
    "有盼头": ("有了盼头", "有了新盼头"), "满怀希望": ("心里有希望",),
    "重拾信心": ("找回了信心", "又有信心了"), "如愿以偿": (), "振奋": (),
    "期待": ("满心期待", "充满期待"), "充满活力": ("活力满满",),
    "有所成长": ("感觉自己成长了", "感觉自己进步了", "比昨天更进一步"),
    "被肯定": ("被人肯定", "得到肯定"),
    "被信任": ("被人信任",), "被鼓励": ("有人鼓励我", "得到鼓励"),
    "被尊重": ("受到尊重", "被人尊重"), "被包容": ("得到包容", "被人包容"),
    "被安慰": ("有人安慰我", "得到安慰"), "被陪伴": ("有人陪着我", "有人陪我"),
    "被记得": ("被人记得", "有人记得我"), "被需要": ("感觉自己被需要",),
    "被接住": ("感觉被接住了", "稳稳地接住了我"), "被祝福": ("收到祝福",),
}

_CANONICAL = {word: feeling for feeling, variants in _EXPRESSIONS.items()
              for word in (feeling, *variants)}
_MATCH = re.compile("|".join(map(re.escape, sorted(_CANONICAL, key=len, reverse=True))))

# Only inspect the words immediately before this feeling. A qualifier in the
# previous clause (e.g. “没想到，今天真开心”) does not negate it.
_NEGATED = re.compile(
    r"(?:不|没(?:有)?|未(?:曾|必)?|毫无|缺乏|缺少|无法|很难(?!得)|难以|谈不上|说不上|算不上|感受不到|体会不到|感觉不到|假装)"
    r"(?:(?:觉得|感受到?|感觉到?|感到|体会到?|体验到?|给我|让我|令人|使人|让人|"
    r"特别|那么|这么|怎么|非常|十分|真正|真的|一点(?:儿)?|一丝(?:丝)?|任何|什么|丝毫|"
    r"能够|能|是|算|很|太|再|够|会|多|大|更|有|过|得|到|被|好)){0,5}\s*$"
)
_COORDINATED = re.compile(r"\s*(?:和|与|或(?:者)?|及|以及|、)\s*")
# “从没这么开心过” intensifies today's feeling; “并没有这么开心” negates it.
_POSITIVE_COMPARISON = re.compile(
    r"(?:从来|从|好久|很久|长这么大)(?:都|也)?(?:没有|没|未曾|未)(?:这样|这么|那么|如此)\s*$"
)
_DOUBLE_NEGATIVE = re.compile(r"不得不(?:觉得|感到|感受到|很|特别)?\s*$")
# Keep this phrase narrow so “开心地说没有关系” remains an affirmative feeling.
_POST_NEGATED = re.compile(
    r"^(?:不起来|不了|的(?:感觉|感受|心情)(?:一点(?:儿)?|一丝(?:丝)?)"
    r"(?:都|也)?没(?:有)?了?(?=[，。！？；\n\r,.!?;:\s]|$))"
)
_NON_FEELINGS = {
    "开心": ("果", "扉", "形", "结", "理课"),
    "幸福": ("路", "街", "小区", "大街", "大道"),
    "满足": ("条件", "要求", "需求", "标准", "约束", "资格"),
    "治愈": ("率",),
}


def iter_happiness_words(text):
    """Yield (feeling, start, end) for each occurrence; offsets index the input."""
    previous_end = 0
    previous_negated = False
    for match in _MATCH.finditer(text):
        start, end = match.span()
        feeling = _CANONICAL[match.group()]
        left = text[max(previous_end, start - 36):start]
        negated = bool(_NEGATED.search(left)) or (
            previous_negated and bool(_COORDINATED.fullmatch(left))
        )
        if negated and (_POSITIVE_COMPARISON.search(left) or _DOUBLE_NEGATIVE.search(left)):
            negated = False
        if _POST_NEGATED.match(text[end:end + 24]):
            negated = True
        previous_end, previous_negated = end, negated
        if not negated and not text.startswith(_NON_FEELINGS.get(feeling, ()), end):
            yield feeling, start, end
