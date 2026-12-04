"""Short, editable diary labels, derived locally without sending the text anywhere."""

import re


# Common combinations can be expressed more naturally than two isolated keywords.
SCENES = (
    ((r"放.{0,7}歌|听.{0,3}歌", r"切菜|做饭|炒菜|下厨"), "听着歌做饭"),
    ((r"河边|河畔|江边", r"散步|走走|慢慢走"), "沿河散步"),
    ((r"海边|沙滩", r"日出"), "海边看日出"),
    ((r"窗边|窗台", r"听雨|雨声"), "窗边听雨"),
    ((r"生日", r"蛋糕"), "生日蛋糕"),
)
ACTIVITIES = re.compile(
    r"(?:公园里?|湖边|校园里?|山顶|街角|一起|周末|清晨|傍晚|雨后)?(?:做晚饭|吃火锅|包饺子|吃早餐|逛花市|逛早市|"
    r"看日出|看日落|看星星|看展览?|看演出|看电影|听音乐会|骑自行车|打羽毛球|"
    r"散步|爬山|野餐|赏花|遛狗|烤面包|做蛋糕|喝咖啡|拍合照|放风筝)"
)
# A concrete gift, drink or dish often names a memory better than its opening sentence.
KEEPSAKE = re.compile(
    r"(?:收到|递来|送来|捧来|留|端|煮|泡|买|挑|摘|写|画|送)(?:了)?(?:给我|我)?"
    r"(?P<object>(?:一|两|半)(?:小|大)?(?:碗|杯|朵|束|封|本|张|份|块|盒|枝)"
    r"[\u3400-\u9fff]{0,3}?(?:热汤|花茶|奶茶|咖啡|菊花|雏菊|明信片|手写信|贺卡|照片|面包|蛋糕|鲜花|围巾|甜点|花|汤|茶|信|书|面))"
)
SPLIT = re.compile(r"[，。！？；、：,.!?;:\n\r]+")
INTRO = re.compile(r"^(?:让我开心的是|最开心的是|让我幸福的是|我觉得|我感觉|"
                   r"今天|那天|这天|昨天|当时|然后|后来|忽然|突然|终于|我们|大家|我)+")


def display_title(title, description, names=()):
    if title and title.strip():
        return title.strip()
    people = "、".join(name for name in names if name)
    if people:
        return people
    text = description.strip()
    for patterns, short_name in SCENES:
        if all(re.search(pattern, text) for pattern in patterns):
            return short_name
    match = ACTIVITIES.search(text)
    if match:
        return match.group()
    gift = KEEPSAKE.search(text)
    if gift:
        return gift.group("object")

    phrases = []
    for part in SPLIT.split(text):
        phrase = INTRO.sub("", part.strip()).strip(" ，、的和与跟了")
        if not phrase:
            continue
        # Prefer a short concrete action, even when the diary starts with a preamble.
        has_action = bool(re.search(r"送|留|接|捧|挑|递|读|买|收|遇|抱|听|看|陪|摘|开|走|煮|泡|画|写|找到|完成|一起", phrase))
        phrases.append((has_action, len(phrase) >= 3, phrase))
    if not phrases:
        return text[:8].strip() or "幸福时刻"
    best = max(phrases, key=lambda item: item[:2])[2]
    if re.fullmatch(r"[\x20-\x7e]+", best):
        words = best.split()
        return " ".join(words[:4])[:26].rstrip()
    return best[:8].rstrip()
