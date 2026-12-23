"""Closed local fixture signals. Production dimensions and decay are undecided."""
from dataclasses import dataclass
import re
from typing import Protocol


RELATIONSHIP_STATEMENTS = {
    "我们共同核对了分工并各自兑现约定": "joint_followthrough",
    "我们自愿分享了旅行回忆": "voluntary_sharing",
}
EXTERNAL_STATEMENT = re.compile(r"我记录对象\[([0-9a-f]{32})\]和你一起核对了拼图步骤")


@dataclass(frozen=True)
class Proposal:
    subject: str
    dimension: str
    signal: str
    reason: str


def shared_topic(topic):
    return topic in ("relationship.joint_followthrough", "relationship.voluntary_sharing", "interaction.shared")


def relationship_claim(text):
    if text in RELATIONSHIP_STATEMENTS:
        return "owner", "relationship." + RELATIONSHIP_STATEMENTS[text]
    external = EXTERNAL_STATEMENT.fullmatch(text)
    if external:
        return "external", "relationship.external." + external[1]
    return None


def relationship_proposal(memory, dimension):
    content = memory["content"]
    claim = relationship_claim(content)
    if memory["memory_type"] != "summary" or not claim or claim[1] != memory["topic"]:
        return None
    subject = memory["subject_actor_id"]
    if claim[0] == "external":
        if memory["topic"].rsplit(".", 1)[-1] != subject or dimension != "familiarity":
            return None
        return Proposal(subject, dimension, "shared_checklist", "两次经审核的记录描述该对象参与核对拼图步骤。")
    if content in RELATIONSHIP_STATEMENTS:
        if content.startswith("我们共同") and dimension == "familiarity":
            return Proposal(subject, dimension, "shared_coordination", "两次共同核对分工，提供了了解协作方式的经历。")
        if content.startswith("我们共同") and dimension == "trust":
            return Proposal(subject, dimension, "observed_followthrough", "两次共同经历记录了双方履行明确分工。")
        if content.startswith("我们自愿") and dimension == "intimacy":
            return Proposal(subject, dimension, "voluntary_sharing", "两次记录描述双方自愿分享回忆，有效范围为已观察的经历。")
    return None


def emotion_proposal(memory):
    if (memory["memory_type"], memory["topic"]) != ("summary", "interaction.shared"):
        return None
    signal = {"共同完成：散步": "settled", "共同完成：读书计划": "engaged"}.get(memory["content"])
    if signal:
        return Proposal(memory["subject_actor_id"], "character_affect", signal, "模拟角色对已审核共同经历的短期反应。")
    return None


class SocialAdapter(Protocol):
    name: str
    model: str
    rules_version: str

    def relationship(self, memory: dict, dimension: str) -> Proposal | None: ...
    def emotion(self, memory: dict) -> Proposal | None: ...


class LocalSocialAdapter:
    name = "local-chinese-social"
    model = "none"
    rules_version = "social-zh-1"

    relationship = staticmethod(relationship_proposal)
    emotion = staticmethod(emotion_proposal)


# These whole-statement aliases map onto the exact reviewed v1 meanings.
# Keep punctuation and prefixes under the same extractor gate as v1.
DAILY_ALIASES = {
    "我们一起核对了分工，也都完成了约定的任务": "我们共同核对了分工并各自兑现约定",
    "我们核对过分工，也都按约定完成了任务": "我们共同核对了分工并各自兑现约定",
    "我们都愿意分享这次旅行的回忆": "我们自愿分享了旅行回忆",
    "我们一起完成了阅读计划": "我们完成了读书计划",
    "我和你一起完成了读书计划": "我们完成了读书计划",
    "我们一起散完了步": "我们完成了散步",
}
DAILY_POLICY = "local-companion-hold-v1"
DAILY_TTL = 30 * 60_000


class DailySocialAdapter(LocalSocialAdapter):
    rules_version = "social-zh-2"


class EmotionDecay(Protocol):
    def project(self, signal: str, elapsed: int, duration: int) -> dict: ...


class HoldWindow:
    def project(self, signal, elapsed, duration):
        return {"state": signal, "precision": "coarse"} if elapsed < duration else {"state": "unknown", "precision": "unknown"}


class FadeWindow:
    def project(self, signal, elapsed, duration):
        if elapsed >= duration:
            return {"state": "unknown", "precision": "unknown"}
        if elapsed * 2 >= duration:
            return {"state": "fading", "precision": "low"}
        return {"state": signal, "precision": "coarse"}


TEST_WINDOWS = {"window_hold": HoldWindow(), "window_fade": FadeWindow()}


def emotion_style(state, precision):
    """Render only the closed states of the existing character decay policies."""
    if (state, precision) == ("fading", "low"):
        intensity = "low"
    elif state in ("engaged", "settled") and precision == "coarse":
        intensity = "moderate"
    else:
        return None
    return dict(state=state, intensity=intensity, reason_tag="reviewed_shared_activity")
