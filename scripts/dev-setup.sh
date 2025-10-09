#!/usr/bin/env bash
set -euo pipefail
pipx install "git+https://github.com/amnezja3/aicons.git#egg=aicons"
aicons --setup-system || true
