"""The immutable local motion identity follows both accepted indexes and the exported clock."""

from copy import deepcopy
import unittest

from pet import qiguang_joined_work_sample as joined, qiguang_sample as base
from work_motion import BASE, WORK, digest, identity, image_sources


class MotionIdentityTests(unittest.TestCase):
    def test_accepted_identity_and_compatibility(self):
        index, sequence, routes, provenance = joined._recipe()
        sources = {item["id"]: item for item in index["assets"]}
        assets = {route: sources[key] for route, key in routes.items()}
        intake = [{"id": key, "matches": [{"filename": item["filename"]}]} for key, item in sources.items()]
        manifest = dict(
            sequence=sequence,
            assets=assets,
            provenance={**provenance, "input_verification": {"results": intake}},
        )
        spec = identity(manifest, WORK)
        self.assertEqual(digest(spec), WORK.digest)
        self.assertEqual([step["ms"] for step in spec["phases"]], list(joined.DURATIONS))
        self.assertEqual(spec["phases"][-1]["sha256"], spec["dependency"]["digest"])
        for section, field in (
            ("dependency", "entry_route"),
            ("phases", "filename"),
            ("phases", "ms"),
            ("phases", "sha256"),
            ("phases", "bytes"),
        ):
            with self.subTest(section=section, field=field):
                altered = deepcopy(spec)
                target = altered[section] if section == "dependency" else altered[section][0]
                target[field] = "changed"
                self.assertNotEqual(digest(altered), WORK.digest)

    def test_base_resource_closure(self):
        index, cycle, routes, provenance = base._recipe()
        records = {a["id"]: a for a in index["assets"]}
        manifest = dict(cycle=cycle, assets={k: records[v] for k, v in routes.items()},
                        provenance={**provenance, "input_verification": {"results": []}})
        spec = identity(manifest, BASE)
        phases = spec["phases"]
        sources = image_sources(spec)
        self.assertEqual(digest(spec), BASE.digest)
        self.assertEqual([s["ms"] for s in phases], [s["duration_ms"] for s in cycle["segments"]])
        self.assertEqual((len(sources), len(phases)), (27, 32))
        self.assertEqual(sum(s["bytes"] for s in sources), 29_772_081)
        self.assertEqual([p["source_id"] for p in phases if p["route"] == "cycle/B02"], ["book.B02"] * 2)
        self.assertEqual(phases[0]["sha256"], spec["dependency"]["digest"])
        self.assertEqual(phases[0]["sha256"], phases[-1]["sha256"])
