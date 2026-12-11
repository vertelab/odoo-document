# static/addon

`odoo-filelink.xpi` is served by `GET /odoo-filelink.xpi` with
`Content-Type: application/x-xpinstall` — the header that makes a click
install the add-on instead of downloading a zip.

The file is **not** committed here. It is a build artefact: signed at ATN
(`web-ext sign --channel unlisted`) and copied in by the deploy. A missing
file is a deploy that has not happened; the route answers 404 and logs it.

## Where the source lives

`../addon/odoo-filelink/` — inside this module, because the module is what
distributes and hosts the add-on. The two directories are different things:

| Directory | What it holds |
|---|---|
| `addon/` | The source. Committed. Built into a `.xpi` by `web-ext build`. |
| `static/addon/` | The signed `.xpi`. Not committed. Put there by the deploy. |

## Why the .xpi is not in the repo

A signed `.xpi` is a binary with a signature that expires with the version.
Committing one means the repo carries a stale artefact that looks current.
The deploy copies the signed file in; the build is reproducible from source.

## Building it

```bash
cd addon/odoo-filelink
node test/contract.test.js          # 31 checks, no Odoo needed
web-ext lint --self-hosted          # 0 errors
web-ext build --artifacts-dir dist/
web-ext sign --channel unlisted --artifacts-dir dist/ \
  --api-key "$ATN_KEY" --api-secret "$ATN_SECRET"
cp dist/*.xpi ../../static/addon/odoo-filelink.xpi
```
