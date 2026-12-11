# Manual test — odoo-filelink

A person who has never seen the add-on should be able to follow this and
verify that a large attachment becomes a working Odoo link, that the link
carries its expiry and download limit, that the file lands under the user's
own folder, and that the password is never kept.

**Why this is manual.** The add-on's JavaScript is syntax-checked and its
contract with the server is tested (`addon/odoo-filelink/test/contract.test.js`,
31 checks, no Odoo needed). What cannot be tested without a client is what
Thunderbird does with the provider: the compose window, the size threshold,
the `templateInfo` rendering, and the two dialogs.

## 0. Before you start

You need:

- A running Odoo with `dms_filelink` installed.
- Your own Odoo login and password.
- Thunderbird 140 or later.
- A file larger than the threshold you will set in step 3.

Check the server side first: **Documents → Configuration → Settings** should
show a **Filelink** block with a maximum upload size (1 GB by default).

## 1. Load the add-on

1. Open `about:debugging` in Thunderbird → **This Thunderbird**.
2. **Load Temporary Add-on** → pick `addon/odoo-filelink/manifest.json`.

**Expect:** the add-on appears with no error. A temporary add-on disappears
when Thunderbird restarts.

## 2. Configure it

1. Open the add-on's **Options**.

**Expect:** four fields — **Odoo base URL**, **Username**, **Password**,
**Database (optional)** — and an intro that says the password is not stored.

2. Enter the base URL (`https://dms.example.com`), your username and a
   **wrong** password. Save.

**Expect:** a red message with the reason from Odoo. Nothing is saved.

3. Enter the correct password and save.

**Expect:** "Saved." and the password field is cleared.

4. Open the browser console and inspect `browser.storage.local.get()`.

**Expect:** `baseUrl`, `login` and `db` — **no password**. This is the point
of the whole design; if a password is there, stop.

## 3. Set the threshold low enough to trigger

1. **Settings → Composition → Attachments → Filelink**.
2. Set the size threshold to **1 kB**.

**Expect:** the Odoo provider is listed and selectable.

## 4. Upload a file

1. Write a new message and attach a file larger than 1 kB.
2. When Thunderbird offers to convert it to a link, choose **Odoo**.

**Expect:**

- A window asking for the password (the session from step 2 died with the
  options page; this is the background process asking).
- Then a window asking **Days** and **Downloads**, pre-filled with the
  server's defaults.
- Then a notification "… uploaded. The link expires …".
- The attachment is replaced by a link to `/dms/link/<something>`, and the
  message states the expiry and the download limit.

3. Try to enter more days than the maximum shown in the help text.

**Expect:** the field refuses it (the input carries `max`), and if you get
past it the server refuses with a message naming the limit.

4. Send the message to yourself and open the link in a browser.

**Expect:** the file downloads without a login. Its name is the one you
attached.

5. Compare the downloaded file with the original.

```bash
cmp original.pdf downloaded.pdf && echo "identical"
```

**Expect:** `identical`. The add-on does not transform the bytes — if they
differ, something is encrypting or compressing before upload, which would
break the server's scanning and extraction.

## 5. Where the file landed

1. In Odoo, open **Documents → Filelink**.

**Expect:** a folder named after your login, created by the upload.

2. Open it.

**Expect:** the uploaded file, as a normal `dms.file`.

3. Open the file and press **Access Log**.

**Expect:** one row for the download in step 4 — outcome **Served**.

## 6. The password is not kept

1. Close Thunderbird completely and start it again.
2. Attach a file and choose **Odoo**.

**Expect:** the password window appears again. The add-on did not keep the
password to avoid asking — that is deliberate.

## 7. A refused upload keeps the attachment

1. In Odoo, lower **Maximum Upload Size** to 1 MB.
2. In Thunderbird, attach a 2 MB file and choose **Odoo**.

**Expect:** an error naming the limit, and **the attachment stays in the
message**. A provider that silently produced a broken link would be worse
than none.

3. Put the limit back.

## 8. Deleting the upload revokes the link

1. Attach a file, convert to a link, and note the URL.
2. In the message, delete the uploaded file (the attachment's menu →
   **Delete uploaded file**).
3. Open the URL in a browser.

**Expect:** **404**. The add-on called the revoke endpoint.

## 9. What a failure looks like

| Symptom | Likely cause |
|---|---|
| "Odoo Filelink is not configured" | Base URL or username empty in the settings |
| The password window keeps appearing | The session died; that is normal after a restart |
| "The instance does not publish its database list" | Fill in the **Database** field |
| "The file exceeds the N MB limit" | The server's maximum upload size; raise it or send a smaller file |
| An empty 413 with no message | The reverse proxy's limit is lower than Odoo's — lower the Odoo setting to match |
| No expiry in the message | The server returned no `expires_at` |
| The attachment is not converted | The threshold in step 3 is higher than the file |
