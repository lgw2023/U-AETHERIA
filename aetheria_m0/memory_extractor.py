"""Local Chinese extraction and the Core's narrow evidence-validation rules."""
from dataclasses import dataclass
import re
from typing import Protocol

from .growth_signals import OBSERVATIONS
from .social_signals import DAILY_ALIASES, relationship_claim

RULES_VERSION = "zh-explicit-4"
LEGACY_RULES = {"zh-fixture-1", "zh-fixture-2", "zh-fixture-3"}
DRINKS = ("咖啡", "茶", "绿茶", "红茶", "水", "牛奶", "豆浆", "可可")
DAYS = tuple("周" + day for day in "一二三四五六日")
ACTIVITIES = ("读书计划", "散步", "拼图")
ROLES = ("陪伴者", "学习伙伴")
SENSITIVE = re.compile(r"身份证|护照|住址|银行卡|密码|口令|密钥|电话号码|联系电话|联系方式|手机号|邮箱|病历|诊断|性取向|病史|过敏|"
                       r"药物|宗教|政治|收入|病情|\d{5}|@")
THIRD_PERSON = re.compile(r"(?:我(?:的)?(?:同事|朋友|家人)|他|她)喜欢(" + "|".join(DRINKS) + r")")


@dataclass(frozen=True)
class Source:
    kind: str
    actor_kind: str
    text: str
    state: str | None


@dataclass(frozen=True)
class Claim:
    memory_type: str
    subject_kind: str
    topic: str
    content: str
    sensitivity: str = "ordinary"
    explicit_request: bool = False


class Extractor(Protocol):
    name: str
    model: str

    def extract(self, source: Source) -> Claim | None: ...


def admitted_claim(source, rules_version=RULES_VERSION):
    """Closed, synthetic vocabulary. No arbitrary raw text may become a Candidate."""
    if source.kind == "tool_result" and source.actor_kind == "agent" and source.state == "succeeded":
        return Claim("summary", "character", "interaction.tool", "已验证的受控工具交互")
    text = source.text.strip().rstrip("。！!").strip()
    if source.kind == "assistant" and source.actor_kind == "character":
        result = re.fullmatch(r"我猜(?:用户|你)喜欢(" + "|".join(DRINKS) + r")", text)
        if result:
            return Claim("reflection", "owner", "preference.drink", "角色推测偏好：" + result[1])
        result = re.fullmatch(r"我把自己看作(" + "|".join(ROLES) + r")", text)
        if result:
            return Claim("model", "character", "self.role", "角色自述定位：" + result[1])
        return None
    if source.kind != "user" or source.actor_kind != "owner":
        return None
    prefix = re.match(r"(?:请)?记住[，,:：]?\s*", text)
    explicit = prefix is not None
    if prefix:
        text = text[prefix.end():]
    if rules_version == RULES_VERSION:
        text = DAILY_ALIASES.get(text, text)
    elif rules_version not in LEGACY_RULES:
        return None
    relation = relationship_claim(text)
    if relation:
        # A closed fixture can include a Core-generated Actor ID. Memory checks
        # that exact identity before it materializes any link or candidate.
        return Claim("summary", *relation, text, explicit_request=explicit)
    if SENSITIVE.search(text):
        return Claim("fact", "unknown", "restricted", "受限内容已省略", "restricted", explicit)
    if text in OBSERVATIONS:
        return Claim("fact", "character", "growth.observation." + OBSERVATIONS[text].field_id,
                     text, explicit_request=explicit)
    match = re.fullmatch(r"我(?:现在)?喜欢(" + "|".join(DRINKS) + r")", text)
    if match:
        return Claim("fact", "owner", "preference.drink", "喜欢：" + match[1], explicit_request=explicit)
    match = THIRD_PERSON.fullmatch(text)
    if match:
        return Claim("fact", "external", "preference.drink", "喜欢：" + match[1], explicit_request=explicit)
    match = re.fullmatch(r"我的工作日是(" + "|".join(DAYS) + r")", text)
    if match:
        return Claim("fact", "owner", "schedule.workday", "工作日：" + match[1], explicit_request=explicit)
    match = re.fullmatch(r"(?:我们|我和你)完成了(" + "|".join(ACTIVITIES) + r")", text)
    if match:
        return Claim("summary", "character", "interaction.shared", "共同完成：" + match[1], explicit_request=explicit)
    return None


class LocalChineseExtractor:
    name = "local-chinese-rules"
    model = "none"

    def extract(self, source):
        return admitted_claim(source)


def allowed_edit(memory_type, topic, content):
    # A reviewer may correct a known value, never change type or bypass the gate.
    allowed = {
        ("fact", "preference.drink"): ("喜欢：", DRINKS),
        ("fact", "schedule.workday"): ("工作日：", DAYS),
        ("summary", "interaction.shared"): ("共同完成：", ACTIVITIES),
        ("summary", "interaction.tool"): ("", ("已验证的受控工具交互",)),
        ("reflection", "preference.drink"): ("角色推测偏好：", DRINKS),
        ("model", "self.role"): ("角色自述定位：", ROLES),
    }
    if memory_type == "fact" and isinstance(content, str) and content in OBSERVATIONS:
        return topic == "growth.observation." + OBSERVATIONS[content].field_id
    if memory_type == "summary" and isinstance(content, str):
        relation = relationship_claim(content)
        if relation:
            return topic == relation[1]
    prefix, values = allowed.get((memory_type, topic), ("", ()))
    return isinstance(content, str) and any(content == prefix + value for value in values)
