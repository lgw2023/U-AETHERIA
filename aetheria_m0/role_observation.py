"""Explicit Owner reports. Registry topics describe behaviors, never inferred traits."""
import re
import unicodedata

from . import assisted_claim
from .identity import Rejected
from .memory_extractor import SENSITIVE

RULES = "owner-behavior-zh-2"
TOPICS = {
    "observation.expression_style.summary": ("expression_style", "概括重点", r"概括|总结|结论|重点|归纳"),
    "observation.expression_style.explanation": ("expression_style", "展开说明", r"举例|例子|解释|说明|分步|逐条"),
    "observation.interaction_preference.ask": ("interaction_preference", "先询问需要", r"问|确认|征求"),
    "observation.interaction_preference.respond": ("interaction_preference", "回应与倾听", r"倾听|倾诉|复述|回应|建议|办法"),
    "observation.expression_style.structure": ("expression_style", "分层组织", r"分段|分层|列表|分点|条目|小标题"),
    "observation.expression_style.analogy": ("expression_style", "用类比解释", r"比作|比喻|类比|打比方"),
    "observation.interaction_preference.options": ("interaction_preference", "提供选择", r"选项|选择|两种|几种|方案"),
    "observation.interaction_preference.followup": ("interaction_preference", "追问与核对", r"追问|核对|跟进|补问"),
}
EXCLUDED = re.compile(r"希望|要求你|想让你|盼望|明天|将会|请先|你应该|下次|将来|以后|应该|我喜欢|我想要|我更喜欢|我宁愿|请你|能否|会不会|好像|似乎|大概|猜|转述|据说|假如|如果|第三方|朋友|同事|他们|她|他说|拒绝|离线|付费|频率|桌面|屏幕|心情|关系|自称|自述")
END = "。！!"
REPORT = ("我注意到你", "我观察到你", "刚才你", "刚刚你", "这次你", "这回你",
          "你刚才", "你刚刚", "你刚听完", "你这次", "你这回")
# Do not turn a direction or a report of the owner's instruction into
# evidence of the character's behavior. Preserve actual negative reports.
DIRECTION = re.compile(
    r"(?:我|刚才)(?:刚才|刚刚|曾经|之前|已经)?(?:请|要|想让|让|叫|要求|命令|指示|拜托)你|"
    r"麻烦你|请你|能不能|可不可以|你(?:可以帮|务必|可得|必须|不妨|最好|记得要|帮我)|"
    r"你(?:先|直接|再|就)?(?:给我|帮我)(?:讲|说|举|提|解释|分析|建议|总结)|"
    r"你(?:先|直接|再|就)?(?:举|打|换|提)个|(?:解释|讲|说|总结|概括|分析)一下|"
    r"你(?:再|先|就)?用[^，。！？]{1,24}(?:给我|讲一遍|说一遍|来讲|来解释)|"
    r"(?:吧|行吗|好不好|好吗|行不行)[。！!]*$"
)


def selection(source, start, end, topic):
    if not isinstance(topic, str) or topic not in TOPICS or type(start) is not int or type(end) is not int:
        raise Rejected("invalid_request")
    if not 0 <= start < end <= len(source) or end-start > 180:
        raise Rejected("invalid_selection")
    if (start and source[start-1] not in END) or (end < len(source) and source[end-1] not in END):
        raise Rejected("invalid_selection")
    quote = source[start:end]
    # Never detach a report from quotation, hypothetical or reported framing.
    if (not eligible(topic, quote) or EXCLUDED.search(source) or DIRECTION.search("".join(source.split()))
            or re.search(r"""[「」『』“”‘’"']""", source)):
        raise Rejected("ineligible_selection")
    return quote


def behavior_text_safe(text):
    if not isinstance(text, str):
        return False
    # The A25 extractor excludes example framing and negative Owner preferences.
    # These particular verb phrases describe observed behavior. Check a normalized
    # copy while preserving the exact original text for review and transport.
    checked = unicodedata.normalize("NFKC",text).replace("我观察到你","我注意到你")
    checked = re.sub(r"举例(?=说明|解释|论证|再|子)", "用例子", checked)
    checked = re.sub(r"并没有(?=先问|先询问|先确认|先概括|先总结|回应|倾听)", "没有", checked)
    return assisted_claim.safe(checked)


def category(topic):
    # Existing observations use the bare category. New reports are
    # independent occurrences, including repeated behavior in the same field.
    return re.sub(r"\.[0-9a-f]{64}$", "", topic)


