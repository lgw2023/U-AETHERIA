import json
import os
import subprocess
import time
import psutil
from pathlib import Path
from datetime import datetime

OUTPUT = Path(os.environ["O"])
HERE = Path(__file__).resolve().parent


def stamp():
    return dict(wall=datetime.now().astimezone().isoformat(), mono=time.monotonic())


def sample(proc):
    with proc.oneshot():
        name = proc.name()
        kind = next((a[7:] for a in proc.cmdline() if a.startswith("--type=")), name)
        cpu = proc.cpu_times()
        return dict(
            pid=proc.pid,
            ppid=proc.ppid(),
            name=name,
            kind=kind,
            rss=proc.memory_info().rss,
            cpu=cpu.user + cpu.system,
            fd=proc.num_fds(),
        )


def watch(out, stop):
    seen = {}
    with (out / "os.jsonl").open("w") as f:
        while True:
            procs = []
            for proc in [psutil.Process()] + psutil.Process().children(recursive=True):
                try:
                    procs.append(sample(proc))
                    seen[proc.pid] = proc
                except psutil.Error:
                    pass
            data = dict(
                **stamp(),
                thermal=subprocess.check_output(
                    [OUTPUT / "thermal"], text=True
                ).strip(),
                vm=psutil.virtual_memory()._asdict(),
                swap=psutil.swap_memory()._asdict(),
                procs=procs,
            )
            print(json.dumps(data), file=f, flush=True)
            if stop.wait(5):
                break
    time.sleep(3)
    (out / "survivors.json").write_text(
        json.dumps(
            [p.pid for p in seen.values() if p.pid != os.getpid() and p.is_running()]
        )
    )
