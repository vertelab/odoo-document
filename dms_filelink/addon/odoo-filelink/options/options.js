/**
 * The options page.
 *
 * TWO SOURCES, ONE RULE
 * =====================
 * The base URL may come from an enterprise policy (`storage.managed`). The
 * username and password never do: a policy file is world-readable, and the
 * password is not stored at all.
 *
 * THE PASSWORD IS VERIFIED HERE AND DROPPED
 * =========================================
 * Saving tests the credentials against `/web/session/authenticate`. A wrong
 * password is reported on this page, not at the first upload. What is
 * written to storage is the domain and the username — never the password.
 */

async function load() {
	let managed = {};
	try {
		managed = await browser.storage.managed.get();
	} catch {
		// No policy. Normal case.
	}

	const local = await browser.storage.local.get({
		baseUrl: "",
		login: "",
		db: "",
	});

	const baseUrlInput = document.getElementById("baseUrl");
	baseUrlInput.value = managed.baseUrl || local.baseUrl || "";
	document.getElementById("login").value = local.login || "";
	document.getElementById("db").value = local.db || "";

	if (managed.baseUrl) {
		baseUrlInput.disabled = true;
		document.getElementById("policyNote").hidden = false;
	}
}

function setStatus(message, kind) {
	const status = document.getElementById("status");
	status.textContent = message;
	status.className = "status " + (kind || "");
}

function isValidUrl(value) {
	try {
		const url = new URL(value);
		return url.protocol === "https:" || url.protocol === "http:";
	} catch {
		return false;
	}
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
		return list.length === 1 ? list[0] : null;
	} catch {
		return null;
	}
}

/**
 * Verify the login. Returns the database name.
 *
 * `Set-Cookie` is a forbidden response header — the browser strips it before
 * JavaScript sees it, whatever the permission. So the session is not read
 * back here; it is set in the add-on's cookie jar, and a successful login is
 * proven by `session_info.uid` in the body: Odoo answers 200 with uid null
 * for a bad login.
 */
async function verify(baseUrl, login, password, db) {
	const database = db || (await resolveDatabase(baseUrl));
	if (!database) {
		throw new Error(browser.i18n.getMessage("optionsDatabaseRequired"));
	}
	const response = await fetch(`${baseUrl}/web/session/authenticate`, {
		method: "POST",
		credentials: "include",
		headers: { "content-type": "application/json" },
		body: JSON.stringify({ params: { db: database, login, password } }),
	});
	if (!response.ok) {
		throw new Error(`HTTP ${response.status}`);
	}
	const body = await response.json();
	if (body.error) {
		throw new Error(
			body.error.data?.message || body.error.message || "login failed",
		);
	}
	const info = body.result || {};
	if (!info.uid) {
		throw new Error(browser.i18n.getMessage("optionsBadLogin"));
	}
	return database;
}

document.getElementById("settings").addEventListener("submit", async (event) => {
	event.preventDefault();

	const baseUrl = document.getElementById("baseUrl").value.trim()
		.replace(/\/+$/, "");
	const login = document.getElementById("login").value.trim();
	const password = document.getElementById("password").value;
	const db = document.getElementById("db").value.trim();

	if (!isValidUrl(baseUrl)) {
		setStatus(browser.i18n.getMessage("optionsInvalidUrl"), "error");
		return;
	}
	if (!login || !password) {
		setStatus(browser.i18n.getMessage("optionsMissingCredentials"), "error");
		return;
	}

	setStatus(browser.i18n.getMessage("optionsVerifying"), "");

	let database;
	try {
		database = await verify(baseUrl, login, password, db);
	} catch (error) {
		setStatus(error.message, "error");
		return;
	}

	// The password is NOT written. The session it produced lives in the
	// background process; this page only confirms that the login works.
	await browser.storage.local.set({ baseUrl, login, db: database });
	setStatus(browser.i18n.getMessage("optionsSaved"), "ok");
	document.getElementById("password").value = "";
});

// Translate every element that carries data-i18n.
for (const element of document.querySelectorAll("[data-i18n]")) {
	const key = element.getAttribute("data-i18n");
	const message = browser.i18n.getMessage(key);
	if (message) {
		element.textContent = message;
	}
}

load();
