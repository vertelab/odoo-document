#!/usr/bin/env python3
"""Tests for the capability resolution on the record (task 4.3).

The registry says WHICH capability to try for an extension; whether the module
that owns that capability is installed is decided by reading the field on
`dms.file`. A field that does not exist makes the read THROW — Odoo raises
`ValueError: Invalid field 'x' on model 'dms.file'` and does not return
undefined — so `_resolveCapability` reads one field at a time and treats a
failed read as "not installed".

The office extension set has two backends, each owned by a different module.
Exactly one of them may be installed. This test drives `_resolveCapability`
with a stubbed `orm.read` that throws for the field of the absent module and
asserts that the installed backend wins — the behaviour that decides which
editor a `.docx` opens in.

It is not part of the Odoo suite (it needs `node`), so run it explicitly:

    python3 tests/test_capability_resolve_js.py

Exit code 0 = all assertions passed.
"""

import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.dirname(HERE)
PATCH_FILE = os.path.join(
    MODULE, "static", "src", "js", "file_kanban_record.esm.js"
)

# The file under test is an ES module whose only imports are `patch` and the
# registry — neither is exercised by `_resolveCapability`, so the imports are
# stripped and the patched object literal is exported instead. The method
# bodies are the real ones, untouched.
NODE_SCRIPT = r"""
const fs = require("fs");

let source = fs.readFileSync(%(patch_file)s, "utf8");
source = source.replace(/^import .*$/gm, "");
source = source.replace(
  /patch\(FileKanbanRecord\.prototype, \{/,
  "module.exports = {"
);
source = source.replace(/\}\);\s*$/, "};");

const Module = require("module");
const m = new Module(%(patch_file)s);
m._compile(source, %(patch_file)s);
const impl = m.exports;

let failures = 0;
function check(label, actual, expected) {
  const ok = JSON.stringify(actual) === JSON.stringify(expected);
  if (!ok) {
    failures++;
    console.log("FAIL " + label);
    console.log("     expected: " + JSON.stringify(expected));
    console.log("     actual:   " + JSON.stringify(actual));
  } else {
    console.log("ok   " + label);
  }
}

const OFFICE = [
  {field: "can_open_in_collabora", method: "open_in_collabora_action"},
  {field: "can_open_in_euro_office", method: "open_in_euro_office_action"},
];

/*
 * A record whose orm throws for the field of a module that is not installed —
 * the same rejection `ValueError: Invalid field` produces over JSON-RPC.
 */
function recordWith(installed) {
  return {
    props: {record: {data: {id: 7}}},
    env: {
      services: {
        orm: {
          read(model, ids, fields) {
            const field = fields[0];
            if (!(field in installed)) {
              return Promise.reject(
                new Error(
                  "ValueError: Invalid field '" + field +
                    "' on model 'dms.file'"
                )
              );
            }
            return Promise.resolve(
              ids.map(function () {
                const row = {};
                row[field] = installed[field];
                return row;
              })
            );
          },
        },
      },
    },
  };
}

(async function () {
  /* 4.3 — the first backend's module is absent, the second is installed. */
  const euroOnly = recordWith({can_open_in_euro_office: true});
  check(
    "4.3 an absent field is skipped and the installed backend resolves",
    await impl._resolveCapability.call(euroOnly, OFFICE),
    OFFICE[1]
  );

  /* The reverse install order resolves to the first backend. */
  const collaboraOnly = recordWith({can_open_in_collabora: true});
  check(
    "4.3 the first backend wins when both fields exist",
    await impl._resolveCapability.call(collaboraOnly, OFFICE),
    OFFICE[0]
  );

  /* Both fields absent: no capability — the click falls through to preview. */
  const neither = recordWith({});
  check(
    "4.3 no installed backend resolves to undefined",
    (await impl._resolveCapability.call(neither, OFFICE)) === undefined,
    true
  );

  /* The field exists but is False for this file: the format is not editable
   * in that backend, so the next one is tried (no throw involved). */
  const notOpenable = recordWith({
    can_open_in_collabora: false,
    can_open_in_euro_office: true,
  });
  check(
    "4.3 a false field moves on to the next backend",
    await impl._resolveCapability.call(notOpenable, OFFICE),
    OFFICE[1]
  );

  /* A single capability (the .eml viewer) is resolved the same way. */
  const eml = recordWith({can_open_in_eml: true});
  check(
    "4.3 a single capability resolves when its field is true",
    await impl._resolveCapability.call(eml, [
      {field: "can_open_in_eml", method: "open_in_eml_action"},
    ]),
    {field: "can_open_in_eml", method: "open_in_eml_action"}
  );
  check(
    "4.3 an empty capability list resolves to undefined",
    (await impl._resolveCapability.call(eml, [])) === undefined,
    true
  );

  console.log("");
  if (failures) {
    console.log(failures + " assertion(s) FAILED");
    process.exit(1);
  }
  console.log("all assertions passed");
})();
"""


def main():
    node = shutil.which("node")
    if not node:
        print(
            "node is not installed; the click patch JS cannot be tested here.",
            file=sys.stderr,
        )
        return 2

    script = NODE_SCRIPT % {"patch_file": json.dumps(PATCH_FILE)}
    result = subprocess.run(
        [node, "-e", script], capture_output=True, text=True
    )
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
