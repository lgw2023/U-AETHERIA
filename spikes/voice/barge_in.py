"""Explicit opt-in barge-in linkage between V03 confirmed speech onset and a
matching V02 playback generation.

Default is disabled. The controller never decides dialogue/character policy and
never interrupts by business turn_id: the caller must explicitly bind an input
generation to a V02 playback_id, and only a VAD-confirmed speech_start event
from that exact input generation may trigger one interrupt on that exact
playback generation.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

from audio_input import VadEvent
from voice_engine import PlaybackEngine

_SAFE_REASON_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


@dataclass(frozen=True)
class BargeInBinding:
    binding_generation: int
    input_generation: int
    playback_id: int


@dataclass(frozen=True)
class BargeInResult:
    action: str  # "interrupted" | "noop" | "ignored"
    reason: str
    binding_generation: Optional[int] = None
    input_generation: Optional[int] = None
    playback_id: Optional[int] = None
    utterance_id: Optional[int] = None
    interrupt_returned: bool = False


class BargeInController:
    """One-shot, explicitly armed input-onset -> playback interrupt bridge."""

    def __init__(
        self,
        playback_engine: PlaybackEngine,
        *,
        enabled: bool = False,
        reason: str = "barge_in",
    ) -> None:
        if not callable(getattr(playback_engine, "interrupt", None)):
            raise TypeError("playback_engine must provide interrupt()")
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        if not isinstance(reason, str) or not _SAFE_REASON_RE.match(reason):
            raise ValueError("reason must be a short safe token")
        self._engine = playback_engine
        self._enabled = enabled
        self._reason = reason
        self._next_binding_generation = 1
        self._binding: Optional[BargeInBinding] = None
        self._binding_triggered = False
        self._closed = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def binding(self) -> Optional[BargeInBinding]:
        return self._binding

    @property
    def binding_triggered(self) -> bool:
        return self._binding_triggered

    def set_enabled(self, enabled: bool) -> None:
        if self._closed:
            raise RuntimeError("barge-in controller is closed")
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        self._enabled = enabled

    def arm(self, *, input_generation: int, playback_id: int) -> BargeInBinding:
        """Bind an external input generation to a specific V02 playback_id.

        Arming replaces/invalidates any previous binding, so late events using
        the old binding token are rejected even if a business ID is reused.
        """

        if self._closed:
            raise RuntimeError("barge-in controller is closed")
        if not isinstance(input_generation, int) or isinstance(input_generation, bool):
            raise ValueError("input_generation must be an integer")
        if (
            not isinstance(playback_id, int)
            or isinstance(playback_id, bool)
            or playback_id <= 0
        ):
            raise ValueError("playback_id must be a positive integer")
        binding = BargeInBinding(
            binding_generation=self._next_binding_generation,
            input_generation=input_generation,
            playback_id=playback_id,
        )
        self._next_binding_generation += 1
        self._binding = binding
        self._binding_triggered = False
        return binding

    def disarm(self) -> None:
        self._binding = None
        self._binding_triggered = False

    def _result(
        self,
        action: str,
        reason: str,
        *,
        binding: Optional[BargeInBinding],
        event: Optional[VadEvent],
        interrupt_returned: bool = False,
    ) -> BargeInResult:
        return BargeInResult(
            action=action,
            reason=reason,
            binding_generation=binding.binding_generation if binding else None,
            input_generation=binding.input_generation if binding else None,
            playback_id=binding.playback_id if binding else None,
            utterance_id=event.utterance_id if event is not None else None,
            interrupt_returned=interrupt_returned,
        )

    def on_vad_event(
        self,
        binding: BargeInBinding,
        event: VadEvent,
    ) -> BargeInResult:
        if not isinstance(binding, BargeInBinding):
            raise TypeError("binding must be a BargeInBinding")
        if not isinstance(event, VadEvent):
            raise TypeError("event must be a VadEvent")
        if self._closed:
            return self._result(
                "ignored", "closed", binding=self._binding, event=event
            )
        current = self._binding
        if current is None or binding != current:
            return self._result(
                "ignored", "stale_binding", binding=binding, event=event
            )
        if event.input_generation != binding.input_generation:
            return self._result(
                "ignored",
                "input_generation_mismatch",
                binding=binding,
                event=event,
            )
        if event.type != "speech_start":
            return self._result(
                "ignored", "not_confirmed_speech_start", binding=binding, event=event
            )
        if self._binding_triggered:
            return self._result(
                "ignored", "already_triggered", binding=binding, event=event
            )
        # Consume the one-shot binding even while disabled, so enabling later
        # cannot act on a stale/late onset callback from this binding.
        self._binding_triggered = True
        if not self._enabled:
            return self._result(
                "ignored", "disabled", binding=binding, event=event
            )
        interrupted = bool(
            self._engine.interrupt(self._reason, playback_id=binding.playback_id)
        )
        if interrupted:
            return self._result(
                "interrupted",
                "interrupted",
                binding=binding,
                event=event,
                interrupt_returned=True,
            )
        return self._result(
            "noop",
            "playback_not_active",
            binding=binding,
            event=event,
            interrupt_returned=False,
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.disarm()
