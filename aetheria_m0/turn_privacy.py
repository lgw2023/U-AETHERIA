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
