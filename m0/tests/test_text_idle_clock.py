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
        self.assertEqual(core.text_clock_offset, 4_940_000_000)
        for categories in (MEMORY_CATEGORIES, PERSONA_CATEGORIES, COMBINED_CATEGORIES):
            core.live = SimpleNamespace(public={"data_categories": categories})
            self.assertEqual(core.text_clock_offset, 5_000_000_000)
        core.live = SimpleNamespace(public={"data_categories": BASE_CATEGORIES})
        for flag in ("persona_context", "social_context"):
            setattr(core.config, flag, True)
            self.assertEqual(core.text_clock_offset, 5_000_000_000)
            setattr(core.config, flag, False)
        core.preview = True
        self.assertEqual(core.text_clock_offset, 5_000_000_000)
