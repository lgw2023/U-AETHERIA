"""Verify cold and warm events remain separate even with identical labels."""
import unittest

from measure import analyze


class BackgroundTests(unittest.TestCase):
    def test_wake_does_not_replace_startup(self):
        rows = []
        def add(name, t, visible=True, frames=1):
            rows.append(dict(name=name, t=t, wall=1000*t, visible=visible, pid=42,
                             cpu=0, rss=1024, safe=frames, completed=frames, callbacks=frames,
                             issued=frames, presented=0, retired=0, taps=0, returns=0))

        for i, name in enumerate(('launch', 'load', 'textures', 'ready', 'firstSafe',
                                  'firstCallback', 'beforeHide')):
            add(name, i)
        add('begin', 7, False)
        add('end', 187, False)
        add('wake', 188, False)
        for i, name in enumerate(('load', 'textures', 'ready', 'wakeCallback', 'exit')):
            add(name, 190+i, frames=2)
        result = analyze(rows, 'background')
        self.assertEqual(result['stages']['load'][0], 1000)
        self.assertEqual(result['wakeStages']['load'][0], 2000)
        rows[8]['issued'] += 1
        with self.assertRaises(AssertionError):
            analyze(rows, 'background')


if __name__ == '__main__':
    unittest.main()
