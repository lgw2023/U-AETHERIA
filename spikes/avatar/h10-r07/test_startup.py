"""No browser, model or assets required. Exercise the actual JS injected by attach."""
import subprocess
import unittest

from startup import attach


def assets():
    return fixture


def route():
    return assets()


def start(intercept=route):
    return intercept()


class StartupTest(unittest.TestCase):
    def test_initial_draw_and_limit(self):
        global fixture
        fixture = {
            "http://localhost/live.mjs": ("js", b"crypto.getRandomValues(new Uint32Array(1))[0]"),
            "http://localhost/studio/realtime-player.mjs": ("js", b"""
                class Player {
                  constructor() {
                    this.ticks = 0;
                    this.clock = {now: () => ++clock};
                  }
                  draw(now, value) {
                    this.ticks++;
                    const start = this.clock.now();
                    this.onFrame?.(value);
                  }
                }
            """),
        }
        patched = attach(start, seed=93)()
        self.assertEqual(patched["http://localhost/live.mjs"][1], b"93")
        js = patched["http://localhost/studio/realtime-player.mjs"][1]
        subprocess.run(["node", "-e", b"""
            const assert = require('node:assert/strict');
            globalThis.window = globalThis;
            globalThis.performance = {memory:{usedJSHeapSize:17},timeOrigin:1000};
            const document = {querySelector: () => ({getAttribute: () => 'true'})};
            let clock = 0;
        """ + js + b"""
            const p = new Player();
            for(let i=0;i<425;i++) p.draw(i*16,[i]);
            assert.equal(startup.rows.length,420);
            assert.deepEqual(startup.rows[0],[0,1,2,3,17]);
            assert.deepEqual(startup.first,{wall:1003,pose:[0],program:'true'});
            assert.equal(startup.rows.at(-1)[0],419*16);
            assert.equal(p.ticks,425);
        """], check=True)


if __name__ == "__main__":
    unittest.main()
