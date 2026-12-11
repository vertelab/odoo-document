# dms_filelink — the add-on source

This directory is the source of the Thunderbird add-on that the Odoo module
`dms_filelink` distributes. The module hosts the **signed** `.xpi` from its
`static/addon/`; this is the code that builds it.

```
dms_filelink/                  ← the Odoo module (vertelab/odoo-document)
├── controllers/               ← the routes the add-on calls
├── models/
├── static/addon/              ← the signed .xpi, put there by the deploy
└── addon/                     ← this directory
    ├── README.md
    ├── MANUAL_TEST.md
    ├── policies.example.json
    └── odoo-filelink/         ← the add-on
        ├── manifest.json
        ├── background.js
        ├── options/
        ├── session/
        ├── _locales/
        └── test/contract.test.js
```

## The add-on

A Thunderbird Filelink provider for Odoo. When you attach a file above
Thunderbird's size threshold, it uploads the file as you and puts a link in
the message instead.

**Does:** upload the file, return the link, report the link's expiry and
download limit to Thunderbird, revoke the link when you delete the upload.

**Does not:** encrypt the file. The bytes reach Odoo as they are, which is
what lets the document system scan them (ClamAV), read them (text
extraction) and index them. A client that encrypted would make the system
blind to its own documents.

## Settings

Three values, and one of them is never stored:

| Setting | What it is | Stored? |
|---|---|---|
| **Odoo base URL** | The address of the Odoo instance | Yes |
| **Username** | Your Odoo login | Yes |
| **Password** | Used once to open a session | **No** |

The password is sent to `/web/session/authenticate`, which returns a session
id. The password is dropped; the session id lives in the add-on's memory and
dies with the Thunderbird process. After a restart you are asked again — that
is deliberate, because the alternative is keeping your Odoo password on disk.

In a managed environment the base URL may be set by policy and the field will
be greyed out. The username and password are never set by policy.

## What happens on an upload

1. The add-on asks Odoo what is allowed: maximum size, and the default and
   maximum lifetime and download count.
2. A small window asks how long the link should live and how many downloads
   it allows. It shows the server's defaults; you may lower them, never raise
   them.
3. The file is uploaded and lands in **Documents → Filelink → <your login>**.
4. The message gets the link, with its expiry and download limit.

## Revoking a link

Delete the uploaded file in Thunderbird (the attachment's menu). The add-on
calls the revoke endpoint, which invalidates the link — it stops working on
the next request.

To revoke from Odoo instead: **Documents → Public Links**, find the link and
press **Revoke**. That works even if the add-on is gone.

## Testing it

`MANUAL_TEST.md` walks through the whole thing — load the add-on, configure
it, upload, check the link, the access log, a revocation, and what each
failure looks like.

Three checks run without Thunderbird:

```bash
cd addon/odoo-filelink
./test/run-all.sh
```

| Check | What it proves |
|---|---|
| `test/contract.test.js` | The add-on and the server agree: every field the provider reads is produced, the route paths match, the add-on id matches the update manifest, credentials never reach a console call |
| `test/background.test.js` | The add-on's own code: `configured` is re-evaluated when the settings change, the File part is non-empty, the password never reaches storage, a bad login stops before the upload |
| `web-ext lint --self-hosted` | The manifest is valid for a self-distributed add-on |

**What none of them can check:** what Thunderbird does with a File, how a
window looks, whether the session cookie is sent. Every defect in this
add-on so far was found in a real client — `configured` never set, `%S`
instead of `$1`, a clipped window. The mock catches the ones that are
mistakes in our code; it cannot catch the ones that are Thunderbird's
behaviour.

## Installing

The add-on is self-distributed and signed unlisted at ATN — it is not in
ATN's public listing. **Odoo serves it**, so there is one URL to give a
customer:

```
https://dms.example.com/odoo-filelink.xpi
```

The route answers with `Content-Type: application/x-xpinstall`, which is what
makes a click install the add-on instead of downloading a zip.

For development, load it from source: `about:debugging` → **This
Thunderbird** → **Load Temporary Add-on** → pick `manifest.json`.

## For administrators

`policies.json` (or GPO/Intune) installs and pins the add-on, and can
pre-fill the base URL. See `policies.example.json`.

**Neither the username nor the password is in the policy.** A policy file is
world-readable, and the password is not stored anywhere at all.

## Publishing a new version

```bash
cd addon/odoo-filelink
web-ext build --source-dir . --artifacts-dir dist/
web-ext sign --api-key "$ATN_KEY" --api-secret "$ATN_SECRET" \
             --channel unlisted --artifacts-dir dist/
```

The signed `.xpi` is copied into the module's `static/addon/` as
`odoo-filelink.xpi` — the deploy does that, not this directory. The `update_url` in the manifest points at
`/odoo-filelink-updates.json`, which Odoo serves with the current version —
without it an unlisted add-on never updates.

## Licence

LGPL-3.0-or-later.
