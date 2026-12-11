#!/usr/bin/env node
/**
 * background.js under a mock — the half that does not need Thunderbird.
 *
 * The contract test checks that the add-on and the server agree on field
 * names. This one runs the add-on's own code and checks that it does what
 * it says: that `configured` is re-evaluated, that the File is appended
 * without being re-wrapped, that the session is proven by uid, that the
 * password never reaches storage.
 *
 * Run: node test/background.test.js
 */

import assert from "node:assert/strict";

import {
	calls,
	jsonResponse,
	loadBackground,
	makeFile,
	pushResponse,
	reset,
	setLocal,
} from "./mock-browser.js";

let failures = 0;
async function check(name, fn) {
	try {
		await fn();
		console.log(`ok   ${name}`);
	} catch (error) {
		failures += 1;
		console.error(`FAIL ${name}\n     ${error.message}`);
	}
}

const SETTINGS = {
	baseUrl: "https://dms.example.com",
	login: "anders@example.com",
	db: "ledningssystem",
};

const POLICY = {
	max_size_mb: 1024,
	max_days: 30,
	default_days: 7,
	max_downloads: 100,
	default_downloads: 10,
};

/**
 * Drive one upload end to end.
 *
 * The two windows are answered by sending the message the page would send.
 * `askPassword` and `askLimits` wait on `runtime.onMessage`, so the mock
 * listener is the answer.
 */
async function runUpload({ password = "hemligt", days = 7, downloads = 10 } = {}) {
	reset();
	setLocal(SETTINGS);
	await loadBackground();

	// authenticate
	pushResponse(jsonResponse({ result: { uid: 2 } }));
	// policy
	pushResponse(jsonResponse(POLICY));
	// upload
	pushResponse(
		jsonResponse(
			{
				ok: true,
				url: "https://dms.example.com/dms/link/abc",
				link_id: 42,
				expires_at: "2026-12-18T10:00:00",
				max_downloads: downloads,
			},
			{ status: 201 },
		),
	);

	const upload = calls.listeners.onFileUpload;
	assert.ok(upload, "onFileUpload was not registered");

	const pending = upload({ id: "account-1" }, {
		id: "file-1",
		name: "matomo-raw.tar.gz",
		data: makeFile("matomo-raw.tar.gz", "x".repeat(1024)),
	});

	// Answer the two windows in the order they open.
	for (let i = 0; i < 2; i += 1) {
		await new Promise((resolve) => setTimeout(resolve, 0));
		const listener = calls.listeners["runtime.onMessage"];
		assert.ok(listener, "no window message listener");
		if (i === 0) {
			listener({ type: "odoo-filelink-session", password });
		} else {
			listener({
				type: "odoo-filelink-limits",
				days,
				maxDownloads: downloads,
			});
		}
	}

	return pending;
}

// ── The upload ─────────────────────────────────────────────────────────

await check("an upload returns url and templateInfo", async () => {
	const result = await runUpload();
	assert.equal(result.url, "https://dms.example.com/dms/link/abc");
	assert.equal(result.templateInfo.download_limit, 10);
	assert.ok(result.templateInfo.download_expiry_date.timestamp);
});

await check("the file part is non-empty and keeps its name", async () => {
	await runUpload();
	const uploadCall = calls.fetch.find((c) =>
		c.url.endsWith("/dms/filelink/upload"),
	);
	assert.ok(uploadCall, "no upload call");
	const body = uploadCall.options.body;
	const file = body.get("file");
	assert.ok(file, "no file part");
	assert.equal(file.name, "matomo-raw.tar.gz");
	assert.ok(file.size > 0, "the file part is empty");
});

// NOTE: this does NOT prove the append form is right.
//
// The "Empty file" defect was: form.append("file", data, name) re-wrapped
// the File and Thunderbird produced a zero-byte part. In Node both forms
// work — `form.append("file", data)` and `form.append("file", data, name)`
// give the same non-empty part — so a regression to the broken form would
// pass here. Only a real Thunderbird can tell.
//
// The console.info in background.js exists for that reason: it states
// dataSize before the request, and that is the number a person checks.

