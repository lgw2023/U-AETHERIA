from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from studio.io import read_json
from studio.shared_motion import bind, compare, prepare, template

FIX = Path(__file__).resolve().parents[1] / "fixtures"


class SharedMotion(unittest.TestCase):
    def setUp(self):
        self.recipe = read_json((FIX / "wide/recipe.json").read_bytes())
        self.profile = template(self.recipe)
        self.report = {
            "actions": {
                k: {"continuous_motion_passed": True} for k in self.recipe["actions"]
            }
        }

    def test_template_uses_actions_not_parameter_names(self):
        p = prepare(FIX / "tall/recipe.json", "auto")
        self.assertEqual(set(p["bindings"]), {"gaze", "head", "blink", "breath"})
        self.assertEqual(p["bindings"]["blink"]["parameter"], "blink")
        self.assertEqual(p["bindings"]["head"]["checked"], [0, 1])
        self.assertEqual(p["bindings"]["gaze"]["checked"], [-1, 1])
        self.assertNotIn("sources", p["recipe"])
        self.recipe["actions"] = {}
        self.recipe["declared_capabilities"] = []
        self.assertEqual(template(self.recipe)["channels"], {})

    def test_ambiguous_probes_do_not_bind_automatically(self):
        self.recipe["actions"]["opposite"] = dict(kind="head", probe={"turn": -1})
        self.assertNotIn("head", template(self.recipe)["channels"])

    def test_probe_limits_and_failure(self):
        self.recipe["actions"]["head-tilt"]["probe"]["turn"] = 0.3
        self.report["actions"]["look-left"]["continuous_motion_passed"] = False
        b = bind(self.recipe, self.report, template(self.recipe))
        self.assertEqual(b["head"]["checked"], [0, 0.3])
        self.assertEqual(b["gaze"]["checked"], [0, 0])
        self.assertEqual(b["gaze"]["limits"], [-1, 1])

    def test_stale_binding_or_invalid_override(self):
        for mutate in [
            lambda p: p.update(version=True),
            lambda p: p.update(recipe_sha256="0" * 64),
            lambda p: p["channels"].update(eyes={}),
            lambda p: p["channels"]["head"].update(direction=True),
            lambda p: p["channels"]["head"].update(parameter="gaze"),
            lambda p: p["channels"]["head"].update(parameter="missing"),
            lambda p: p["channels"]["head"].update(checked=[-1, 1]),
        ]:
            profile = deepcopy(self.profile)
            mutate(profile)
            with self.assertRaises(ValueError):
                bind(self.recipe, self.report, profile)
        self.recipe["outfit_id"] = "new"
        with self.assertRaisesRegex(ValueError, "another recipe"):
            bind(self.recipe, self.report, self.profile)

    def test_compares_without_overwriting(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "review.html"
            models = [(FIX / i / "recipe.json", "auto") for i in ("wide", "tall")]
            result = compare(models, out)
            self.assertEqual([len(m["bindings"]) for m in result], [2, 4])
            html = out.read_text()
            self.assertNotIn("@models@", html)
            self.assertNotIn("reference.png", html)
            self.assertIn("data:image/png;base64,", html)
            with self.assertRaises(FileExistsError):
                compare(models, out)
            self.assertEqual(out.read_text(), html)
