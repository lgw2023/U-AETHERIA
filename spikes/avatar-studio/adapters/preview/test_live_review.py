import unittest
from copy import deepcopy

from live_review import intersect, settings


def mode(head, breath):
    return dict(research=True, selection="restored", availability={},
                axes=[dict(control=k, parameter=k, sign=1, extent=2, single=v, cap=v)
                      for k, v in (("head", head), ("breath", breath))],
                plan=dict(parameter="head", regions=[], slopes=[[1, head / 2]]))


class LiveCalibration(unittest.TestCase):
    def test_independent_bounds_and_local_rotation(self):
        a, b = mode(.4, .3), mode(.5, .2)
        self.assertEqual(intersect(a, b), mode(.4, .2))
        self.assertEqual(intersect(b, a), mode(.4, .2))
        self.assertEqual(a, mode(.4, .3))

    def test_reject_incompatible_inputs(self):
        a = mode(.4, .3)
        for edit in (lambda b: b["axes"].pop(), lambda b: b["axes"][1].update(sign=-1),
                     lambda b: b["axes"][1].update(cap=0), lambda b: b.update(selection="unsafe"),
                     lambda b: b["plan"].update(slopes=[[1, .5]])):
            b = deepcopy(a)
            edit(b)
            with self.assertRaises(ValueError):
                intersect(a, b)
        with self.assertRaises(ValueError):
            settings(dict(version=2, inputHash="old"), dict(inputHash="new"), True)
