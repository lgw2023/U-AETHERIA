from unittest import TestCase
from adapters.loco.r29_events import Binding


def event(state, time, generation=2, **kw):
    return {
        **dict(
            character_id="c",
            conversation_id="thread",
            surface_id="a",
            published=time,
            state=state,
            generation=generation,
            operation="op",
        ),
        **kw,
    }


def sample(time, **kw):
    return {
        **dict(
            time=time,
            open=0.5,
            operation="op",
            generation=2,
            kind="clock",
            playback="2/op",
        ),
        **kw,
    }


def opened():
    b = Binding()
    assert b.accept(event("bound", 0, 1)) == "bind"
    return b


class Mapping(TestCase):
    def test_replay(self):
        def replay():
            b = opened()
            rows = [
                event("queued", 1),
                event("running", 2),
                event("running", 3, semantic_state="speaking"),
                event("running", 4),
                event("completed", 5, audio=0),
                event("completed", 6, audio=0),
            ]
            return [b.accept(e) for e in rows] + [
                b.audio(p)
                for p in [
                    sample(0),
                    sample(0.1),
                    sample(0.1),
                    sample(0.01),
                    sample(0.12),
                    sample(0.2, kind="ended"),
                    sample(0.3),
                ]
            ]

        expected = [
            "attention",
            "wait",
            "text",
            "stale",
            "prepare",
            "stale",
            "stale",
            "start",
            "stale",
            "stale",
            "sample",
            "close",
            "stale",
        ]
        for _ in range(50):
            self.assertEqual(replay(), expected)

    def test_scope_and_generation(self):
        b = opened()
        self.assertEqual(b.accept(event("queued", 1)), "attention")
        for mod in [
            dict(conversation_id="old"),
            dict(character_id="old"),
            dict(surface_id="old"),
            dict(operation="late"),
            dict(generation=True),
            dict(published=0),
        ]:
            self.assertEqual(b.accept(event("running", 2, **mod)), "stale")
        self.assertEqual(b.accept(event("running", 3, 3, operation="second")), "wait")
        self.assertEqual(b.accept(event("completed", 4, audio=0)), "stale")
        self.assertEqual(b.accept(event("bound", 5, 4, character_id="next")), "bind")
        self.assertEqual(b.accept(event("queued", 6, 5)), "stale")
        self.assertEqual(b.accept(event("bound", 7, 1)), "stale")

    def test_cancel_failure_and_text(self):
        for state in ["cancelling", "cancelled", "failed", "unknown", "completed"]:
            b = opened()
            b.accept(event("queued", 1))
            self.assertEqual(b.accept(event(state, 2)), "settle")
            self.assertEqual(b.accept(event("completed", 3, audio=0)), "stale")
            self.assertEqual(b.audio(sample(0.1)), "stale")

    def test_owner_and_late_callbacks(self):
        for reason in ["ended", "cancel", "failed"]:
            b = opened()
            b.accept(event("running", 1))
            b.accept(event("completed", 2, audio=1))
            for kw in [
                dict(open=float("nan")),
                dict(open=2),
                dict(operation="other"),
                dict(generation=1),
                dict(playback="1/op"),
                dict(kind="Speech"),
            ]:
                self.assertEqual(b.audio(sample(0.1, **kw)), "stale")
            self.assertEqual(b.audio(sample(0.1, kind=reason)), "close")
            self.assertEqual(b.audio(sample(0.2)), "stale")
            b.accept(event("queued", 3, 3, operation="other"))
            b.accept(event("completed", 4, 3, operation="other", audio=1))
            self.assertEqual(b.audio(sample(0.3, kind="ended")), "stale")
            self.assertEqual(
                b.audio(
                    sample(0.01, playback="3/other", generation=3, operation="other")
                ),
                "start",
            )
            b.invalidate()
            self.assertEqual(
                b.audio(
                    sample(0.05, playback="3/other", generation=3, operation="other")
                ),
                "stale",
            )

    def test_hidden_is_not_a_queue(self):
        b = opened()
        b.hidden = True
        self.assertEqual(b.accept(event("queued", 1)), "suppressed")
        b.hidden = False
        self.assertEqual(b.accept(event("running", 2)), "stale")
        self.assertEqual(b.accept(event("completed", 3, audio=0)), "stale")
