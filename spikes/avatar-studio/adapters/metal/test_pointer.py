"""Run the same local NSEvents against a trusted export and two procedural rigs."""
from pathlib import Path
import sys
import tempfile
from shapes import shape
from test_native import run


def check(binary, package):
    rows = run(binary, package, 'probe')
    events = [row for row in rows if row['name'] == 'pointer']
    assert {'follow', 'drag', 'press', 'touch', 'return', 'idle'} == {e['phase'] for e in events}
    assert (events[-1]['hits'], events[-1]['misses'], events[-1]['phase']) == (3, 1, 'idle')
    assert any(e['phase'] == 'follow' and e['g'] < -.1 for e in events)
    assert any(e['phase'] == 'drag' and e['g'] > .5 for e in events)
    assert any(e['hits'] == 3 and e['phase'] == 'touch' and e['h'] > .25 for e in events)
    assert rows[-1]['safe'] == rows[-1]['completed'] == len(events)
    print(package.name, len(events), 'safe gestures, last pose idle')


if __name__ == '__main__':
    binary, package = [Path(x).resolve(strict=True) for x in sys.argv[1:]]
    check(binary, package)
    with tempfile.TemporaryDirectory(dir=package.parent) as tmp:
        for w,h in ((448,160),(152,368)):
            fixture = Path(tmp)/f'{w}x{h}.avatar'
            fixture.write_bytes(shape(w,h))
            check(binary,fixture)
