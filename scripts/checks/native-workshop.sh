#!/bin/sh
set -eu

test "$(uname -s)" = Darwin || { echo "AppKit checks require macOS" >&2; exit 1; }

sh spikes/avatar/apple/build.sh macos "$CHECK_OUTPUT/workshop-production" pet

sh spikes/avatar/apple/build.sh macos "$CHECK_OUTPUT/workshop-instrumented" pet instrumentation

sh spikes/avatar/tests/run_workshop_native.sh "$CHECK_OUTPUT/workshop-native"

PYTHONPATH=spikes/avatar python3 -B - <<'PY'
import json, os
from pathlib import Path
from pet.workshop_trace import verify_eating
report = json.loads((Path(os.environ["CHECK_OUTPUT"]) / "workshop-native/workshop-native.json").read_text())
case = next(row for row in report["cases"] if row["name"] == "eating_four_frames_and_idle")
print(json.dumps(verify_eating(case["trace"], [f"eat/{i}" for i in range(4)]), indent=2))
PY

clang++ -fobjc-arc -DPET_INSTRUMENTATION -framework Foundation -framework QuartzCore \
  spikes/avatar/pet/NaturalIdleClock.mm spikes/avatar/tests/NaturalIdleClockFixture.mm \
  -o "$CHECK_OUTPUT/natural-idle-clock"
"$CHECK_OUTPUT/natural-idle-clock"

clang++ -std=c++17 -fobjc-arc -framework AppKit -framework Foundation \
  spikes/avatar/pet/PetSettingsWindow.mm spikes/avatar/tests/PetOpacityFixture.mm \
  -o "$CHECK_OUTPUT/pet-opacity"
"$CHECK_OUTPUT/pet-opacity"

sh spikes/avatar/tests/run_portrait_view.sh "$CHECK_OUTPUT/workshop-portrait-view"

python3 -B spikes/avatar/pet/workshop_visual_gallery.py --synthetic --output "$CHECK_OUTPUT/workshop-visual"
python3 -B - <<'PY'
import json, os
from pathlib import Path
report = json.loads((Path(os.environ["CHECK_OUTPUT"]) / "workshop-visual/manifest.json").read_text())
assert len(report["scenes"]) == 41 and sum(len(s["images"]) for s in report["scenes"]) == 164
assert report["source_options"]["expression_crop"] == [16, 82, 468, 552]
assert list(report["source_options"]["frame_drop_fraction"].values()) == [20 / 256]
expressions = [s for s in report["scenes"] if s["kind"] == "expression"]
assert len(expressions) == 8 and all(s["selected_image_pt"] == {"width": 468, "height": 552} for s in expressions)
assert report["source_kind"] == "synthetic" and report["visual_status"] == "pending"
print("PASS: A2 crop/drop options preserved through the shared native gallery")
PY

python3 -B spikes/avatar/pet/workshop_playback_residency.py --synthetic --fixture-system-reduce-motion off --seconds 120 --output "$CHECK_OUTPUT/workshop-residency"

python3 -B - <<'PY'
import json, os, subprocess, sys
from pathlib import Path
output = Path(os.environ["CHECK_OUTPUT"]) / "workshop-motion-policy"
process = subprocess.run([sys.executable, "-B", "spikes/avatar/pet/workshop_playback_residency.py",
                          "--synthetic", "--fixture-system-reduce-motion", "on",
                          "--seconds", "1", "--output", str(output)])
report = json.loads((output / "summary.json").read_text())
window = report["preflight"]["window"]
assert process.returncode == 1 and report["status"] == "failed", report
assert report["actual_elapsed_seconds"] == 0, report
assert report["protected_domain_rows_unchanged"] is True, report
assert window["system_motion_input"] == "fixture", window
assert window["effective_system_reduce_motion"] is True and window["motion_allowed"] is False, window
assert report["failure_diagnostics"]["workshop_trace"]["active_timers"] in (0, False), report
print("PASS: reduced-motion input refused dynamic playback before residency; no system preferences changed")
PY

# ART-W06: a separate sample, using the same actual player/view and explicit
# synthetic PNGs. Original art and native visual review remain a separate run.
python3 -B spikes/avatar/tests/run_qiguang_native.py --synthetic --output "$CHECK_OUTPUT/qiguang-native-sample"

# ART-W06 work outfit: the four-source closing profile has an independent
# manifest/entry and retains the same shared WorkshopPlayer and PortraitView.
python3 -B spikes/avatar/tests/run_qiguang_work_native.py --synthetic --output "$CHECK_OUTPUT/qiguang-work-native-sample"

# Independent fourteen-source work close-to-empty-hands profile.
python3 -B spikes/avatar/tests/run_qiguang_work_native.py --joined --synthetic --output "$CHECK_OUTPUT/qiguang-joined-work-native-sample"
