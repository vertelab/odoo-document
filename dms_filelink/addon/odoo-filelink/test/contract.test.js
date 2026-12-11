#!/usr/bin/env node
/**
 * Contract test: the add-on's expectations against the server's responses.
 *
 * WHY THIS EXISTS
 * ===============
 * The provider and the server are two codebases in two repos. The failure
 * mode is silent drift: the server renames `expires_at`, the provider reads
 * `undefined`, and the message shows no expiry — nobody notices until a
 * customer asks why the link has no date.
 *
 * This test reads the server's controller source and asserts that every
 * field the provider reads is produced. It does not need a running Odoo; it
 * needs the source, which is where the contract lives.
 *
 * Run: node test/contract.test.js
 */

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";

const here = dirname(fileURLToPath(import.meta.url));
const provider = join(here, "..");

// The server is the module this add-on lives inside: ../../../controllers
// from test/. A relative path, because the add-on moves with the module.
const SERVER_DIR = join(here, "..", "..", "..", "controllers");
const server = [
	readFileSync(join(SERVER_DIR, "main.py"), "utf8"),
	readFileSync(join(SERVER_DIR, "filelink.py"), "utf8"),
].join("\n");

const background = readFileSync(join(provider, "background.js"), "utf8");
const manifest = JSON.parse(
	readFileSync(join(provider, "manifest.json"), "utf8"),
);

let failures = 0;
function check(name, fn) {
	try {
		fn();
		console.log(`ok   ${name}`);
	} catch (error) {
		failures += 1;
		console.error(`FAIL ${name}\n     ${error.message}`);
	}
}

// ── The upload response ────────────────────────────────────────────────

check("the server returns `url`", () => {
	assert.match(server, /"url":\s*link\.url/);
});

check("the server returns `link_id`", () => {
	assert.match(server, /"link_id":\s*link\.id/);
});

check("the server returns `expires_at`", () => {
	assert.match(server, /"expires_at":\s*link\.expires_at\.isoformat/);
});

check("the server returns `max_downloads`", () => {
	assert.match(server, /"max_downloads":\s*link\.max_downloads/);
});

// ── What the provider reads ────────────────────────────────────────────

check("the provider reads `url`", () => {
	assert.match(background, /result\.url/);
});

check("the provider reads `link_id`", () => {
	assert.match(background, /result\.link_id/);
});

check("the provider reads `expires_at`", () => {
	assert.match(background, /result\.expires_at/);
});

check("the provider reads `max_downloads`", () => {
	assert.match(background, /result\.max_downloads/);
});

// ── The policy response ────────────────────────────────────────────────

// The provider reads these from the policy and shows them in the dialog.
for (const field of [
	"max_days",
	"default_days",
	"max_downloads",
	"default_downloads",
]) {
	check(`the policy returns and the provider reads \`${field}\``, () => {
		assert.match(server, new RegExp(`"${field}":`));
		assert.match(background, new RegExp(`policy\\.${field}`));
	});
}

// max_size_mb is the server's cap; the provider does not read it from the
// policy — it is enforced server-side and surfaced through the account's
// uploadSizeLimit. The server must still return it for the settings page.
check("the policy returns `max_size_mb`", () => {
	assert.match(server, /"max_size_mb":/);
});

// ── The routes ─────────────────────────────────────────────────────────

check("the upload route path matches what the provider posts to", () => {
	assert.match(server, /"\/dms\/filelink\/upload"/);
	assert.match(background, /\/dms\/filelink\/upload/);
});

check("the policy route path matches", () => {
	assert.match(server, /"\/dms\/filelink\/policy"/);
	assert.match(background, /\/dms\/filelink\/policy/);
});

check("the revoke route path matches", () => {
	assert.match(server, /"\/dms\/filelink\/revoke"/);
	assert.match(background, /\/dms\/filelink\/revoke/);
});

check("the revoke body field matches", () => {
	assert.match(server, /request\.params\.get\("link_id"\)/);
	assert.match(background, /link_id:\s*upload\.linkId/);
});

check("the upload is authenticated, not token-scoped", () => {
	assert.match(
		server,
		/\/dms\/filelink\/upload"[\s\S]{0,200}auth="user"/,
	);
});

