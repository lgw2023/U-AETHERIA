"""The immutable local motion identity follows both accepted indexes and the exported clock."""

from copy import deepcopy
import unittest

from pet import qiguang_joined_work_sample as joined
from work_motion import DIGEST, digest, identity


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
        spec = identity(manifest)
        self.assertEqual(digest(spec), DIGEST)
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
                self.assertNotEqual(digest(altered), DIGEST)
