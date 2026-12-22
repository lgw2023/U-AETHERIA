"""Explicit per-message restrictions. They never confer permission or erase earlier records."""
import re
import unicodedata

_START = r"(?:^|[。!?,:;、])(?:栖光,?)?(?:请你?|麻烦你?)?"
_THIS = r"(?:这(?:一)?(?:条(?:消息)?|句(?:话)?|段(?:话)?|件事|次|轮))"
_END = r"(?:了|吧)?(?:$|[。!?,:;、])"
_LOCAL = re.compile(
    rf"{_START}(?:(?:{_THIS})?(?:只(?:留|存|放)在本(?:机|地)|仅限本(?:机|地))|"
    rf"(?:{_THIS})?(?:不要|别|不许|不能|禁止)(?:把{_THIS})?(?:上云|上传|发给模型|送给模型|发到云端|发送给模型)){_END}"
)
_ONCE = re.compile(
    rf"{_START}(?:(?:{_THIS})?(?:只聊一次|只聊这一次|只用于这次对话|只在这轮聊)|"
    rf"(?:{_THIS})?(?:别|不要|不用|不许)(?:把{_THIS})?(?:记住|记下来|记到记忆里|记入记忆|存入记忆|记)(?:{_THIS})?){_END}"
)


def compact(text):
    return "。".join("".join(line.split()) for line in unicodedata.normalize("NFKC", text).splitlines())


def local_only(text):
    return bool(_LOCAL.search(compact(text)))


def private(text):
    normalized = compact(text)
    return bool(_ONCE.search(normalized) or _LOCAL.search(normalized))


def local_receipt(scope):
    return "这条只留在本机聊天记录里，没有发给模型，也不用于记忆提取。"


# Apply the restriction to a whole turn, before clause splitting. An old
# reply or persona can repeat the same fact even without the memory block.
CURRENT_ONLY = re.compile(
    r"只(?:看|读|用|根据|依据|参考|考虑)(?:这|本|当前)(?:一)?(?:条|句|段|轮|次|消息|输入)|"
    r"(?:别|不要|不用|不许|禁止|无需|不能)(?:再|去)?(?:调取?|调用|使用|用|读取?|查[看询]?|翻|搜[索]?|检索|参考|带上?|依赖|关联|回忆)"
    r"[^，。！？；]{0,16}(?:记忆|记录|历史|偏好|往事|以前|之前|过去|上下文|聊天|旧消息)|"
    r"(?:别|不要|不许|禁止)(?:把|将)?[^，。！？；]{0,16}(?:偏好|记忆|历史|记录|过去|之前|聊天|上下文)"
    r"[^，。！？；]{0,12}(?:发给|发送|传给|上传|交给|提供给|告诉|带给|给模型)|"
    r"(?:先别查|不谈个人|别翻|不要翻|不用翻)"
)


def current_only(text):
    return private(text) or bool(CURRENT_ONLY.search("".join(text.split())))


# Machine credential syntax is independent of the action/extraction policy.
_CREDENTIAL = re.compile(r"(?i)(?:api[ _.-]?key|access[ _.-]?token|bearer|password|secret|token|private[ _-]?key|sk-[a-z0-9_-]{8,})")


def sensitive_turn(text, *, assistant=False, calendar_literal=None):
    """Do not reuse a sensitive exchange as background in later live requests."""
    from .memory_extractor import SENSITIVE
    from .local_disclosure import disclosure
    normalized = compact(text)
    joined = "".join(c for c in normalized if c.isalnum())
    # Unicode digits, including spelled-out numeric contact details.
    digits = "".join("0" if c.isnumeric() else c for c in joined)
    contact = "电话" in joined and ("000" in digits or any(c.isdecimal() for c in joined))
    # Preserve every check against the original message. Only the digit
    # join may use an independently corroborated calendar separator.
    if assistant and calendar_literal:
        joined = "".join(c for c in normalized.replace(calendar_literal, "D") if c.isalnum())
    return bool(contact or SENSITIVE.search(normalized) or SENSITIVE.search(joined) or _CREDENTIAL.search(normalized)
                or disclosure(normalized, assistant=assistant) or any(
        word in joined for word in ("门禁", "验证码", "私密", "工资", "薪资", "确诊", "药量", "性病", "自残", "癌症")))


def isolation(text, *, assistant=False):
    """Return only a fixed reason. Never attribute assistant prose to the owner."""
    from .full_message_claim import DIALOGUE_PRIVATE
    if current_only(text):
        return "current_only"
    if sensitive_turn(text, assistant=assistant):
        return "sensitive"
    if DIALOGUE_PRIVATE.search(compact(text)):
        return "restricted"


def corroborated_date(owner, reply, spoken):
    """Only for user-side discovery. Never authorize reuse of the reply.

    Punctuation folding joins an ISO day into eight digits. Require an
    independently resolved, shared calendar expression at the source clock.
    Reject every additional digit and run all restrictions on the remainder.
    """
    from .plan_calendar import source_destination
    if "-" not in reply or not any(c.isdecimal() for c in reply):
        return False
    try:
        result = source_destination(owner, spoken)
        if not result:
            return False
        token, midnight = result
        day = midnight.date().isoformat()
    except (ValueError, TypeError, OverflowError, OSError):
        return False
    before, found, after = reply.partition(day)
    if (not found or reply.count(token) != 1 or any(c.isdecimal() for c in before + after)
            or before[-1:].isalnum() or after[:1].isalnum()):
        return False
    from .full_message_claim import DIALOGUE_PRIVATE
    return (not DIALOGUE_PRIVATE.search(compact(reply))
            and not sensitive_turn(reply, assistant=True, calendar_literal=day)
            and isolation(before + after, assistant=True) is None)


def exchange(owner, reply, *, observe=False, discovery_at=None):
    # Owner veto is unconditional and dominates both directions.
    reason = isolation(owner)
    side = "user"
    if not reason:
        side = "assistant"
        reason = isolation(reply, assistant=True)
        if (reason == "sensitive" and discovery_at is not None
                and corroborated_date(owner, reply, discovery_at)):
            return None
    if observe and reason:
        from .growth_metrics import emit
        emit(lane="privacy", side=side, reason=reason, user_isolated=int(side == "user"),
             assistant_isolated=int(side == "assistant"))
    return side if reason else None
