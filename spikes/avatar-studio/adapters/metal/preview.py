"""Standalone opt-in preview. Omit an A source to use only idle and local pointer events."""
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4


def main(binary, package):
    binding = dict(core_epoch=uuid4().hex, presentation_generation=1)
    with subprocess.Popen([binary, package, json.dumps(binding)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True,
                          env={k: os.environ[k] for k in ('HOME','PATH','TMPDIR','USER') if k in os.environ}) as child:
        try:
            line = child.stdout.readline()
            if not line or not json.loads(line)['ready']:
                raise RuntimeError('Could not start the Metal preview')
            return child.wait()
        finally:
            child.stdin.close()


if __name__ == '__main__':
    sys.exit(main(*(Path(p).resolve(strict=True) for p in sys.argv[1:])))
