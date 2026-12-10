"""Run the S04-R03-A review with the existing LOCO bounded Tk preview."""
import argparse
from pathlib import Path

from loco2.control import Controller
from loco2.preview import App, clock, stage_for

import scan
from s04_walk import Candidate, StaggeredPlan


def main():
    import tkinter as tk

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width", type=int, choices=[186, 372], default=372)
    parser.add_argument("--tier", choices=["low", "high"], default="high")
    parser.add_argument("--exercise", type=Path)
    args = parser.parse_args()
    scan.init(backing=True)
    stage = stage_for(args.width)
    profile = Candidate(scan.base, profile_id="S04-R03-A-D16-G02")
    plan = StaggeredPlan(scan.rig.spec, profile, stage, clock())
    controller = Controller(plan, scan.evaluator)
    controller.command("speed", clock(), args.tier)
    window = tk.Tk()
    window.title("Qiguang C03 · S04 R03-A")
    app = App(window, controller, stage, args.exercise)
    window.after(0, app.tick)
    window.mainloop()
    if args.exercise and (not args.exercise.is_file() or controller.rejected_geometry):
        raise ValueError("S04 preview did not pass the control exercise")


if __name__ == "__main__":
    main()
