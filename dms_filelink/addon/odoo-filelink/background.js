/**
 * Odoo Filelink — a Thunderbird Filelink provider for Odoo.
 *
 * WHAT THIS IS
 * ============
 * Thunderbird's `cloudFile` API: a provider registers five listeners and
 * returns `{ url, templateInfo }` from `onFileUpload`. Thunderbird puts the
 * URL in the message and renders `templateInfo` (expiry, download limit)
 * itself.
 *
 * THE UPLOAD IS THE USER'S
 * ========================
 * A Filelink upload is a person sending a file from their own mailbox. It
 * authenticates as that person — their rights, their name on the access log.
 * Not a pre-configured token.
 *
 * THE PASSWORD IS USED ONCE
 * =========================
 * `/web/session/authenticate` takes login and password and returns a
 * `session_id` cookie. The password is used in that one request and dropped.
 * The session id lives in a module-level variable and dies with the
 * Thunderbird process; the next upload after a restart asks again.
 *
 * WHAT THIS IS NOT
 * ================
 * Not a fork of Thunderbird-Send. That add-on is ~1000 lines of client-side
 * E2E encryption and Send-protocol WebSocket streaming. None of it applies:
 * the file must reach Odoo as plaintext, or ClamAV cannot scan it, extraction
 * cannot read it, and the index cannot see it.
 */

/**
 * Whether this process has authenticated.
 *
 * NOT the session id: `Set-Cookie` is a forbidden response header and cannot
 * be read from JavaScript. The cookie lives in the add-on's cookie jar and
 * `credentials: "include"` sends it. This flag only says whether we have
 * logged in yet, so the password window is not shown twice.
 */
let authenticated = false;

/** Settings that persist between sessions. Never the password. */
async function getSettings() {
	// Managed storage first: an enterprise policy can pre-fill the domain.
	let managed = {};
	try {
		managed = await browser.storage.managed.get();
	} catch {
		// No policy installed. The normal case.
	}

	const local = await browser.storage.local.get({
		baseUrl: "",
		login: "",
		db: "",
		uploadSizeLimitMb: 1024,
	});

	return {
		baseUrl: (managed.baseUrl || local.baseUrl || "").replace(/\/+$/, ""),
		login: local.login || "",
		db: local.db || "",
		uploadSizeLimitMb: Number(local.uploadSizeLimitMb) || 1024,
		baseUrlFromPolicy: Boolean(managed.baseUrl),
	};
}

function notify(title, message) {
	browser.notifications.create({
		type: "basic",
		iconUrl: browser.runtime.getURL("icons/icon.svg"),
		title,
		message,
	});
}

/**
 * Open a session. Throws with a readable reason on failure.
 *
 * WHY THIS DOES NOT RETURN THE SESSION ID
 * =======================================
 * `Set-Cookie` is a forbidden response header: the browser strips it before
 * JavaScript sees it, whatever the permission. The cookie IS set — in the
 * add-on's cookie jar — but the code cannot read it.
 *
 * So the session is not carried in a variable. It is carried by the cookie
 * jar, and `credentials: "include"` on every later call sends it. What this
 * function returns is the database name, which the caller needs for the
 * settings page.
 *
 * A successful login is proven by `session_info.uid`: Odoo returns the user
 * id in the body, and null for a failed login.
 */
async function login(baseUrl, login, password, db) {
	const database = db || (await resolveDatabase(baseUrl));
	if (!database) {
		throw new Error(browser.i18n.getMessage("optionsDatabaseRequired"));
	}

	const response = await fetch(`${baseUrl}/web/session/authenticate`, {
		method: "POST",
		credentials: "include",
		headers: { "content-type": "application/json" },
		body: JSON.stringify({
			params: { db: database, login, password },
		}),
	});

	if (!response.ok) {
		throw new Error(`HTTP ${response.status}`);
	}

	const body = await response.json();
	if (body.error) {
		// Odoo puts the reason in error.data.message for a bad login.
		const reason =
			body.error.data?.message || body.error.message || "login failed";
		throw new Error(reason);
	}

	const info = body.result || {};
	if (!info.uid) {
		// Odoo answers 200 with uid: null for a bad login.
		throw new Error(browser.i18n.getMessage("optionsBadLogin"));
	}

	return database;
}

