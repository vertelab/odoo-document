#!/usr/bin/env python3
"""Tests for the capability registry (tasks 4.1, 4.2, 4.4).

`static/src/js/registry.js` is plain JavaScript and runs in the browser; there
is no browser on this machine. What CAN be tested here is the pure logic in
that file: what `register` stores and what `resolve` returns. That is where the
silent bugs live — a viewer that lands in the editor preference list, or a
second module that replaces a backend instead of appending to it, produces a
click that opens the wrong editor with no error anywhere.

This script loads `registry.js` under Node and asserts the behaviour the spec
requires. It is not part of the Odoo suite (it needs `node`), so run it
explicitly:

    python3 tests/test_registry_js.py

Exit code 0 = all assertions passed.
"""

import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.dirname(HERE)
REGISTRY = os.path.join(MODULE, "static", "src", "js", "registry.js")

# `registry.js` is an ES module. Node loads it as one only from a file with a
# .mjs extension (or a package with "type": "module"), so the module's
# `export` statements are rewritten to a CommonJS shim before it is required —
# the FILE under test is still the real file, untouched.
NODE_SCRIPT = r"""
const fs = require("fs");
const source = fs.readFileSync(%(registry)s, "utf8");
const shim = source
  .replace(/^export function /gm, "function ")
  + "\nmodule.exports = {register, resolve};\n";
const Module = require("module");
const m = new Module(%(registry)s);
m._compile(shim, %(registry)s);
const {register, resolve} = m.exports;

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

/* ---------------------------------------------------------------- */
/* 4.1 register + resolve for a single capability                   */
/* ---------------------------------------------------------------- */
register("excalidraw", {
  field: "can_open_in_excalidraw",
  method: "open_in_excalidraw_action",
});
check(
  "4.1 a single capability resolves to that pair",
  resolve("excalidraw"),
  [{field: "can_open_in_excalidraw", method: "open_in_excalidraw_action"}]
);
check(
  "4.1 the extension is matched case-insensitively",
  resolve("ExcaliDraw").length,
  1
);

/* An extension SET registers every extension in it. */
register(["docx", "xlsx"], {
  backends: [{field: "can_open_in_collabora", method: "open_in_collabora_action"}],
});
check("4.1 an extension set registers each extension", [resolve("docx").length, resolve("xlsx").length], [1, 1]);

/* Two editors on one extension set append, they do not replace. */
register(["docx", "xlsx"], {
  backends: [{field: "can_open_in_euro_office", method: "open_in_euro_office_action"}],
});
check(
  "4.1 a second backend is appended, not replaced",
  resolve("docx").map(function (c) { return c.field; }),
  ["can_open_in_collabora", "can_open_in_euro_office"]
);

/* ---------------------------------------------------------------- */
/* 4.2 an unregistered extension resolves to []                     */
/* ---------------------------------------------------------------- */
check("4.2 an unregistered extension resolves to []", resolve("pdf"), []);
check("4.2 an empty extension resolves to []", resolve(""), []);
check("4.2 undefined resolves to []", resolve(undefined), []);

/* ---------------------------------------------------------------- */
/* 4.4 a viewer is never resolved from the editor preference list   */
/* ---------------------------------------------------------------- */
register("eml", {field: "can_open_in_eml", method: "open_in_eml_action"});
check(
  "4.4 the eml viewer resolves to the viewer only",
  resolve("eml"),
  [{field: "can_open_in_eml", method: "open_in_eml_action"}]
);

/* A viewer registered for an office extension is tried AFTER the editors. */
register("docx", {field: "can_open_in_viewer", method: "open_in_viewer_action"});
check(
  "4.4 an editor backend comes before a single capability on the same extension",
  resolve("docx").map(function (c) { return c.field; }),
  ["can_open_in_collabora", "can_open_in_euro_office", "can_open_in_viewer"]
);

console.log("");
if (failures) {
  console.log(failures + " assertion(s) FAILED");
  process.exit(1);
}
console.log("all assertions passed");
"""


def main():
    node = shutil.which("node")
    if not node:
        print(
            "node is not installed; the registry JS cannot be tested here.",
            file=sys.stderr,
        )
        return 2

    script = NODE_SCRIPT % {"registry": json.dumps(REGISTRY)}
    result = subprocess.run(
        [node, "-e", script], capture_output=True, text=True
    )
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
