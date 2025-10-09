#!/usr/bin/env bash
set -euo pipefail
pipx install "git+https://github.com/ORG/aicons.git#egg=aicons"
aicons --setup-system || true
