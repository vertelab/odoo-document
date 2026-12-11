/**
 * The limits window.
 *
 * The defaults come from the server (they are policy). The user may lower
 * them, never raise them — a link that outlives the policy is a link the
 * administrator cannot reason about. The inputs carry `max` so the browser
 * refuses a higher value before the request is made; the server refuses it
 * again, because a client-side check is not enforcement.
 */

const params = new URLSearchParams(window.location.search);

const maxDays = Number(params.get("maxDays")) || 30;
const maxDownloads = Number(params.get("maxDownloads")) || 100;

const days = document.getElementById("days");
const downloads = document.getElementById("downloads");

days.value = params.get("days") || 7;
days.max = maxDays;
downloads.value = params.get("downloads") || 10;
downloads.max = maxDownloads;

document.getElementById("daysHelp").textContent =
	browser.i18n.getMessage("limitsDaysHelp", String(maxDays));
document.getElementById("downloadsHelp").textContent =
	maxDownloads
		? browser.i18n.getMessage("limitsDownloadsHelp", String(maxDownloads))
		: browser.i18n.getMessage("limitsDownloadsUnlimited");

for (const element of document.querySelectorAll("[data-i18n]")) {
	const message = browser.i18n.getMessage(element.getAttribute("data-i18n"));
	if (message) {
		element.textContent = message;
	}
}

document.getElementById("cancel").addEventListener("click", () => {
	browser.runtime.sendMessage({
		type: "odoo-filelink-limits",
		cancelled: true,
	});
	window.close();
});

document.getElementById("limits").addEventListener("submit", (event) => {
	event.preventDefault();
	browser.runtime.sendMessage({
		type: "odoo-filelink-limits",
		days: Number(days.value),
		maxDownloads: Number(downloads.value),
	});
});
