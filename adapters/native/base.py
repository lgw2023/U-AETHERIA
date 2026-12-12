import json
import subprocess
import threading
from observe import HERE, OUTPUT, stamp, watch
import sys
from playwright.sync_api import sync_playwright

plan = json.loads((HERE / "plan.json").read_text())
assert (
    subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    == plan["head"]
)
assert not subprocess.check_output(["git", "status", "--porcelain"])
out = OUTPUT / sys.argv[1]
out.mkdir()
stop = threading.Event()
thread = threading.Thread(target=watch, args=(out, stop))
thread.start()


def save(name, v):
    (out / (str(name) + ".json")).write_text(json.dumps(v))


def batch(v):
    with (out / "rows.jsonl").open("a") as f:
        print(json.dumps(v, separators=(",", ":")), file=f)
    print(stamp(), v["width"], v["rows"][-1]["dt"], v["rows"][-1]["mode"], flush=True)


try:
    with subprocess.Popen(
        [sys.executable, "-u", "-m", "adapters.webgl2.r21_live", *sys.argv[2:]],
        stdout=subprocess.PIPE,
        text=True,
    ) as serv:
        try:
            url = serv.stdout.readline().strip()
            print(url, serv.pid, flush=True)
            with sync_playwright() as pw:
                b = pw.chromium.launch(
                    executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                    args=[
                        "--use-angle=metal",
                        "--disable-background-networking",
                        "--enable-precise-memory-info",
                    ],
                )
                p = b.new_page(viewport={"width": 1280, "height": 900})
                p.on("pageerror", lambda x: print("ERROR", x, flush=True))
                p.expose_function("saveBatch", batch)
                p.goto(url + "#cold")
                p.locator("html[data-ready=true]").wait_for(
                    state="attached", timeout=60000
                )
                print(p.evaluate("review.manual();review.init"), flush=True)
                save("start", dict(**stamp(), version=b.version, url=url, plan=plan))
                for i, (w, d) in enumerate(plan["segments"]):
                    v = p.evaluate(
                        (HERE / "run.js").read_text(),
                        [w, d, plan["actions"] if not i else [], plan["hz"]],
                    )
                    save(i, dict(finish=stamp(), **v))
                    print("done", i, v["count"], v["elapsed"], flush=True)
                save("release", p.evaluate("review.revoke()"))
                p.close()
                b.close()
        finally:
            serv.terminate()
finally:
    stop.set()
    thread.join()
    save("exit", stamp())
