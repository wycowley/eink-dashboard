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

// Some providers append "?code=…&state=…" to a redirect_uri that already has a query, which
// puts the first parameter inside return_to. Split it back out.
function splitAppended(raw) {
    if (typeof raw !== "string") return [raw, new URLSearchParams()];
    const i = raw.indexOf("?");
    return i === -1 ? [raw, new URLSearchParams()] : [raw.slice(0, i), new URLSearchParams(raw.slice(i + 1))];
}

// `?return_to=` on the relay URL wins (per-Pi MCP registrations); otherwise it comes from `state`.
export function buildForwardUrl(relayHref) {
    const params = new URL(relayHref).searchParams;
    const fromQuery = params.get("return_to");
    const [raw, appended] = fromQuery !== null ? splitAppended(fromQuery) : [returnToFromState(params.get("state")), new URLSearchParams()];
    const target = parseReturnTo(raw);
    if (!target) return null;
    for (const name of FORWARDED_PARAMS) {
        const value = params.get(name) ?? appended.get(name);
        if (value !== null) target.searchParams.set(name, value);
    }
    return target.toString();
}

// For the error page: which parameters arrived and where return_to points. Never their values.
export function describe(relayHref) {
    const params = new URL(relayHref).searchParams;
    const names = [...new Set(params.keys())];
    const raw = params.get("return_to");
    let where = "missing";
    if (raw !== null) {
        const [base, appended] = splitAppended(raw);
        try {
            const url = new URL(base);
            where = url.origin + url.pathname;
        } catch {
            where = "not a URL";
        }
        const extra = [...appended.keys()];
        if (extra.length) where += ` (with ${extra.join(", ")} appended)`;
    } else if (returnToFromState(params.get("state")) !== null) {
        where = "in state";
    }
    return `Received: ${names.join(", ") || "nothing"}. Return address: ${where}.`;
}