def eligible(topic, text):
    topic = category(topic)
    if topic not in TOPICS or not isinstance(text, str) or not 1 <= len(text) <= 180:
        return False
    normal = unicodedata.normalize("NFKC", text)
    return (behavior_text_safe(normal)
            and not SENSITIVE.search(normal) and not EXCLUDED.search(normal) and not DIRECTION.search("".join(normal.split()))
            and "你" in normal and not re.search(r"[。！？!?;；]", normal.rstrip(END))
            and not normal.endswith(("?", "？")) and bool(re.search(TOPICS[topic][2], normal)))


def report_topics(text):
    """Whole owner statements only. Previewing a match never creates evidence."""
    if not text.startswith(REPORT) or len(text) > 180:
        return ()
    matches = []
    for topic in TOPICS:
        try:
            selection(text, 0, len(text), topic)
        except Rejected:
            continue
        matches.append(topic)
    return tuple(matches)


def command(service, scope, method, req):
    from .history import snapshot_live
    from .identity import new_id, now_ms
    from .memory import VISIBILITY, digest
    from .memory_extractor import Claim, RULES_VERSION, Source, admitted_claim

    db, ledger = service.db, service.memory
    with db:
        if method == "observation_record":
            db.execute("BEGIN IMMEDIATE")
        raw, stamp, evidence = service.source(scope, req["source_event_id"])
        text = raw["content"]
        if not getattr(ledger, "schema_pipeline", False) and admitted_claim(Source(raw["kind"], raw["actor_kind"], text, raw["state"])):
            raise Rejected("source_ineligible")
        snapshot = service.core.store.context_for_turn(raw["operation"])
        if snapshot:
            meta = snapshot[1]
            original = meta.get("cognitive_manifest", meta.get("scope", {}))
            if original.get("permission_version", stamp[0]) != stamp[0]:
                raise Rejected("evidence_unavailable")
        if snapshot and not snapshot_live(service.core.store, *snapshot, recipient=service.core.effective_recipient):
            raise Rejected("evidence_unavailable")
        reply = db.execute("""
            SELECT x.source_event_id,h.content FROM experience_sources x
            JOIN conversation_history h ON h.seq=x.history_seq AND h.operation=x.operation
            WHERE x.operation=? AND h.kind='assistant' AND x.actor_id=? ORDER BY x.history_seq LIMIT 2
        """, (raw["operation"], ledger.identity.get(scope.character_id)["actor_id"])).fetchall()
        if len(reply) != 1 or not reply[0]["content"] or len(reply[0]["content"]) > 8192 or len(text) > 4096:
            raise Rejected("evidence_unavailable")
        review = digest([*scope, raw["source_event_id"], *stamp, text, *tuple(reply[0]), RULES])
        if method == "observation_source":
            matches = report_topics(text)
            return {"text": text, "reply": reply[0]["content"], "review": review,
                    "suggested_topic": matches[0] if len(matches) == 1 else None,
                    "topics": [{"id": key, "field": field, "label": label}
                               for key, (field, label, _) in TOPICS.items()]}
        if req["confirmed"] is not True or req["review"] != review:
            raise Rejected("confirmation_required")
        topic = req["topic"]
        quote = selection(text, req["start"], req["end"], topic)
        owner = ledger.owner_actor()
        eid = evidence["id"] if evidence else new_id()
        if not evidence:
            db.execute("INSERT INTO memory_evidence VALUES (?,?,?,?,?,?,?,?)",
                       (eid, *scope[:2], raw["source_event_id"], stamp[0], VISIBILITY, owner, now_ms()))
            db.execute("INSERT INTO memory_extractions VALUES (?,?,?,?,?,?,?,?,?)",
                       (*scope[:2], eid, None, ledger.extractor.name, ledger.extractor.model, RULES_VERSION, 0, now_ms()))
        if ledger.topic_suppressed(scope[:2], ledger.identity.get(scope.character_id)["actor_id"], topic):
            raise Rejected("evidence_unavailable")
        occurrence = topic + "." + digest(raw["source_event_id"])
        cid = ledger.propose(scope[:2], stamp[0], raw, Claim("fact", "character", occurrence, quote), creator="role_observation")
        if not cid or ledger.candidate(scope[:2], cid)["status"] != "pending":
            raise Rejected("source_already_reviewed")
        db.execute("INSERT INTO role_observations VALUES (?,?,?,?,?,?,?,?,?)",
                   (eid, cid, *scope[:2], owner, req["start"], req["end"], quote, RULES))
        return {"candidate_id": cid, "status": "pending"}
