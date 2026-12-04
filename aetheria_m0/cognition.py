"""Local, transaction-owned discovery at the completed turn boundary."""
import re

from . import assisted_claim, role_observation
from .assisted_memory import hash_text
from .identity import Rejected, now_ms

RULES = "whole-owner-zh-2"
DAY = 86_400_000

# A closed grammar over complete messages. A25's selection and registered
# topic checks still apply, including its stricter exclusions.
WHEN = r"(?:(?:工作日里?|周末|每天|每晚|早上|睡前)[，,]?)?"
DRINK = r"(?:不加糖的|无糖|冰滴|冰|热|淡|浓|桂花|茉莉|柚子|薄荷|海盐)?(?:咖啡|拿铁|美式|红茶|绿茶|花茶|茶|豆浆|果汁|牛奶|可可)"
PATTERNS = {
    "preference.drink": WHEN + r"我(?:最近|现在|平时|早上|睡前)?(?:(?:更喜欢|喜欢|更爱|爱|偏爱|习惯|倾向于)(?:喝|饮用)?|喝|饮用)" + DRINK,
    "preference.food": WHEN + r"我(?:最近|平时)?(?:更喜欢|喜欢|爱|习惯)吃(?:清淡的|微辣的)?(?:意面|面条|米饭|蔬菜|早餐)|我吃意面时喜欢清淡口味",
    "interest.reading": WHEN + r"我(?:最近|平时|睡前)?(?:喜欢|爱|习惯)(?:阅读|读|看)(?:航海|推理|科幻|历史)?(?:小说|散文|诗集|漫画)",
    "preference.communication": r"(?:回复太长时[，,]我倾向于先看摘要|我(?:更喜欢|喜欢)(?:简短|详细|分点)的(?:回答|回复|解释))",
    "schedule.workday": r"我的工作日是周[一二三四五六日](?:到周[一二三四五六日])?",
    "schedule.routine": r"我(?:每天|每晚|每早|每周[一二三四五六日]|周末|睡前)(?:有整理书桌的习惯|整理书桌|读书|散步)",
}
# Bound both the action and its object. Only the subject's own utterance may
# match; the optional comma separates a time/topic phrase from that subject.
COMMA = r"[，,]?"
TIME = r"(?:工作日里?|周末|每天|每晚|每早|每周[一二三四五六日]|早晨|早上|清晨|晚上|睡觉前|睡前|平时)"
FREQUENCY = r"(?:一般|通常|总是|总|往往|常常|经常|常|多半)"
HABIT = "(?:" + FREQUENCY + r"(?:会)?|习惯|喜欢|爱|会)"
DURING = r"(?:的时候|时)"
DAY_NAME = r"(?:周|星期|礼拜)[一二三四五六日天]"
SPAN = DAY_NAME + r"(?:到|至)" + DAY_NAME
TEA = (r"(?:热的?|冰的?|无糖的?)?(?:炭焙|烘焙|桂花|茉莉|蜜桃|柚子|薄荷|生姜|姜|柠檬)?"
       r"(?:乌龙茶?|红茶|绿茶|花茶|茶)")
BEVERAGE = "(?:" + TEA + "|" + DRINK + ")"
BOOK = (r"(?:带(?:有)?(?:地图|插图|插画|配图|注释|年表)的)?(?:短篇|长篇)?"
        r"(?:航海|推理|科幻|历史|探险|旅行)?(?:小说|散文|诗集|漫画)")
ORDER = "(?:" + HABIT + r"|平时)(?:点|选|要)(?:一杯)?"
DRINK_TOPIC = r"(?:喝东西|(?:点|选|挑|喝)(?:饮料|饮品))"
WEATHER = r"(?:下雨|下雪|天冷|降温|雨天|雪天|阴雨天|天气冷|天气变冷)"
CONDITION = r"(?:赶上|碰上|遇到|只有)?" + WEATHER + r"(?:的时候|的日子|时|天)?"
MEAL = r"(?:点|吃)(?:面条|面|米饭|意面|汤面|拌面|米线|粥|炒饭)"
SIDE = (r"(?:加|放)(?:上)?(?:一份|一小份|一勺|一小勺|一些|一点|点|一个|一把|一撮)?"
        r"(?:青菜|蔬菜|鸡蛋|煎蛋|香菜|葱花|豆腐|海苔碎?|芝麻|香菇酱|辣酱|花生碎)")
SHELF = ("(?:" + HABIT + r")?先(?:看|去看|找|逛)"
         + BOOK + r"(?:那|这)(?:一)?(?:排|栏|层)")