async function resolveDatabase(baseUrl) {
	try {
		const response = await fetch(`${baseUrl}/web/database/list`, {
			method: "POST",
			headers: { "content-type": "application/json" },
			body: JSON.stringify({ params: {} }),
		});
		if (!response.ok) {
			return null;
		}
		const body = await response.json();
		const list = body.result || [];
		if (list.length === 1) {
			return list[0];
		}
		return null;
	} catch {
		return null;
	}
}

/**
 * Ask for the password when there is no session.
 *
 * A window with a small form — Thunderbird gives a provider no dialog API.
 * The promise resolves with the password, or rejects when the user cancels.
 */
async function askPassword(login) {
	const url = browser.runtime.getURL("session/session.html");
	const window = await browser.windows.create({
		url: `${url}?login=${encodeURIComponent(login)}`,
		type: "popup",
		width: 460,
		height: 380,
	});

	return new Promise((resolve, reject) => {
		const onMessage = (message) => {
			if (message.type !== "odoo-filelink-session") {
				return;
			}
			browser.runtime.onMessage.removeListener(onMessage);
			browser.windows.remove(window.id).catch(() => {});
			if (message.password) {
				resolve(message.password);
			} else {
				reject(new Error("cancelled"));
			}
		};
		browser.runtime.onMessage.addListener(onMessage);
	});
}

async function ensureSession(settings) {
	if (authenticated) {
		return;
	}
	const password = await askPassword(settings.login);
	await login(settings.baseUrl, settings.login, password, settings.db);
	authenticated = true;
}

/**
 * Ask how long the link lives and how many downloads it allows.
 *
 * The defaults come from the server — they are policy, and a client that
 * guessed would drift the moment the policy changed.
 */
async function askLimits(policy) {
	const url = browser.runtime.getURL("session/limits.html");
	const window = await browser.windows.create({
		url: `${url}?days=${policy.default_days}` +
			`&maxDays=${policy.max_days}` +
			`&downloads=${policy.default_downloads}` +
			`&maxDownloads=${policy.max_downloads}`,
		type: "popup",
		width: 460,
		height: 400,
	});

	return new Promise((resolve, reject) => {
		const onMessage = (message) => {
			if (message.type !== "odoo-filelink-limits") {
				return;
			}
			browser.runtime.onMessage.removeListener(onMessage);
			browser.windows.remove(window.id).catch(() => {});
			if (message.cancelled) {
				reject(new Error("cancelled"));
			} else {
				resolve({
					days: message.days,
					maxDownloads: message.maxDownloads,
				});
			}
		};
		browser.runtime.onMessage.addListener(onMessage);
	});
}

/**
 * Upload one file. Returns what Thunderbird needs, or throws.
 *
 * The body is `multipart/form-data` with the file under `file` — the field
 * name the server reads. No transformation: the bytes go as they are, which
 * is what makes the server's scanning and extraction work.
 */
