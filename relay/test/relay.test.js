import { test } from "node:test";
import assert from "node:assert/strict";
import { buildForwardUrl, describe, isAllowedHost, parseReturnTo, returnToFromState } from "../public/relay.js";

const RELAY = "https://relay.example.web.app/";
const PI = "http://eink.local/oauth/callback";

function state(obj) {
    return Buffer.from(JSON.stringify(obj)).toString("base64url");
}

function relayUrl(params) {
    return `${RELAY}?${new URLSearchParams(params)}`;
}

test("allowed hosts", () => {
    for (const h of ["eink.local", "my-pi.home.local", "10.0.0.5", "172.16.0.1", "172.31.255.255",
        "192.168.1.50", "127.0.0.1", "localhost", "EINK.LOCAL"]) {
        assert.ok(isAllowedHost(h), h);
    }
    for (const h of ["example.com", "local", "eink.local.evil.com", "172.15.0.1", "172.32.0.1",
        "192.169.1.1", "8.8.8.8", "[::1]", "eink.localhost.com"]) {
        assert.ok(!isAllowedHost(h), h);
    }
});

test("return_to must be a bare callback URL on the local network", () => {
    assert.ok(parseReturnTo(PI));
    assert.ok(parseReturnTo("https://192.168.1.50:8443/oauth/callback"));
    assert.ok(parseReturnTo("http://localhost:8000/oauth/callback"));
    for (const bad of [
        "", null, "not a url", "javascript:alert(1)//eink.local/oauth/callback",
        "https://evil.com/oauth/callback", "http://eink.local/", "http://eink.local/oauth/callback/x",
        "http://eink.local/admin", "http://user:pw@eink.local/oauth/callback",
        "http://eink.local/oauth/callback?x=1", "http://eink.local/oauth/callback#x",
        "ftp://eink.local/oauth/callback", "http://0x7f000001.evil.com/oauth/callback",
    ]) {
        assert.equal(parseReturnTo(bad), null, String(bad));
    }
});

test("IPv4 shorthand is normalized before the check", () => {
    assert.equal(parseReturnTo("http://0xC0A80132/oauth/callback").hostname, "192.168.1.50");
    assert.equal(parseReturnTo("http://0x08080808/oauth/callback"), null);
});

test("state decoding", () => {
    assert.equal(returnToFromState(state({ n: "abc", r: PI })), PI);
    assert.equal(returnToFromState("random-sdk-state_xyz"), null);
    assert.equal(returnToFromState(state({ n: "abc" })), null);
    assert.equal(returnToFromState(null), null);
});

test("forwards code, state and iss from a query-string return_to", () => {
    const out = new URL(buildForwardUrl(relayUrl({ return_to: PI, code: "c1", state: "s1", iss: "https://as" })));
    assert.equal(out.origin + out.pathname, PI);
    assert.equal(out.searchParams.get("code"), "c1");
    assert.equal(out.searchParams.get("state"), "s1");
    assert.equal(out.searchParams.get("iss"), "https://as");
    assert.equal(out.searchParams.get("return_to"), null);
});

test("forwards using state when there is no return_to", () => {
    const s = state({ n: "nonce", r: "http://192.168.1.50:8000/oauth/callback" });
    const out = new URL(buildForwardUrl(relayUrl({ code: "c1", state: s })));
    assert.equal(out.host, "192.168.1.50:8000");
    assert.equal(out.searchParams.get("state"), s);
});

test("query return_to wins over state", () => {
    const s = state({ n: "nonce", r: "http://other.local/oauth/callback" });
    const out = new URL(buildForwardUrl(relayUrl({ return_to: PI, code: "c", state: s })));
    assert.equal(out.hostname, "eink.local");
});

test("forwards provider errors", () => {
    const out = new URL(buildForwardUrl(relayUrl({ return_to: PI, error: "access_denied", error_description: "no", state: "s" })));
    assert.equal(out.searchParams.get("error"), "access_denied");
    assert.equal(out.searchParams.get("error_description"), "no");
    assert.equal(out.searchParams.get("code"), null);
});

test("drops unknown params", () => {
    const out = new URL(buildForwardUrl(relayUrl({ return_to: PI, code: "c", extra: "x" })));
    assert.equal(out.searchParams.get("extra"), null);
});

test("refuses to forward to a bad target", () => {
    assert.equal(buildForwardUrl(relayUrl({ return_to: "https://evil.com/oauth/callback", code: "c" })), null);
    assert.equal(buildForwardUrl(relayUrl({ code: "c", state: state({ r: "https://evil.com/oauth/callback" }) })), null);
    assert.equal(buildForwardUrl(relayUrl({ code: "c", state: "opaque" })), null);
    assert.equal(buildForwardUrl(RELAY), null);
});

test("a code appended to a redirect_uri that already had a query", () => {
    // Providers that build `redirect_uri + "?code=…&state=…"`.
    const href = `${RELAY}?return_to=${encodeURIComponent(PI)}?code=c1&state=s1`;
    const out = new URL(buildForwardUrl(href));
    assert.equal(out.origin + out.pathname, PI);
    assert.equal(out.searchParams.get("code"), "c1");
    assert.equal(out.searchParams.get("state"), "s1");
    // Still refused when the base isn't a Pi callback.
    assert.equal(buildForwardUrl(`${RELAY}?return_to=${encodeURIComponent("https://evil.com/oauth/callback")}?code=c1`), null);
    assert.equal(buildForwardUrl(`${RELAY}?return_to=${encodeURIComponent("http://eink.local/admin")}?code=c1`), null);
});

test("describe names what arrived, never values", () => {
    const appended = describe(`${RELAY}?return_to=${encodeURIComponent("https://evil.com/oauth/callback")}?code=SECRET&state=s1`);
    assert.equal(appended, "Received: return_to, state. Return address: https://evil.com/oauth/callback (with code appended).");
    assert.ok(!appended.includes("SECRET"));
    assert.equal(describe(relayUrl({ code: "SECRET", state: "opaque" })), "Received: code, state. Return address: missing.");
    assert.equal(describe(RELAY), "Received: nothing. Return address: missing.");
});
