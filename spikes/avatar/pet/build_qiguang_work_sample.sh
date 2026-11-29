#!/bin/sh
# Independent work-outfit review; the existing desktop player/view stay unchanged.
set -eu
out=${1:?new or empty build directory outside the repository}
profile=${2:-work-close}
case "$profile" in
  work-close) executable=qiguang-work-sample ;;
  work-close-putdown) executable=qiguang-work-close-putdown-sample ;;
  *) echo "Unknown work sample profile: $profile" >&2; exit 2 ;;
esac
here=$(CDPATH= cd "$(dirname "$0")" && pwd)
if [ "$(uname -s)" != Darwin ]; then
  echo 'The native work-outfit sample requires macOS and the Xcode command-line tools.' >&2
  exit 2
fi
command -v xcrun >/dev/null 2>&1 || { echo 'xcrun is required.' >&2; exit 2; }
python3 -B - "$out" "$here/../../.." "$profile" "$executable" <<'PY'
import hashlib
import json
import pathlib
import re
import subprocess
import sys
output, repo = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]).resolve()
if not output.is_absolute():
    raise SystemExit('Build directory must be absolute')
output = output.resolve()
if output == repo or repo in output.parents:
    raise SystemExit('Build output must stay outside the repository')
if output.exists() and (not output.is_dir() or any(output.iterdir())):
    raise SystemExit('Build directory must be new or empty; existing output is never overwritten')
output.mkdir(mode=0o700, parents=True, exist_ok=True)
def git(*args):
    return subprocess.check_output(['git', '-C', str(repo), *args], text=True).rstrip('\n')
head, status = git('rev-parse', '--verify', 'HEAD'), git('status', '--porcelain=v1', '--untracked-files=all')
if not re.fullmatch(r'[0-9a-f]{40}', head):
    raise SystemExit('Build requires a complete Git source commit')
timing_source = 'spikes/avatar/art-preview/pose-preview-core.js'
inputs = [
    timing_source,
    'spikes/avatar/pet/QiguangWorkClosingSample.mm', 'spikes/avatar/pet/build_qiguang_work_sample.sh',
    'spikes/avatar/pet/WorkshopPlayer.mm', 'spikes/avatar/pet/WorkshopPlayer.h',
    'spikes/avatar/pet/PortraitView.mm', 'spikes/avatar/pet/PortraitView.h', 'spikes/avatar/apple/Spike.h',
]
inputs += ['spikes/avatar/pet/qiguang_work_sample.py', 'spikes/avatar/pet/qiguang_sample.py',
           'spikes/avatar/art-preview/verify-review-index.py',
           'docs/art-direction/qiguang-work-closing-review-index.json',
           'docs/quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.json']
joined = sys.argv[3] == 'work-close-putdown'
if joined:
    inputs += ['spikes/avatar/pet/qiguang_joined_work_sample.py',
               'docs/art-direction/qiguang-work-book-putdown-sources.json',
               'docs/quality/qiguang-work-close-putdown-r01-2026-11-29.json']
source = {'source_commit': head, 'source_dirty': bool(status), 'git_status': status,
          'input_sha256': {name: hashlib.sha256((repo / name).read_bytes()).hexdigest() for name in inputs}}
sys.path.insert(0, str(repo / 'spikes/avatar'))
if joined:
    from pet import qiguang_joined_work_sample as recipe
else:
    from pet import qiguang_work_sample as recipe
index, sequence, routes, provenance = recipe._recipe()
if provenance['timing_source']['sha256'] != source['input_sha256'][timing_source]:
    raise SystemExit('Timing source changed during recipe export')
if not joined and provenance['review_index']['sha256'] != '4e0633534cfb0ba04db280fb8bafeae5d74969851fd6d9699488e2ccc71cc400':
    raise SystemExit('Four-source closing review index differs from its approved version')
by_id = {a['id']: a for a in index['assets']}
profile = {'schema': recipe.SCHEMA, 'sequence': sequence, 'policy': recipe.CONTROL_POLICY,
           'provenance': provenance, 'group': index['groups'][0]['id'],
           'sources': {route: {key: by_id[aid][key] for key in ('id', 'filename', 'bytes', 'sha256')}
                       for route, aid in routes.items()}}
source['profile'] = sys.argv[3]
with (output / 'build-source.h').open('x') as stream:
    stream.write('#define QIGUANG_WORK_TIMING_SHA256 ' + json.dumps(source['input_sha256'][timing_source]) + '\n')
    stream.write('#define QIGUANG_WORK_BUILD_SOURCE_COMMIT ' + json.dumps(head) + '\n')
    stream.write('#define QIGUANG_WORK_BUILD_SOURCE_DIRTY ' + str(int(bool(status))) + '\n')
    stream.write('#define QIGUANG_WORK_PROFILE_JSON ' + json.dumps(json.dumps(profile, separators=(',', ':'))) + '\n')
source['header_sha256'] = hashlib.sha256((output / 'build-source.h').read_bytes()).hexdigest()
with (output / 'build-source.json').open('x') as stream:
    json.dump(source, stream, sort_keys=True, indent=2)
    stream.write('\n')
PY
xcrun --sdk macosx clang++ -fobjc-arc -std=c++17 -O2 -Wall -Wextra \
  -Wno-unused-parameter -mmacosx-version-min=15.0 -DPET_INSTRUMENTATION \
  -include "$out/build-source.h" \
  -framework AppKit -framework Foundation -framework MetalKit -framework QuartzCore -framework ImageIO \
  "$here/PortraitView.mm" "$here/WorkshopPlayer.mm" "$here/QiguangWorkClosingSample.mm" \
  -lz -o "$out/$executable"
python3 -B - "$out" "$here/../../.." "$profile" "$executable" <<'PY'
import hashlib
import json
import pathlib
import subprocess
import sys
output, repo = pathlib.Path(sys.argv[1]).resolve(), pathlib.Path(sys.argv[2]).resolve()
def git(*args):
    return subprocess.check_output(['git', '-C', str(repo), *args], text=True).rstrip('\n')
before = json.loads((output / 'build-source.json').read_text())
try:
    same = before['header_sha256'] == hashlib.sha256((output / 'build-source.h').read_bytes()).hexdigest() and \
        before['source_commit'] == git('rev-parse', '--verify', 'HEAD') and \
        before['git_status'] == git('status', '--porcelain=v1', '--untracked-files=all') and \
        all(hashlib.sha256((repo / name).read_bytes()).hexdigest() == digest
            for name, digest in before['input_sha256'].items())
except (OSError, subprocess.SubprocessError):
    same = False
if not same:
    (output / sys.argv[4]).unlink(missing_ok=True)
    raise SystemExit('Source commit, worktree status or a compilation input changed during the build')
PY
