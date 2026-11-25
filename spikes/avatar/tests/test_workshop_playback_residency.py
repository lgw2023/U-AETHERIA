from copy import deepcopy
from collections import deque
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from pet.workshop_playback_residency import (
    Journal, ResourceTrend, TraceLedger, parse_process_sample, parser, sample_process,
    saved_summary, source_provenance, verify_clip, verify_completion, verify_static,
    EXPRESSIONS, NATIVE_CAPTURE_ENV, SYSTEM_MOTION_FIXTURE_ENV, failure_diagnostics, main,
    renderer_fixture_environment, run, validate_fixture_input, verify_preflight, window_status,
)


def event(seq, at, kind="static", selection="待机", frame=0, key="portrait", playback=1):
    return {"seq": seq, "at_ms": at, "event": kind, "selection": selection,
            "frame": frame, "image_key": key, "playback_id": playback}


def snapshot(events, captured=100, selection="待机"):
    return {"events": events, "capacity": 256, "dropped": 0,
            "captured_at_ms": captured, "cached_images": 29, "expression_images": 8,
            "state": {"selection": selection, "frame": 0, "playing": False},
            "active_timers": False}


def warmed_ledger():
    result = TraceLedger()
    result.accept(snapshot([event(1, 0)]), warmup=True)
    return result


