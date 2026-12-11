#!/bin/bash
# All the checks that run without Thunderbird.
#
# The contract test: the add-on and the server agree on field names.
# The background test: the add-on's own code does what it says.
# web-ext lint: the manifest is valid for a self-distributed add-on.
#
# What none of them can check: what Thunderbird does with a File, how a
# window looks, whether the session cookie is sent. That needs a client.
set -e
cd "$(dirname "$0")/.."

echo "=== contract ==="
node test/contract.test.js

echo
echo "=== background ==="
node test/background.test.js

echo
echo "=== lint ==="
if command -v web-ext >/dev/null 2>&1; then
  # --ignore-files: test/ is not part of the add-on. Without it the linter
  # flags the mock's `new Function` and the shell script's extension.
  web-ext lint --self-hosted --ignore-files "test" "test/**"
else
  echo "web-ext not in PATH — skipping (npm i -g web-ext)"
fi
