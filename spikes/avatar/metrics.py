"""OS samples taken outside the renderer. IORegistry utilization is whole-device."""

import re
import statistics
import subprocess
import time


def processes():
    text = subprocess.check_output(["ps", "-axo", "pid=,pcpu=,rss=,comm="], text=True)
    result = {}
    for line in text.splitlines():
        fields = line.strip().split(None, 3)
        if len(fields) == 4:
            pid, cpu, rss, path = fields
            result[int(pid)] = (float(cpu), int(rss) / 1024, path)
    return result


class Samples:
    def __init__(self):
        self.baseline = set(processes())
        self.samples = []
        self.last = 0

    def sample(self, pid):
        now = time.monotonic()
        if now - self.last < 0.45:
            return
        self.last = now
        procs = processes()
        # WebKit services run out of process. Report separately; host can launch other WebKit clients.
        helpers = [v for k, v in procs.items() if k not in self.baseline and "com.apple.WebKit." in v[2]]
        gpu = subprocess.check_output(["ioreg", "-r", "-c", "AGXAccelerator", "-l"])
        usage = re.search(rb'"Device Utilization %"=(\d+)', gpu)
        shell = procs.get(pid, (0, 0, None))
        self.samples.append(
            (
                shell[0],
                sum(v[0] for v in helpers),
                sum(v[1] for v in helpers),
                int(usage[1]) if usage else None,
            )
        )

    def report(self):
        if not self.samples:
            return {}
        cpu, helpers, rss, gpu = zip(*self.samples)
        values = [v for v in gpu if v is not None]
        return {
            "samples": len(cpu),
            "shell_ps_cpu_pct_p50": statistics.median(cpu),
            "new_webkit_ps_cpu_pct_p50": statistics.median(helpers),
            "new_webkit_rss_mib_peak": max(rss),
            "system_gpu_utilization_pct_p50": statistics.median(values) if values else None,
        }