class ProcessResources(unittest.TestCase):
    def test_parse_only_the_expected_renderer(self):
        self.assertEqual(parse_process_sample("  71  12.3  153600\n", 71),
                         {"pid": 71, "cpu_percent": 12.3, "rss_mib": 150})
        for raw in ("", "72 2.0 10", "71 nan 10", "71 inf 10", "71 -2 10",
                    "71 2 -10", "71 2.0 1.5", "71 2 10 extra", "71 2 10\n72 3 20"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_process_sample(raw, 71)

    def test_sampler_queries_one_pid_without_process_inventory(self):
        with patch("pet.workshop_playback_residency.subprocess.check_output", return_value="71 2.0 1024") as ps:
            self.assertEqual(sample_process(71)["rss_mib"], 1)
        self.assertEqual(ps.call_args.args[0], ["ps", "-p", "71", "-o", "pid=,pcpu=,rss="])
        self.assertEqual(ps.call_args.kwargs["timeout"], 5)

    def test_online_trend_retains_real_units_and_does_not_create_a_leak_verdict(self):
        trend = ResourceTrend()
        for index in range(10000):
            trend.add({"elapsed_seconds": index * 5, "rss_mib": 100 + index / 10,
                       "cpu_percent": 4 + index % 3, "pid": 71})
        result = trend.summary()
        self.assertEqual(result["sample_count"], 10000)
        self.assertEqual(result["first"]["elapsed_seconds"], 0)
        self.assertEqual(result["last"]["elapsed_seconds"], 49995)
        self.assertAlmostEqual(result["rss_mib"]["last_minus_first"], 999.9)
        self.assertAlmostEqual(result["rss_mib"]["linear_slope_mib_per_hour"], 72)
        self.assertEqual(result["cpu_percent"]["min"], 4)
        self.assertEqual(result["cpu_percent"]["max"], 6)
        self.assertNotIn("passed", result)
        self.assertNotIn("leak_free", result)

    def test_invalid_or_nonincreasing_resource_samples_are_rejected(self):
        trend = ResourceTrend()
        trend.add({"elapsed_seconds": 1, "rss_mib": 10, "cpu_percent": 1})
        for sample in ({"elapsed_seconds": 1, "rss_mib": 10, "cpu_percent": 1},
                       {"elapsed_seconds": 2, "rss_mib": float("inf"), "cpu_percent": 1},
                       {"elapsed_seconds": 2, "rss_mib": 10, "cpu_percent": -1}):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                trend.add(sample)


class NativeResidencyEvidence(unittest.TestCase):
    def test_preflight_exposes_motion_policy_instead_of_silent_selection_timeout(self):
        window = {"native_portrait": True, "visible": True, "occluded": False,
                  "motion_allowed": True, "system_reduce_motion": False,
                  "user_reduce_motion": False, "paused": False}
        options = {"clips": [{"name": "向下行走"}]}
        menu = {"角色动作": {"待机": True, "向下行走": True},
                "角色表情": dict.fromkeys(["待机", *EXPRESSIONS], True)}
        verify_preflight(window, menu, options)
        reduced = {**window, "motion_allowed": False, "system_reduce_motion": True}
        disabled = {**menu, "角色动作": {"待机": True, "向下行走": False}}
        with self.assertRaisesRegex(RuntimeError, '"system_reduce_motion": true'):
            verify_preflight(reduced, disabled, options)
        with self.assertRaisesRegex(RuntimeError, "向下行走"):
            verify_preflight(window, {**menu, "角色动作": {}}, options)
        fixture = {**window, "system_reduce_motion": True,
                   "effective_system_reduce_motion": False, "system_motion_input": "fixture"}
        verify_preflight(fixture, menu, options, fixture_system_reduce_motion="off")
        self.assertTrue(window_status(fixture)["system_reduce_motion"])
        self.assertFalse(window_status(fixture)["effective_system_reduce_motion"])
        self.assertEqual(window_status(fixture)["system_motion_input"], "fixture")
        with self.assertRaisesRegex(RuntimeError, "fixture was not applied"):
            verify_preflight(fixture, menu, options, fixture_system_reduce_motion="on")
        with self.assertRaisesRegex(RuntimeError, "fixture was not applied"):
            verify_preflight({**fixture, "system_motion_input": "workspace"}, menu, options,
                             fixture_system_reduce_motion="off")

    def test_failure_diagnostics_observe_window_and_trace_without_retrying_motion(self):
        runtime = SimpleNamespace(sequence=10, actions=deque())
        process = SimpleNamespace(poll=lambda: None, returncode=None)
        state = {"kind": "window", "event": "inspect", "motion_allowed": False,
                 "system_reduce_motion": True}
        trace = {"kind": "workshop_trace", "snapshot": snapshot([])}
        probe = SimpleNamespace(runtime=runtime, process=process,
                                wait=Mock(side_effect=[state, trace]))
        summary = {}
        with self.assertRaisesRegex(ValueError, "original failure"):
            with failure_diagnostics(probe, summary):
                raise ValueError("original failure")
        self.assertEqual(list(runtime.actions), ["inspect", "inspect_workshop_trace"])
        self.assertTrue(summary["failure_diagnostics"]["window"]["system_reduce_motion"])
        self.assertEqual(summary["failure_diagnostics"]["workshop_trace"], trace["snapshot"])
        for call, row in zip(probe.wait.call_args_list, (state, trace)):
            self.assertTrue(call.args[0](row))
            self.assertEqual(call.kwargs["timeout"], 3)

    def test_unresponsive_renderer_diagnostic_preserves_original_error_and_stops(self):
        runtime = SimpleNamespace(sequence=10, actions=deque())
        process = SimpleNamespace(poll=lambda: None, returncode=None)
        probe = SimpleNamespace(runtime=runtime, process=process,
                                wait=Mock(side_effect=TimeoutError("no response")))
        summary = {}
        with self.assertRaisesRegex(ValueError, "original failure"):
            with failure_diagnostics(probe, summary):
                raise ValueError("original failure")
        self.assertEqual(list(runtime.actions), ["inspect"])
        self.assertEqual(summary["failure_diagnostics"]["unanswered_probe"], "inspect")
        self.assertEqual(summary["failure_diagnostics"]["error"]["type"], "TimeoutError")

    def test_cross_drain_sequence_and_cache_checks_allow_quiet_intervals(self):
        ledger = warmed_ledger()
        quiet = snapshot([], captured=120)
        quiet.update(poll={"reads": 0, "in_flight": 0}, pet_panels=1, follow_timer=False)
        ledger.accept(quiet)
        ledger.accept(snapshot([event(2, 130)], captured=200))
        self.assertEqual(ledger.summary()["validated_snapshots"], 3)
        self.assertEqual(ledger.summary()["validated_events"], 2)
        self.assertEqual(ledger.summary()["last_native_sequence"], 2)

    def test_missing_trace_changed_cache_and_clock_regression_fail(self):
        valid = snapshot([event(2, 150)], captured=200)
        faults = (("dropped", 1), ("cached_images", 30), ("expression_images", 9),
                  ("capacity", 0), ("captured_at_ms", float("nan")),
                  ("captured_at_ms", 140), ("events", [event(3, 150)]),
                  ("events", [event(2, 99)]), ("events", [event(2, 150, playback=True)]),
                  ("events", [event(2, 150, frame=True)]),
                  ("events", [{**event(2, 150), "capture": "unexpected-assignment.png"}]))
        for key, value in faults:
            with self.subTest(key=key, value=value):
                bad = deepcopy(valid)
                bad[key] = value
                with self.assertRaises(ValueError):
                    warmed_ledger().accept(bad)

    def test_incomplete_cache_warmup_does_not_establish_a_baseline(self):
        for key, value in (("expression_images", 7), ("cached_images", 0)):
            with self.subTest(key=key):
                bad = snapshot([event(1, 0)])
                bad[key] = value
                with self.assertRaises(ValueError):
                    TraceLedger().accept(bad, warmup=True)

    def test_complete_clip_checks_mirrored_order_and_playback_identity(self):
        clip = {"name": "向左行走", "frames": ["a", "b"], "ms": [150, 150], "mirror": True}
        trace = snapshot([
            event(2, 150, "frame", "向左行走", 0, "mirror/a", 2),
            event(3, 300, "frame", "向左行走", 1, "mirror/b", 2),
            event(4, 450, "complete", playback=2),
        ], captured=500)
        self.assertEqual(verify_clip(trace, clip)["native_duration_ms"], 300)
        for fault in ("route", "identity", "stale", "timer"):
            with self.subTest(fault=fault):
                bad = deepcopy(trace)
                if fault == "route":
                    bad["events"][1]["image_key"] = "b"
                elif fault == "identity":
                    bad["events"][-1]["playback_id"] = 3
                elif fault == "stale":
                    bad["events"].append(event(5, 460, "frame", "向左行走", 0, "mirror/a", 3))
                else:
                    bad["active_timers"] = True
                with self.assertRaises(ValueError):
                    verify_clip(bad, clip)

    def test_static_pose_rejects_replay_overwrite_and_active_timer(self):
        valid = snapshot([event(2, 150, selection="认真", key="expression/6", playback=2)],
                         captured=1400, selection="认真")
        self.assertEqual(verify_static(valid, "认真", "expression/6")["native_held_ms"], 1250)
        for fault in ("stale", "wrong_pose", "timer", "playing"):
            with self.subTest(fault=fault):
                bad = deepcopy(valid)
                if fault == "stale":
                    bad["events"].append(event(3, 200, "frame", "休闲", key="old-frame"))
                elif fault == "wrong_pose":
                    bad["events"][0]["image_key"] = "portrait"
                elif fault == "timer":
                    bad["active_timers"] = True
                else:
                    bad["state"]["playing"] = True
                with self.assertRaises(ValueError):
                    verify_static(bad, "认真", "expression/6")


class OutputAndCLI(unittest.TestCase):
    def test_fixture_input_requires_explicit_synthetic_source(self):
        validate_fixture_input(False, None)
        validate_fixture_input(True, "on")
        validate_fixture_input(True, "off")
        for synthetic, value in ((False, "on"), (False, "off"), (True, "0"), (True, True)):
            with self.subTest(synthetic=synthetic, value=value), self.assertRaises(ValueError):
                validate_fixture_input(synthetic, value)
        with self.assertRaisesRegex(ValueError, "requires --synthetic"):
            run(Path("unused-pack"), False, 120, Path("must-not-create"),
                fixture_system_reduce_motion="off")

    def test_cli_rejects_pack_fixture_before_starting_or_reading_assets(self):
        with patch("sys.argv", ["residency", "--pack", "unused-pack", "--output", "unused-output",
                                "--fixture-system-reduce-motion", "off"]), patch(
            "sys.stderr", StringIO()
        ), patch("pet.workshop_playback_residency.run") as execute, self.assertRaises(SystemExit) as error:
            main()
        self.assertEqual(error.exception.code, 2)
        execute.assert_not_called()

    def test_renderer_fixture_is_scoped_and_does_not_inherit_an_outside_override(self):
        for choice, expected in ((None, None), ("on", "1"), ("off", "0")):
            with self.subTest(choice=choice), patch.dict(os.environ, {
                SYSTEM_MOTION_FIXTURE_ENV: "outside", NATIVE_CAPTURE_ENV: "outside-visual-review",
            }):
                with self.assertRaisesRegex(RuntimeError, "renderer exit"):
                    with renderer_fixture_environment(choice):
                        self.assertEqual(os.environ.get(SYSTEM_MOTION_FIXTURE_ENV), expected)
                        self.assertNotIn(NATIVE_CAPTURE_ENV, os.environ)
                        raise RuntimeError("renderer exit")
                self.assertEqual(os.environ[SYSTEM_MOTION_FIXTURE_ENV], "outside")
                self.assertEqual(os.environ[NATIVE_CAPTURE_ENV], "outside-visual-review")

    def test_passing_summary_requires_duration_exit_and_verified_core_domains(self):
        valid = {"requested_seconds": 120, "actual_elapsed_seconds": 122.5,
                 "coverage_complete": True, "renderer_exit_code": 0,
                 "protected_domain_rows_unchanged": True, "protected_domain_tables": 42,
                 "final_state": {"selection": "待机", "frame": 0, "playing": False},
                 "final_active_timers": False, "resources": {"sample_count": 25}}
        verify_completion(valid)
        for key, value in (("actual_elapsed_seconds", 119.9), ("actual_elapsed_seconds", float("nan")),
                           ("coverage_complete", False), ("renderer_exit_code", 1),
                           ("renderer_exit_code", None), ("renderer_exit_code", False),
                           ("protected_domain_rows_unchanged", False),
                           ("protected_domain_rows_unchanged", None), ("protected_domain_tables", 0),
                           ("final_active_timers", True), ("resources", {})):
            with self.subTest(key=key, value=value):
                bad = {**valid, key: value}
                with self.assertRaises(ValueError):
                    verify_completion(bad)
        for key in ("renderer_exit_code", "protected_domain_rows_unchanged", "protected_domain_tables"):
            with self.subTest(missing=key):
                bad = dict(valid)
                del bad[key]
                with self.assertRaises(ValueError):
                    verify_completion(bad)

    def test_provenance_keeps_checkout_commit_separate_from_pr_head(self):
        with TemporaryDirectory() as temp:
            event_path = Path(temp) / "event.json"
            event_path.write_text(json.dumps({"pull_request": {"head": {"sha": "b" * 40}},
                                             "irrelevant_private_value": "do-not-copy"}))
            with patch.dict("os.environ", {"GITHUB_EVENT_PATH": str(event_path)}), patch(
                "pet.workshop_playback_residency.subprocess.check_output", side_effect=["a" * 40 + "\n", ""]
            ) as git:
                provenance = source_provenance()
            self.assertEqual(provenance, {"source_commit": "a" * 40, "source_tree_dirty": False,
                                          "pull_request_head": "b" * 40})
            self.assertEqual(git.call_args_list[0].args[0][-3:], ["rev-parse", "--verify", "HEAD^{commit}"])

    def test_cli_requires_explicit_source_and_positive_seconds(self):
        parsed = parser().parse_args(["--synthetic", "--output", "some-output"])
        self.assertEqual(parsed.seconds, 1800)
        self.assertIsNone(parsed.fixture_system_reduce_motion)
        for value in ("on", "off"):
            parsed = parser().parse_args(["--synthetic", "--fixture-system-reduce-motion", value,
                                          "--output", "some-output"])
            self.assertEqual(parsed.fixture_system_reduce_motion, value)
        for args in (("--output", "x"), ("--synthetic", "--pack", "x", "--output", "y"),
                     ("--synthetic", "--seconds", "0", "--output", "x"),
                     ("--synthetic", "--seconds", "1.5", "--output", "x"),
                     ("--synthetic", "--fixture-system-reduce-motion", "yes", "--output", "x")):
            with self.subTest(args=args), patch("sys.stderr", StringIO()), self.assertRaises(SystemExit):
                parser().parse_args(args)

    def test_failed_and_interrupted_runs_still_save_summary(self):
        for failure in (ValueError("native evidence failed"), KeyboardInterrupt()):
            with self.subTest(failure=type(failure).__name__), TemporaryDirectory() as temp:
                output = Path(temp)
                summary = {"requested_seconds": 1800, "actual_elapsed_seconds": 12.3}
                with self.assertRaises(type(failure)):
                    with saved_summary(output, summary):
                        raise failure
                saved = json.loads((output / "summary.json").read_text())
                self.assertEqual(saved["status"], "failed")
                self.assertEqual(saved["actual_elapsed_seconds"], 12.3)
                self.assertEqual(saved["error"]["type"], type(failure).__name__)
                self.assertFalse((output / "summary.json.tmp").exists())

    def test_streamed_journal_has_an_ordered_sample_sequence(self):
        stream = StringIO()
        with patch("pet.workshop_playback_residency.time.monotonic", side_effect=(11, 12)):
            journal = Journal(stream, 10)
            journal.write("renderer_resource", sample=1, rss_mib=20)
            journal.write("scenario_passed", scenario="hide_restore")
        records = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual([row["sequence"] for row in records], [1, 2])
        self.assertEqual([row["elapsed_seconds"] for row in records], [1, 2])


if __name__ == "__main__":
    unittest.main()
