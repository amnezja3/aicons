#!/usr/bin/env bash
set -euo pipefail
sudo apt-get update && sudo apt-get install -y devscripts debhelper dh-python python3-all pybuild-plugin-pyproject
dpkg-buildpackage -us -uc -b
