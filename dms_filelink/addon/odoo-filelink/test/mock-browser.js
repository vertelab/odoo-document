/**
 * A mock of the WebExtension APIs background.js touches.
 *
 * WHY THIS EXISTS
 * ===============
 * Every defect in this add-on so far was found by a person loading it in
 * Thunderbird: `configured` never set, `%S` instead of `$1`, an empty
 * FormData part, a clipped window. None of them needed a real client to
 * find — they needed the code to run and its calls to be inspected.
 *
 * This runs background.js in Node with the APIs it uses replaced by
 * recorders. It is not a substitute for a real client (a window's size, a
 * File's actual behaviour) but it catches everything that is a mistake in
 * our own code.
 */

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));

/** Everything the mock recorded, for the tests to assert on. */
export const calls = {
	fetch: [],
	notifications: [],
	windows: [],
	storageSet: [],
	accountUpdates: [],
	listeners: {},
	messages: [],
};

/** Responses the next fetch calls will return, in order. */
export const responses = [];

/** What `storage.local.get` returns. */
export let localState = {};

export function reset() {
	calls.fetch.length = 0;
	calls.notifications.length = 0;
	calls.windows.length = 0;
	calls.storageSet.length = 0;
	calls.accountUpdates.length = 0;
	calls.messages.length = 0;
	calls.listeners = {};
	responses.length = 0;
	localState = {};
}

export function setLocal(state) {
	localState = state;
}

export function pushResponse(response) {
	responses.push(response);
}

/**
 * A Response-like object. `set-cookie` is deliberately absent: it is a
 * forbidden header and the add-on must not depend on reading it.
 */
export function jsonResponse(body, { ok = true, status = 200 } = {}) {
	return {
		ok,
		status,
		json: async () => body,
		text: async () => JSON.stringify(body),
		headers: { get: () => null },
	};
}

function makeEvent(name) {
	return {
		addListener(fn) {
			calls.listeners[name] = fn;
		},
		removeListener() {},
	};
}

/**
 * Install the mock on globalThis and load background.js.
 *
 * The module is read and evaluated as a script because it is not a module
 * with exports — it registers listeners at load time, which is the thing
 * under test.
 */
export async function loadBackground() {
	const source = readFileSync(join(here, "..", "background.js"), "utf8");

	globalThis.browser = {
		i18n: {
			getMessage(key, substitutions) {
				calls.messages.push({ key, substitutions });
				// Emulate the WebExtension substitution: $1, $2 — NOT %S.
				const template = MESSAGES[key] || key;
				if (!substitutions) {
					return template;
				}
				const list = Array.isArray(substitutions)
					? substitutions
					: [substitutions];
				return template.replace(/\$(\d+)/g, (_, n) => {
					const value = list[Number(n) - 1];
					return value === undefined ? `$${n}` : String(value);
				});
			},
		},
		notifications: {
			create(options) {
				calls.notifications.push(options);
			},
		},
		windows: {
			create(options) {
				calls.windows.push(options);
				return Promise.resolve({ id: calls.windows.length });
			},
			remove() {
				return Promise.resolve();
			},
		},
		storage: {
			local: {
				async get(defaults) {
					return { ...defaults, ...localState };
				},
				async set(values) {
					calls.storageSet.push(values);
				},
			},
			managed: {
				async get() {
					throw new Error("no managed storage");
				},
			},
			onChanged: makeEvent("storage.onChanged"),
		},
		cloudFile: {
			onFileUpload: makeEvent("onFileUpload"),
			onFileUploadAbort: makeEvent("onFileUploadAbort"),
			onFileDeleted: makeEvent("onFileDeleted"),
			onAccountAdded: makeEvent("onAccountAdded"),
			onAccountDeleted: makeEvent("onAccountDeleted"),
			async getAllAccounts() {
				return [{ id: "account-1" }];
			},
			async updateAccount(id, properties) {
				calls.accountUpdates.push({ id, properties });
			},
		},
		runtime: {
			getURL: (path) => `moz-extension://test/${path}`,
			onMessage: makeEvent("runtime.onMessage"),
			sendMessage() {},
		},
	};

	globalThis.fetch = async (url, options = {}) => {
		calls.fetch.push({ url: String(url), options });
		const next = responses.shift();
		if (!next) {
			throw new Error(`no mock response for ${url}`);
		}
		return next;
	};

	// The script registers listeners at load; evaluating it is the test.
	// eslint-disable-next-line no-new-func
	new Function(source)();
}

/**
 * A real File, which is what `fileInfo.data` is — "the only supported data
 * format for the data argument in onFileUpload is File".
 *
 * A plain object with name/size looks like a File but is not one: FormData
 * appends it as a string, and the test would pass while the real add-on
 * failed. Node 22 has File.
 */
export function makeFile(name, bytes) {
	return new File([bytes], name, { type: "application/gzip" });
}

/** The messages the tests need. The real ones live in _locales. */
const MESSAGES = {
	extensionName: "Odoo Filelink",
	errorNotConfigured: "Odoo Filelink is not configured.",
	errorUploadFailed: "The upload failed: $1",
	errorSessionExpired: "The Odoo session has expired. Try again.",
	errorNoUrl: "The server accepted the upload but returned no link.",
	notifUploadStarted: "Uploading $1 to Odoo…",
	notifUploadDone: "$1 uploaded. The link expires $2.",
	notifUploadAborted: "Upload of $1 cancelled.",
	optionsDatabaseRequired: "Enter the database name.",
	optionsBadLogin: "Wrong username or password.",
};