check("the drop routes are gone", () => {
	assert.doesNotMatch(server, /\/upload\/abort/);
	assert.doesNotMatch(server, /def drop\(/);
});

// ── The multipart field name ───────────────────────────────────────────

check("the multipart field name matches", () => {
	assert.match(server, /files\.get\("file"\)/);
	assert.match(background, /form\.append\("file"/);
});

// ── The session ────────────────────────────────────────────────────────

check("the provider authenticates against /web/session/authenticate", () => {
	assert.match(background, /\/web\/session\/authenticate/);
});

check("every authenticated call sends the cookie jar", () => {
	// Set-Cookie is a forbidden response header, so the session is carried
	// by the cookie jar and `credentials: "include"`, not by a variable.
	// Count the authenticated endpoints and the include-options: they must
	// match, or one call would go out without the session.
	// `fetch(` opens each call; count those whose URL is an authenticated
	// endpoint. A comment that mentions the path is not a call.
	const authenticated = [
		...background.matchAll(/fetch\(\s*`[^`]*(session\/authenticate|dms\/filelink\/(policy|upload|revoke))/g),
	].length;
	// Strip comment lines first: the docstrings explain the mechanism and
	// would otherwise count as calls.
	const code = background
		.split("\n")
		.filter((line) => !/^\s*(\/\/|\*|\/\*)/.test(line))
		.join("\n");
	const includes = [...code.matchAll(/credentials:\s*"include"/g)].length;
	assert.ok(authenticated >= 4, `expected at least four calls, got ${authenticated}`);
	assert.equal(
		includes,
		authenticated,
		`${authenticated} authenticated calls but ${includes} with credentials`,
	);
});

check("the password is sent once and not stored", () => {
	// The password variable must not reach storage.local.set.
	const sets = background.match(/storage\.local\.set\([^)]*\)/g) || [];
	for (const call of sets) {
		assert.ok(!/password/i.test(call), `a local.set stores a password: ${call}`);
	}
});

// ── The templateInfo contract ──────────────────────────────────────────

check("the provider sets download_expiry_date.timestamp", () => {
	assert.match(
		background,
		/download_expiry_date\s*=\s*\{[\s\S]{0,80}timestamp:/,
	);
});

check("the provider sets download_limit", () => {
	assert.match(background, /download_limit:/);
});

// ── No client-side encryption ──────────────────────────────────────────

check("the provider does not encrypt before upload", () => {
	assert.doesNotMatch(background, /crypto\.subtle|encrypt\(/);
});

// ── The token is never logged ──────────────────────────────────────────

check("configured is re-evaluated when the settings change", () => {
	// Setting it once at onAccountAdded leaves it false forever — the account
	// is added before the user has entered anything, and every upload then
	// opens the settings page instead of uploading.
	assert.match(background, /storage\.onChanged\.addListener/);
	assert.match(background, /async function syncAccount/);
	// And once at startup, for settings saved in a previous session.
	assert.match(background, /^syncAccount\(\);$/m);
});

check("the provider never logs the session or the password", () => {
	const consoleCalls = background.match(/console\.\w+\([^)]*\)/g) || [];
	for (const call of consoleCalls) {
		assert.ok(
			!/sessionId|password/i.test(call),
			`a console call mentions a credential: ${call}`,
		);
	}
});

// ── The add-on hosting routes ──────────────────────────────────────────

check("the server serves the .xpi with the install content type", () => {
	assert.match(server, /"\/odoo-filelink\.xpi"/);
	assert.match(server, /"application\/x-xpinstall"/);
});

check("the server serves the update manifest", () => {
	assert.match(server, /"\/odoo-filelink-updates\.json"/);
});

check("the add-on id in the manifest matches the update manifest", () => {
	const id = manifest.browser_specific_settings.gecko.id;
	assert.ok(id, "no add-on id in the manifest");
	assert.ok(server.includes(id), `the server does not serve ${id}`);
});

check("the manifest has an update_url", () => {
	assert.ok(
		manifest.browser_specific_settings.gecko.update_url,
		"no update_url — an unlisted add-on would never update",
	);
});

console.log(
	failures === 0
		? "\nAll contract checks passed."
		: `\n${failures} contract check(s) failed.`,
);
process.exit(failures === 0 ? 0 : 1);
