import { buildForwardUrl } from "./relay.js";

const target = buildForwardUrl(location.href);
if (target) {
    location.replace(target);
} else {
    // Drop the code from the address bar and history.
    history.replaceState(null, "", location.pathname);
    document.getElementById("title").textContent = "This sign-in link can't be used";
    document.getElementById("message").textContent =
        "Go back to your dashboard and start the sign-in again.";
}