await check("days and max_downloads travel with the upload", async () => {
	await runUpload({ days: 3, downloads: 5 });
	const uploadCall = calls.fetch.find((c) =>
		c.url.endsWith("/dms/filelink/upload"),
	);
	assert.equal(uploadCall.options.body.get("days"), "3");
	assert.equal(uploadCall.options.body.get("max_downloads"), "5");
});

await check("every authenticated call sends credentials", async () => {
	await runUpload();
	for (const call of calls.fetch) {
		assert.equal(
			call.options.credentials,
			"include",
			`${call.url} has no credentials: "include"`,
		);
	}
});

await check("the password is never written to storage", async () => {
	await runUpload({ password: "hemligt-lösenord" });
	for (const write of calls.storageSet) {
		assert.ok(
			!JSON.stringify(write).includes("hemligt-lösenord"),
			`a storage write contains the password: ${JSON.stringify(write)}`,
		);
	}
});

await check("a bad login fails before any upload", async () => {
	reset();
	setLocal(SETTINGS);
	await loadBackground();
	// Odoo answers 200 with uid null for a bad login.
	pushResponse(jsonResponse({ result: { uid: null } }));

	const upload = calls.listeners.onFileUpload;
	const pending = upload({ id: "account-1" }, {
		id: "file-1",
		name: "x.tar.gz",
		data: makeFile("x.tar.gz", "x"),
	});
	await new Promise((resolve) => setTimeout(resolve, 0));
	calls.listeners["runtime.onMessage"]({
		type: "odoo-filelink-session",
		password: "fel",
	});

	await assert.rejects(pending);
	assert.equal(
		calls.fetch.filter((c) => c.url.endsWith("/upload")).length,
		0,
		"an upload was attempted after a failed login",
	);
});

await check("an unconfigured add-on refuses with a message", async () => {
	reset();
	setLocal({ baseUrl: "", login: "", db: "" });
	await loadBackground();
	const upload = calls.listeners.onFileUpload;
	await assert.rejects(
		upload({ id: "account-1" }, {
			id: "file-1",
			name: "x",
			data: makeFile("x", "x"),
		}),
	);
});

// ── The account state ──────────────────────────────────────────────────

await check("configured is true when the settings are saved", async () => {
	reset();
	setLocal(SETTINGS);
	await loadBackground();
	// The startup call runs at load; let it settle.
	await new Promise((resolve) => setTimeout(resolve, 0));
	const update = calls.accountUpdates.at(-1);
	assert.ok(update, "no updateAccount call");
	assert.equal(update.properties.configured, true);
});

await check("configured is false when nothing is saved", async () => {
	reset();
	setLocal({ baseUrl: "", login: "", db: "" });
	await loadBackground();
	await new Promise((resolve) => setTimeout(resolve, 0));
	const update = calls.accountUpdates.at(-1);
	assert.equal(update.properties.configured, false);
});

await check("saving the settings re-evaluates configured", async () => {
	reset();
	setLocal({ baseUrl: "", login: "", db: "" });
	await loadBackground();
	await new Promise((resolve) => setTimeout(resolve, 0));
	calls.accountUpdates.length = 0;

	// The options page writes, then storage.onChanged fires.
	setLocal(SETTINGS);
	const listener = calls.listeners["storage.onChanged"];
	assert.ok(listener, "no storage.onChanged listener");
	await listener({ baseUrl: SETTINGS, login: SETTINGS.login }, "local");

	const update = calls.accountUpdates.at(-1);
	assert.ok(update, "no updateAccount after a settings change");
	assert.equal(update.properties.configured, true);
});

// ── The windows ────────────────────────────────────────────────────────

await check("the windows are large enough for their content", async () => {
	await runUpload();
	for (const window of calls.windows) {
		assert.ok(window.width >= 460, `window too narrow: ${window.width}`);
		assert.ok(window.height >= 380, `window too short: ${window.height}`);
	}
});

console.log(
	failures === 0
		? "\nAll background checks passed."
		: `\n${failures} background check(s) failed.`,
);
process.exit(failures === 0 ? 0 : 1);
