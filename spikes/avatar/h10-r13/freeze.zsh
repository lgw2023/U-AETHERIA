#!/bin/zsh
set -eu
cd "${0:A:h}"
shasum -a 256 upload.mjs reader.mjs attention.mjs company.mjs live.mjs turns.mjs body.mjs score.mjs viewer.py panel.html run r01.mjs bindings.py catalog.py 栖光相伴.command cloth.mjs fields.mjs torso.mjs registration.json register.py bench.py startup.py stance.mjs panels.mjs binding.mjs rig/*/atlas.png rig/*/layers.json close-clock.mjs close-pose.mjs page-paint.mjs page-scene.mjs leaf-clock.mjs folio.mjs schedule.mjs timing.mjs calibration.mjs contacts.json turn-atlas.png >logs/runtime.sha256
