"""Loopback-only hardware witness. No external service or desktop capture."""

import base64, json, sys, hashlib
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]


def stats(a):
    a = np.asarray(a)
    if not a.size:
        return None
    return dict(
        p50=float(np.median(a)),
        p95=float(np.percentile(a, 95)),
        peak=float(a.max()),
        mean=float(a.mean()),
    )


def compare(a, b):
    assert np.isfinite(a).all()
    diff = np.abs(a - b)
    delta = diff[0].max(2)
    mask = (a[0, ..., 3] >= 127.5) != (b[0, ..., 3] >= 127.5)
    return dict(
        rgba=stats(delta),
        gt1=int((delta > 1).sum()),
        gt4=int((delta > 4).sum()),
        a128=int(mask.sum()),
        alpha=stats(diff[0, ..., 3]),
        uv=stats(diff[1]),
        depth=stats(diff[2, ..., :2]),
        coverage=stats(diff[2, ..., 2:]),
        contribution=stats(diff[3, ..., :2]),
        weight=stats(diff[3, ..., 2:]),
        pixels=delta.size,
        peakYX=list(map(int, np.unravel_index(delta.argmax(), delta.shape))),
    )


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def run(src, out, perf):
    out.mkdir(mode=0o700, parents=True)
    spec = json.loads((src / "spec.json").read_text())

    def serve(route):
        url = urlparse(route.request.url)
        if url.netloc != "127.0.0.1":
            return route.abort()
        name = url.path[1:]
        if not name:
            return route.fulfill(
                body='<canvas width="564" height="728"></canvas>',
                content_type="text/html",
            )
        if name == "spec.json" or name in {n + ".bin" for n in spec["images"]}:
            return route.fulfill(path=src / name)
        if name in [
            "web/mesh.mjs",
            "web/pose-runtime.mjs",
            "adapters/webgl2/r19-surface.frag",
            "adapters/webgl2/r19-check.mjs",
            "adapters/webgl2/r19-surface.mjs",
        ]:
            return route.fulfill(path=ROOT / name, content_type="text/javascript")
        return route.abort()

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            args=["--disable-background-networking", "--use-angle=metal"],
        )
        page = browser.new_page()
        page.route("**/*", serve)
        page.goto("http://127.0.0.1/")
        init = page.evaluate(
            """async diag=>{window.lab=await import('/adapters/webgl2/r19-check.mjs');return lab.start(diag)}""",
            not perf,
        )
        init["chrome"] = browser.version
        print(init, flush=True)
        save(out / "init.json", init)
        assert not any(
            name in init["caps"]["renderer"].lower()
            for name in ("swiftshader", "llvmpipe", "software")
        )
        if perf:
            records = []
            for w, h in [(186, 248), (372, 496), (564, 728)]:
                for hz in (60, 30):
                    d = page.evaluate("args=>lab.play(...args)", [w, h, hz, hz * 3])
                    save(out / f"{w}-{hz}.json", d)
                    row = {
                        k: d[k]
                        for k in [
                            "w",
                            "h",
                            "hz",
                            "bytes",
                            "invalid",
                            "pending",
                            "drain",
                        ]
                    }
                    row.update({k: stats(d[k]) for k in ["interval", "gpu", "read"]})
                    row.update(
                        {
                            k: stats([s[k] for s in d["samples"]])
                            for k in ["cpu", "upload", "submit"]
                        }
                    )
                    row.update(
                        count=len(d["samples"]),
                        fps=1000 / row["interval"]["mean"],
                        late=sum(t > 1500 / hz for t in d["interval"]),
                    )
                    print(w, hz, row["fps"], flush=True)
                    records.append(row)
                for j in range(41):
                    px = page.evaluate("args=>lab.sample(...args)", [w, h, 60 + j / 4])
                    (out / f"{w}-{j}.rgba").write_bytes(base64.b64decode(px))
        else:
            records = {}
            digests = {}
            ids = list(range(len(spec["cases"])))
            for i in ids + ids[::-1] + [0, 4, 6, 9, 14]:
                entry = spec["cases"][i]
                name = entry["name"]
                result = page.evaluate("i=>lab.check(i)", i)
                buf = base64.b64decode(result["pixels"])
                digest = hashlib.sha256(buf).hexdigest()
                if name in digests:
                    assert digest == digests[name], name
                    records[name]["repeats"] += 1
                    continue
                digests[name] = digest
                with np.load(src / (name + ".npz")) as cpu:
                    b = cpu["truth"]
                a = np.frombuffer(buf, "<f4").reshape(b.shape)[:, ::-1]
                np.savez_compressed(out / (name + ".npz"), gpu=a)
                row = compare(a, b)
                row.update(
                    repeats=0,
                    vertices=result["vertices"],
                    xy=result["xy"],
                    readMs=result["ms"],
                    box=entry["box"],
                )
                records[name] = row
                if i < 16:
                    print(
                        name,
                        row["rgba"],
                        row["uv"]["peak"],
                        row["weight"]["peak"],
                        flush=True,
                    )
                if i == 3:
                    assert all(r["rgba"]["peak"] < 0.01 for r in records.values()), (
                        records
                    )
                if i < 16 or i % 8 == 0:
                    diff = np.abs(a[0] - b[0]).max(2)
                    plate = np.hstack(
                        [
                            v[0, ..., :3] + (1 - v[0, ..., 3:] / 255) * [95, 136, 145]
                            for v in (b, a)
                        ]
                        + [np.stack([diff * 32, diff * 4, diff * 2], 2)]
                    )
                    Image.fromarray(plate.clip(0, 255).astype("uint8")).save(
                        out / (name + ".png")
                    )
        save(out / "results.json", records)
        end = page.evaluate("lab.end()")
        save(out / "release.json", end)
        print(end)
        assert (
            end["stale"]
            and end["revoked"]
            and end["disposed"]
            and not any(
                end[k] for k in ("images", "indices", "survivors", "queries", "error")
            )
        )
        if not perf:
            # Float targets, before canvas conversion. One half of an 8-bit
            # level is the budget. Inspect A128 disagreements independently.
            for name, row in records.items():
                assert row["repeats"] and not row["vertices"] and not row["xy"], name
                for key in ("rgba", "alpha", "coverage", "contribution"):
                    assert row[key]["peak"] < 0.5, (name, key, row[key])
                assert row["weight"]["peak"] < 0.001, name
                assert row["depth"]["peak"] < 0.001, name
                assert row["uv"]["peak"] < 1 / 64, name
        browser.close()


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), "--perf" in sys.argv)