async function uploadFile(account, fileInfo) {
	const settings = await getSettings();
	if (!settings.baseUrl || !settings.login) {
		throw new Error(browser.i18n.getMessage("errorNotConfigured"));
	}

	await ensureSession(settings);

	const policyResponse = await fetch(`${settings.baseUrl}/dms/filelink/policy`, {
		credentials: "include",
	});
	if (!policyResponse.ok) {
		authenticated = false;
		throw new Error(browser.i18n.getMessage("errorSessionExpired"));
	}
	const policy = await policyResponse.json();

	const limits = await askLimits(policy);

	const { name, data } = fileInfo;
	notify(
		browser.i18n.getMessage("extensionName"),
		browser.i18n.getMessage("notifUploadStarted", name),
	);

	// What IS `data`? A File, per the API docs — but a File whose size is 0
	// here would explain "Empty file" on the server, and the size is the one
	// thing the log must state.
	console.info(
		"odoo-filelink: uploading",
		{ typeofData: typeof data, isFile: data instanceof File,
		  dataName: data.name, dataSize: data.size, dataType: data.type,
		  infoName: name },
	);

	// `data` is a File (the only supported format). Appending it WITHOUT a
	// third argument: passing a filename re-wraps it, and in Thunderbird
	// that produced an empty blob — the server answered "Empty file".
	const form = new FormData();
	form.append("file", data);
	form.append("days", String(limits.days));
	form.append("max_downloads", String(limits.maxDownloads));

	// A File with no name would arrive as "blob"; name it only then.
	if (!data.name && name) {
		form.set("file", data, name);
	}

	const response = await fetch(`${settings.baseUrl}/dms/filelink/upload`, {
		method: "POST",
		credentials: "include",
		body: form,
	});

	if (!response.ok) {
		let reason = `HTTP ${response.status}`;
		try {
			const body = await response.json();
			if (body && body.error) {
				reason = body.error;
			}
		} catch {
			// Not JSON. The status code is all we have.
		}
		console.error(
			"odoo-filelink: upload refused", response.status, reason,
			{ name, size: data.size, type: data.type, days: limits.days,
			  maxDownloads: limits.maxDownloads },
		);
		throw new Error(browser.i18n.getMessage("errorUploadFailed", reason));
	}

	const result = await response.json();
	if (!result.url) {
		throw new Error(browser.i18n.getMessage("errorNoUrl"));
	}

	const templateInfo = {
		service_url: settings.baseUrl,
		download_limit: result.max_downloads || 0,
	};
	if (result.expires_at) {
		templateInfo.download_expiry_date = {
			timestamp: new Date(result.expires_at).getTime(),
		};
	}

	notify(
		browser.i18n.getMessage("extensionName"),
		browser.i18n.getMessage(
			"notifUploadDone",
			[name, result.expires_at || "—"],
		),
	);

	return { url: result.url, templateInfo, linkId: result.link_id };
}

// ── The five listeners ─────────────────────────────────────────────────

/** uploadId -> { linkId } — so a deletion can find what to revoke. */
const uploads = new Map();

browser.cloudFile.onFileUpload.addListener(async (account, fileInfo) => {
	let uploaded;
	try {
		uploaded = await uploadFile(account, fileInfo);
	} catch (error) {
		console.error("odoo-filelink: upload failed:", error.message);
		throw error;
	}
	uploads.set(fileInfo.id, { linkId: uploaded.linkId });
	return { url: uploaded.url, templateInfo: uploaded.templateInfo };
});

browser.cloudFile.onFileUploadAbort.addListener(async (account, id) => {
	uploads.delete(id);
	notify(
		browser.i18n.getMessage("extensionName"),
		browser.i18n.getMessage("notifUploadAborted", String(id)),
	);
});

browser.cloudFile.onFileDeleted.addListener(async (account, id) => {
	const upload = uploads.get(id);
	if (upload && authenticated) {
		const settings = await getSettings();
		await fetch(
			`${settings.baseUrl}/dms/filelink/revoke`,
			{
				method: "POST",
				credentials: "include",
				headers: { "content-type": "application/json" },
				body: JSON.stringify({ link_id: upload.linkId }),
			},
		).catch(() => {});
	}
	uploads.delete(id);
});

/**
 * Tell Thunderbird whether the account is usable.
 *
 * `configured` is what decides whether an upload calls this provider or
 * opens the settings page. It must be re-evaluated whenever the settings
 * change — not only when the account is added, which happens before the
 * user has entered anything. Setting it once at onAccountAdded left it
 * false forever, and every upload went to the settings page.
 */
async function syncAccount() {
	const settings = await getSettings();
	const accounts = await browser.cloudFile.getAllAccounts();
	for (const account of accounts) {
		await browser.cloudFile.updateAccount(account.id, {
			configured: Boolean(settings.baseUrl && settings.login),
			uploadSizeLimit: settings.uploadSizeLimitMb * 1024 * 1024,
		});
	}
}

browser.cloudFile.onAccountAdded.addListener(async () => {
	await syncAccount();
});

// The options page writes to storage.local; re-read and tell Thunderbird.
browser.storage.onChanged.addListener(async (changes, area) => {
	if (area === "local" && (changes.baseUrl || changes.login)) {
		await syncAccount();
	}
});

browser.cloudFile.onAccountDeleted.addListener(async () => {
	// Nothing to clean up: the server owns the links.
	authenticated = false;
});

// At startup: the settings may already be saved from a previous session, and
// `configured` must reflect them before the first upload. Without this the
// account stays unconfigured until the options page is saved again.
syncAccount();
