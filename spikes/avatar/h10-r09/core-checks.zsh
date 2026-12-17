#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
shasum -a 256 -c logs/runtime.sha256
h09_validate_stage tracking node cloth-check.mjs
h09_validate_stage cape node cape-check.mjs
h09_validate_stage single node single.mjs
h09_validate_stage contact ./run contact.py
h09_validate_stage book node book-check.cjs
h09_validate_stage binding node contact-check.mjs P03 P02
h09_validate_stage bookmarks node reading-check.mjs
h09_validate_stage motion node motion-check.mjs
h09_validate_stage timing node attention-check.mjs
h09_validate_stage social node company-check.mjs
h09_validate_stage archive ./run catalog.py
h09_validate_stage launch ./栖光相伴.command --test
h09_validate_stage previous ./回退H10-R08.command --test
h09_validate_stage layers ./run layers.py
h09_validate_stage surface ./run surface.py
h09_validate_stage pixels ./run pixels.py
h09_validate_stage gaps ./run gaps.py
exit "$failed"
