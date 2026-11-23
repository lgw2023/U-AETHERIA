"""Replaceable reflection boundary. Adapters return a proposal without write access."""
from dataclasses import dataclass
from typing import Protocol

from .growth_signals import OBSERVATIONS, SHARED, Signal


@dataclass(frozen=True)
class ReflectionInput:
    memory_type: str
    topic: str
    content: str
    subject_actor_id: str
    base_persona_version: int
    current_fields: tuple
    evidence_refs: tuple


@dataclass(frozen=True)
class GrowthProposal:
    subject_actor_id: str
    signal: Signal
    confidence: float


class ReflectionAdapter(Protocol):
    name: str
    model: str
    rules_version: str

    def reflect(self, request: ReflectionInput) -> GrowthProposal | None: ...


def admitted_proposal(request):
    if request.memory_type == "summary" and request.topic == "interaction.shared":
        signal = SHARED.get(request.content)
    elif request.memory_type == "fact":
        signal = OBSERVATIONS.get(request.content)
        if signal and request.topic != "growth.observation." + signal.field_id:
            signal = None
    else:
        signal = None
    return GrowthProposal(request.subject_actor_id, signal, 0.5) if signal else None


class LocalChineseReflection:
    name = "local-chinese-reflection"
    model = "none"
    rules_version = "growth-zh-1"

    def reflect(self, request):
        return admitted_proposal(request)
