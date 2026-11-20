import sqlite3
import unittest

from reference_core import Conflict, NotAuthorized, ReferenceCore


class ReferenceCoreInvariantTests(unittest.TestCase):
    def setUp(self):
        self.core = ReferenceCore()
        self.core.create_owner("owner-1")
        self.core.create_owner("owner-2")
        self.core.create_character("owner-1", "character-1")
        self.core.create_character("owner-2", "character-2")
        self.core.create_actor("owner-1", "actor-1")
        self.core.create_actor("owner-2", "actor-2")

    def test_memory_rejects_cross_owner_actor(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.core.add_memory(
                "owner-1", "character-1", "memory-1", "actor-2", "private fact"
            )

    def test_memory_correction_is_versioned_and_forget_removes_context(self):
        self.core.add_memory(
            "owner-1", "character-1", "memory-1", "actor-1", "likes tea"
        )
        self.assertEqual(
            self.core.correct_memory(
                "owner-1", "character-1", "memory-1", 1, "likes coffee"
            ),
            2,
        )
        with self.assertRaises(Conflict):
            self.core.correct_memory(
                "owner-1", "character-1", "memory-1", 1, "stale overwrite"
            )
        self.assertEqual(
            self.core.memory_context("owner-1", "character-1"), ["likes coffee"]
        )
        self.core.forget_memory(
            "owner-1", "character-1", "memory-1", "user requested"
        )
        self.assertEqual(self.core.memory_context("owner-1", "character-1"), [])

    def test_persona_core_field_is_not_auto_mutable(self):
        self.core.init_persona(
            "owner-1",
            "character-1",
            {
                "core_value": ("user_only", "kind"),
                "curiosity": ("auto_with_evidence", "gardening"),
            },
        )
        with self.assertRaises(NotAuthorized):
            self.core.apply_persona_candidate(
                "owner-1", "character-1", "core_value", "ruthless", 1, "reflection", ["evidence-1"]
            )
        self.assertEqual(
            self.core.apply_persona_candidate(
                "owner-1", "character-1", "curiosity", "botany", 1, "reflection", ["evidence-1"]
            ),
            2,
        )

    def test_persona_lock_and_stale_candidate_are_rejected(self):
        self.core.init_persona(
            "owner-1", "character-1", {"habit": ("auto_with_evidence", "tea")}
        )
        self.core.set_field_lock("owner-1", "character-1", "habit", True)
        with self.assertRaises(NotAuthorized):
            self.core.apply_persona_candidate(
                "owner-1", "character-1", "habit", "coffee", 1, "reflection", ["evidence-1"]
            )
        self.core.set_field_lock("owner-1", "character-1", "habit", False)
        self.core.apply_persona_candidate(
            "owner-1", "character-1", "habit", "coffee", 1, "user"
        )
        with self.assertRaises(Conflict):
            self.core.apply_persona_candidate(
                "owner-1", "character-1", "habit", "tea", 1, "reflection", ["evidence-2"]
            )

    def test_relationship_event_is_idempotent(self):
        first = self.core.apply_relationship_event(
            "owner-1", "character-1", "actor-1", "trust", "event-1", 5
        )
        replay = self.core.apply_relationship_event(
            "owner-1", "character-1", "actor-1", "trust", "event-1", 5
        )
        self.assertEqual(first, 5)
        self.assertEqual(replay, 5)

    def test_relationship_value_does_not_grant_consent(self):
        self.core.apply_relationship_event(
            "owner-1", "character-1", "actor-1", "intimacy", "event-2", 100
        )
        self.assertFalse(
            self.core.consent_is_granted(
                "owner-1", "character-1", "actor-1", "adult-interaction"
            )
        )

    def test_consent_revocation_blocks_following_use(self):
        self.core.grant_consent(
            "owner-1", "character-1", "actor-1", "adult-interaction", 1
        )
        self.assertTrue(
            self.core.consent_is_granted(
                "owner-1", "character-1", "actor-1", "adult-interaction"
            )
        )
        self.core.revoke_consent(
            "owner-1", "character-1", "actor-1", "adult-interaction", 1
        )
        self.assertFalse(
            self.core.consent_is_granted(
                "owner-1", "character-1", "actor-1", "adult-interaction"
            )
        )

    def test_permission_version_rejects_late_observation(self):
        self.core.set_permission("owner-1", "screen", 1, "granted")
        self.core.set_permission("owner-1", "screen", 2, "revoked")
        with self.assertRaises(NotAuthorized):
            self.core.record_observation(
                "owner-1", "obs-late", "screen", 1, "late screenshot summary"
            )

    def test_goal_is_proposed_until_explicitly_accepted(self):
        self.core.create_goal(
            "owner-1", "character-1", "goal-1", "external_action"
        )
        self.assertEqual(
            self.core.goal_status("owner-1", "character-1", "goal-1"), "proposed"
        )
        self.core.accept_goal("owner-1", "character-1", "goal-1")
        self.assertEqual(
            self.core.goal_status("owner-1", "character-1", "goal-1"), "active"
        )


    def test_auto_persona_evolution_requires_evidence(self):
        self.core.init_persona(
            "owner-1", "character-1", {"habit": ("auto_with_evidence", "tea")}
        )
        with self.assertRaises(NotAuthorized):
            self.core.apply_persona_candidate(
                "owner-1", "character-1", "habit", "coffee", 1, "reflection"
            )

    def test_memory_context_isolated_between_characters(self):
        self.core.create_character("owner-1", "character-2")
        self.core.add_memory(
            "owner-1", "character-1", "memory-a", "actor-1", "private to A"
        )
        self.core.add_memory(
            "owner-1", "character-2", "memory-b", "actor-1", "private to B"
        )
        self.assertEqual(
            self.core.memory_context("owner-1", "character-1"), ["private to A"]
        )
        self.assertEqual(
            self.core.memory_context("owner-1", "character-2"), ["private to B"]
        )


if __name__ == "__main__":
    unittest.main()
