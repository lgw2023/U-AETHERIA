"""Keep the send-permit clock sealed during a turn; recover plain chat at idle."""
from types import SimpleNamespace
import unittest

from aetheria_m0.core import Core
from aetheria_m0.live import BASE_CATEGORIES, COMBINED_CATEGORIES, MEMORY_CATEGORIES, PERSONA_CATEGORIES
from aetheria_m0.text_authority import IdleTextClock


class IdleTextClockTests(unittest.TestCase):
    def test_backward_clock_step_needs_stable_idle_samples(self):
        clock = IdleTextClock(5_000_000_000)
        clock.observe(1_000_000_000, 6_000_000_000)
        clock.observe(1_500_000_000, 6_442_000_000)
        self.assertEqual(clock.offset, 5_000_000_000)
        clock.observe(1_502_000_000, 6_444_000_000)
        self.assertEqual(clock.offset, 5_000_000_000)
        clock.observe(2_000_000_000, 6_942_000_000)
        self.assertEqual(clock.offset, 4_942_000_000)

    def test_dispatch_retires_unconfirmed_sample(self):
        clock = IdleTextClock(5_000_000_000)
        clock.observe(1_000_000_000, 5_940_000_000)
        clock.dispatch()
        clock.observe(3_000_000_000, 7_940_000_000)
        self.assertEqual(clock.offset, 5_000_000_000)
        clock.observe(3_500_000_000, 8_440_000_000)
        self.assertEqual(clock.offset, 4_940_000_000)

    def test_timed_context_keeps_epoch_anchor(self):
        core = Core.__new__(Core)
        core.preview = False
        core.config = SimpleNamespace(persona_context=False, social_context=False)
        core.text_wall_offset = 5_000_000_000
        core.idle_text_clock = IdleTextClock(4_940_000_000)
        core.live = SimpleNamespace(public={"data_categories": BASE_CATEGORIES})
        self.assertEqual(core.text_clock_anchor(None), 4_940_000_000)
        for categories in (MEMORY_CATEGORIES, PERSONA_CATEGORIES, COMBINED_CATEGORIES):
            core.live = SimpleNamespace(public={"data_categories": categories})
            self.assertEqual(core.text_clock_anchor(1_900_000_000_000), 5_000_000_000)
        core.live = SimpleNamespace(public={"data_categories": BASE_CATEGORIES})
        for flag in ("persona_context", "social_context"):
            setattr(core.config, flag, True)
            self.assertEqual(core.text_clock_anchor(None), 5_000_000_000)
            setattr(core.config, flag, False)
        core.preview = True
        self.assertEqual(core.text_clock_anchor(None), 5_000_000_000)

    def test_composite_uses_stable_idle_offset_only_for_unbounded_text(self):
        from aetheria_m0.text_authority import check_clock
        from aetheria_m0.wire import ProtocolError

        core = Core.__new__(Core)
        core.preview = False
        core.config = SimpleNamespace(persona_context=False, social_context=False)
        core.text_wall_offset = 5_000_000_000
        for categories in (MEMORY_CATEGORIES, PERSONA_CATEGORIES, COMBINED_CATEGORIES):
            core.live = SimpleNamespace(public={"data_categories": categories})
            clock = core.idle_text_clock = IdleTextClock(core.text_wall_offset)
            clock.observe(1_000_000_000, 5_934_000_000)
            with self.assertRaisesRegex(ProtocolError, "clock_discontinuity"):
                check_clock(core, 4_934_000_000, None)
            clock.observe(1_600_000_000, 6_534_000_000)
            clock.dispatch()
            check_clock(core, 4_934_000_000, None)
            with self.assertRaisesRegex(ProtocolError, "clock_discontinuity"):
                check_clock(core, 4_934_000_000, 1_900_000_000_000)
            with self.assertRaisesRegex(ProtocolError, "clock_discontinuity"):
                check_clock(core, 4_883_999_999, None)
            core.config.social_context = True
            with self.assertRaisesRegex(ProtocolError, "clock_discontinuity"):
                check_clock(core, 4_934_000_000, None)
            core.config.social_context = False

    def test_expiry_inherits_assistant_sources_and_hidden_progress_dependency(self):
        from aetheria_m0.text_authority import earliest_expiry
        from unittest.mock import Mock
        from aetheria_m0.wire import ProtocolError

        store = Mock()
        store.db.execute.return_value.fetchone.side_effect = [("op",), (401,)]
        parent = {"expires_at": 580, "included_refs": {"memory": [
            {"progress_sources": [{"memory_id": "anchor", "version": 1}]}]}}
        store.context_for_turn.return_value = (None, {"cognitive_manifest": parent})
        meta = {"cognitive_manifest": {"expires_at": None, "included_refs": {"conversation": [
            {"assistant_included": True, "turn_id": "original"}]}}}
        self.assertEqual(earliest_expiry(store, ("owner", "role", "room"), meta, None), 401)
        store.db.execute.return_value.fetchone.side_effect = [("op",), None]
        with self.assertRaisesRegex(ProtocolError, "handoff_denied"):
            earliest_expiry(store, ("owner", "role", "room"), meta, None)
        self.assertIsNone(earliest_expiry(store, (), {"cognitive_manifest": {"included_refs": {}}}, None))
