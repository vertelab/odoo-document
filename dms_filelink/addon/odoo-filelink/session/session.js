/**
 * The session window.
 *
 * Asks for the password, sends it back to background.js, and closes. The
 * password is NOT verified here — background.js does that, because the
 * session id has to live in the background process. A wrong password comes
 * back as an error and the window stays open.
 */

const params = new URLSearchParams(window.location.search);
const login = params.get("login") || "";

document.getElementById("sub").textContent = login
	? browser.i18n.getMessage("sessionIntro", login)
	: browser.i18n.getMessage("sessionIntroNoLogin");

for (const element of document.querySelectorAll("[data-i18n]")) {
	const message = browser.i18n.getMessage(element.getAttribute("data-i18n"));
	if (message) {
		element.textContent = message;
	}
}

document.getElementById("cancel").addEventListener("click", () => {
	browser.runtime.sendMessage({ type: "odoo-filelink-session", password: null });
	window.close();
});

document.getElementById("session").addEventListener("submit", (event) => {
	event.preventDefault();
	const password = document.getElementById("password").value;
	if (!password) {
		return;
	}
	browser.runtime.sendMessage({ type: "odoo-filelink-session", password });
});
