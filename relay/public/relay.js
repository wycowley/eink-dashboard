export const CALLBACK_PATH = "/oauth/callback";

const FORWARDED_PARAMS = ["code", "state", "iss", "error", "error_description", "error_uri"];

function isPrivateIPv4(host) {
    const m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(host);
    if (!m) return false;
    const [a, b] = [Number(m[1]), Number(m[2])];
    return a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || a === 127;
}

export function isAllowedHost(hostname) {
    const host = hostname.toLowerCase();
    if (host === "localhost") return true;
    if (/^[a-z0-9-]+(\.[a-z0-9-]+)*\.local$/.test(host)) return true;
    return isPrivateIPv4(host);
}

// Returns a URL to forward to, or null if `raw` isn't a Pi callback on the local network.
export function parseReturnTo(raw) {
    if (typeof raw !== "string" || raw === "") return null;
    let url;
    try {
        url = new URL(raw);
    } catch {
        return null;
    }
    if (url.protocol !== "http:" && url.protocol !== "https:") return null;
    if (url.username || url.password || url.search || url.hash) return null;
    if (url.pathname !== CALLBACK_PATH) return null;
    if (!isAllowedHost(url.hostname)) return null;
    return url;
}

// Our own OAuth apps put the return address in `state` as base64url JSON: {"n": nonce, "r": return_to}.
export function returnToFromState(state) {
    if (typeof state !== "string" || state === "") return null;
    try {
        const b64 = state.replace(/-/g, "+").replace(/_/g, "/");
        const json = JSON.parse(atob(b64 + "=".repeat((4 - (b64.length % 4)) % 4)));
        return typeof json?.r === "string" ? json.r : null;
    } catch {
        return null;
    }
}

// `?return_to=` on the relay URL wins (per-Pi MCP registrations); otherwise it comes from `state`.
export function buildForwardUrl(relayHref) {
    const params = new URL(relayHref).searchParams;
    const raw = params.get("return_to") ?? returnToFromState(params.get("state"));
    const target = parseReturnTo(raw);
    if (!target) return null;
    for (const name of FORWARDED_PARAMS) {
        const value = params.get(name);
        if (value !== null) target.searchParams.set(name, value);
    }
    return target.toString();
}
