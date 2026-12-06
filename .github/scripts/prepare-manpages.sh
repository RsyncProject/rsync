#!/bin/sh
set -eu

venv="${RUNNER_TEMP:?}/rsync-manpages"
python3 -m venv "$venv"
PATH="$venv/bin:$PATH"
export PATH
"$venv/bin/python3" -m pip install --disable-pip-version-check --no-cache-dir 'commonmark==0.9.2'
printf '%s\n' "$venv/bin" >>"${GITHUB_PATH:?}"