BOOKSTORE = r"(?:逛|去|进)书店(?:" + DURING + r")?"
READ_REPLY = r"(?:看|读)(?:较长的|长长的|长|文字)?(?:回复|回答|解释)" + DURING
FIRST = HABIT + r"先(?:看|找|读|扫一眼)(?:一句|一下)?(?:结论|摘要|要点|重点|小标题|小结)"
LOCATION = r"(?:去|到|在)(?:阳台|院子|花园|窗边|书房|房间|客厅|厨房|卧室|公园|楼下|小区)(?:里|上)?"
ACTIVITY = (r"(?:给花浇水|浇花|读书|看书|整理(?:书桌|书架)|散步|拉(?:上|好)窗帘|"
            r"收(?:好|起|拾)(?:瑜伽垫|书本|衣服)|做拉伸|伸展身体)")
ROUTINE = r"(?:会|习惯|常常|都会)?" + LOCATION + ACTIVITY
FAMILIES = {
    "preference.drink": (
        WHEN + DRINK_TOPIC + "(?:" + DURING + ")?" + COMMA + "我" + ORDER + BEVERAGE,
        "我" + DRINK_TOPIC + DURING + ORDER + BEVERAGE,
        CONDITION + COMMA + r"我才(?:会)?(?:喝|点)" + BEVERAGE,
        r"我(?:只有|只在)" + WEATHER + r"(?:的时候|时|天)?才(?:会)?喝" + BEVERAGE,
    ),
    "preference.food": (
        MEAL + DURING + COMMA + "我" + HABIT + SIDE,
        "我" + MEAL + DURING + HABIT + SIDE,
    ),
    "interest.reading": (
        WHEN + r"我(?:" + TIME + r")?" + BOOKSTORE + SHELF,
        BOOKSTORE + COMMA + "我" + SHELF,
        r"我(?:现在|最近|这阵子|这段时间|目前)?(?:想|正想|打算)(?:读|看)(?:一本)?" + BOOK,
    ),
    "preference.communication": (
        "我" + READ_REPLY + FIRST, READ_REPLY + COMMA + "我" + FIRST,
    ),
    "schedule.workday": (
        "我把" + SPAN + r"(?:排成|排为|安排为|安排成|定为|设为|列为)(?:我的)?(?:工作日|上班日)",
        SPAN + r"(?:是|都是)我的(?:工作日|上班日)",
    ),
    "schedule.routine": ("我" + TIME + ROUTINE, TIME + COMMA + "我" + ROUTINE),
}
FACTS = {topic: re.compile("(?:" + "|".join((pattern, *FAMILIES[topic])) + ")[。！!]?")
         for topic, pattern in PATTERNS.items()}


def classify(text):
    if not isinstance(text, str) or not 1 <= len(text) <= 180 or len(text.encode(errors="surrogatepass")) > 720:
        return None
    for topic, pattern in FACTS.items():
        if pattern.fullmatch(text) and assisted_claim.editable(topic, text):
            try:
                assisted_claim.selection(text, 0, len(text))
            except Rejected:
                return None
            return "owner_fact", topic
    if text.startswith(("我注意到你", "我观察到你", "刚才你", "这次你", "你刚才", "你刚听完", "你这次")):
        for topic in role_observation.TOPICS:
            try:
                role_observation.selection(text, 0, len(text), topic)
            except Rejected:
                continue
            return "observation", topic
    return None


def discover(store, operation, clock=now_ms):
    db = store.db
    row = db.execute("""
        SELECT s.id,s.character_id,x.source_event_id,x.history_seq,x.received_at,h.content,s.opened_at
        FROM conversation_turns q JOIN cognition_scopes s ON s.conversation_id=q.conversation_id
        JOIN conversation_history h ON h.operation=q.operation AND h.entry_key='user'
        JOIN experience_sources x ON x.history_seq=h.seq AND x.actor_id=s.actor_id
        WHERE q.operation=? AND q.withdrawn_at IS NULL AND s.mode='local' AND h.seq>s.after_seq
        AND q.context_generation=s.context_generation AND h.kind='user'
        AND NOT EXISTS(SELECT 1 FROM memory_suppressed_turns b WHERE b.operation=q.operation)
        """, (operation,)).fetchone()
    if not row or not (match := classify(row["content"])):
        return
    now = clock()
    if now < max(row["opened_at"],row["received_at"]) or now-row["received_at"]>=DAY:
        return
    db.execute("UPDATE cognition_opportunities SET status='expired' WHERE status='pending' AND expires_at<=?", (now,))
    counts = db.execute("SELECT count(*),count(*) FILTER(WHERE character_id=?) FROM cognition_opportunities WHERE status='pending'",
                        (row["character_id"],)).fetchone()
    grant = db.execute("""SELECT id FROM continuous_grants WHERE scope_id=? AND enabled=1
                       AND starts_at<=? AND expires_at>? AND after_seq<?""",
                       (row["id"], now, now, row["history_seq"])).fetchone()
    db.execute("""INSERT INTO cognition_opportunities VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(source_event_id) DO NOTHING""",
               (row["source_event_id"], row["id"], row["character_id"], *match, RULES,
                hash_text(row["content"]), now, row["received_at"]+DAY, "queue_full" if counts[0]>=32 or counts[1]>=16 else "pending",
                grant[0] if grant and match[0]=="owner_fact" else None))
