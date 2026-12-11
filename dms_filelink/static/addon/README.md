# static/addon

`odoo-filelink.xpi` is served by `GET /odoo-filelink.xpi` with
`Content-Type: application/x-xpinstall` — the header that makes a click
install the add-on instead of downloading a zip.

The file is **not** committed here. It is a build artefact: signed at ATN
(`web-ext sign --channel unlisted`) and copied in by the deploy. A missing
file is a deploy that has not happened; the route answers 404 and logs it.

The source lives in `vertelab/plan` under `dms-filelink/` (the add-on) and
`dms_filelink/addon/` once it moves into this repo.

## Why not in the repo

A signed `.xpi` is a binary with a signature that expires with the version.
Committing one means the repo carries a stale artefact that looks current.
The deploy copies the signed file in; the build is reproducible from source.
