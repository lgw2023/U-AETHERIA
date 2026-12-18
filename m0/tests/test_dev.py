import os
import subprocess
import sys
import unittest


class Development(unittest.TestCase):
    def test_development_bootstrap_before_core_import(self):
        flags = ("UNIFIED_GATEWAY", "SCHEMA_PIPELINE", "SCHEMA_V2", "EMOTION_PROJECTION", "PROACTIVE_HINTS")
        env = {k: v for k, v in os.environ.items() if k not in {"AETHERIA_" + f for f in flags}}
        probe = """
from unittest.mock import patch
import os, runpy
with patch('runpy.run_module') as start:
    runpy.run_path('aetheria_m0/dev.py', run_name='__main__')
    start.assert_called_once_with('aetheria_m0', run_name='__main__')
from aetheria_m0.core import schema_v2
print(''.join(os.environ['AETHERIA_' + f] for f in %r), schema_v2.ENABLED)
""" % (flags,)
        for overrides, expected in [({}, '11100 True'), ({flags[0]: '0'}, '01100 False'),
                                    ({flags[1]: '0'}, '10100 False'), ({flags[2]: '0'}, '11000 False')]:
            result = subprocess.check_output([sys.executable, '-B', '-c', probe], text=True,
                                             env=env | {'AETHERIA_' + k: v for k, v in overrides.items()})
            self.assertEqual(result.strip(), expected)
