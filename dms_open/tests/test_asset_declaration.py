#!/usr/bin/env python3
"""Tests for the asset declaration of the click patch (task 4.5).

After `dms_excalidraw` lost its `file_kanban_record.esm.js`, exactly one
module may declare the click patch in `web.assets_backend`. Two declarations
would patch `FileKanbanRecord.onGlobalClick` twice — `super` would be the other
patch, and a click would open the editor twice (or claim the event before the
preview and then claim it again).

This is a repository-level fact, checkable without a database: read every
`__manifest__.py` and count the declarations. Run it explicitly:

    python3 tests/test_asset_declaration.py

Exit code 0 = all assertions passed.
"""

import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.dirname(HERE)
REPO = os.path.dirname(MODULE)

PATCH = "file_kanban_record.esm.js"
REGISTRY = "dms_open/static/src/js/registry.js"
BUNDLE = "web.assets_backend"


def _manifests():
    """Yield (module name, parsed manifest dict) for every module in the repo."""
    for name in sorted(os.listdir(REPO)):
        path = os.path.join(REPO, name, "__manifest__.py")
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as handle:
            yield name, ast.literal_eval(handle.read())


def _backend_files(manifest):
    return list((manifest.get("assets") or {}).get(BUNDLE, []))


def main():
    failures = []

    declared = [
        (name, entry)
        for name, manifest in _manifests()
        for entry in _backend_files(manifest)
        if entry.endswith(PATCH)
    ]

    # 4.5 — exactly one declaration of the patch, in dms_open.
    if len(declared) != 1:
        failures.append(
            "%s is declared %d times in %s: %r"
            % (PATCH, len(declared), BUNDLE, declared)
        )
    else:
        name, entry = declared[0]
        if name != "dms_open":
            failures.append(
                "%s is declared by %s, not by dms_open" % (PATCH, name)
            )
        else:
            print("ok   4.5 the click patch is declared once, by dms_open")

    # The register files are declared by the modules that own the formats, so
    # an absent module contributes nothing to the registry.
    registers = {
        os.path.basename(entry)
        for _, manifest in _manifests()
        for entry in _backend_files(manifest)
        if "/static/src/js/register_" in entry
    }
    for expected in ("register_excalidraw.js", "register_eml.js"):
        if expected not in registers:
            failures.append("%s is not declared in %s" % (expected, BUNDLE))
        else:
            print("ok   %s is declared in %s" % (expected, BUNDLE))

    # The registry must be in the same bundle as the patch, or a contributing
    # module's `import {register} from "@dms_open/js/registry"` has no module
    # to resolve against.
    if not any(
        entry.endswith(REGISTRY)
        for _, manifest in _manifests()
        for entry in _backend_files(manifest)
    ):
        failures.append("%s is not declared in %s" % (REGISTRY, BUNDLE))
    else:
        print("ok   the registry is declared in %s" % BUNDLE)

    # dms_excalidraw no longer owns the click: its backend assets must not
    # name the office extensions or the `eml` viewer.
    for name, manifest in _manifests():
        if name != "dms_excalidraw":
            continue
        for entry in _backend_files(manifest):
            path = os.path.join(REPO, name, entry[len(name) + 1 :])
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as handle:
                source = handle.read()
            for needle in ("can_open_in_eml", "can_open_in_collabora",
                           "can_open_in_euro_office", "OFFICE_EXTENSIONS"):
                if needle in source:
                    failures.append(
                        "%s still names %s in %s" % (name, needle, entry)
                    )

    print("")
    if failures:
        for failure in failures:
            print("FAIL " + failure)
        print("%d assertion(s) FAILED" % len(failures))
        return 1
    print("all assertions passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
