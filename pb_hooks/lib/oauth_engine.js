// =============================================================================
// gw-mailbox — per-mailbox Google OAuth connect / callback / disconnect
//
// Flow (admin in Settings -> Mailboxes -> "Connect with Google"):
//   1. POST /api/mailbox/settings/inboxes/{id}/oauth/start   (admin)
//        -> { url } Google consent URL (state + PKCE, login_hint = mailbox)
//   2. Whoever holds the mailbox's Google login signs in and consents.
//   3. GET  /api/mailbox/oauth/google/callback?code&state    (public, state-bound)
//        -> exchanges the code, checks the consenting account IS the mailbox
//           and that every scope was granted, stores the encrypted refresh
//           token, redirects back to /settings.
//   4. POST /api/mailbox/settings/inboxes/{id}/oauth/disconnect (admin)
//        -> revokes the grant at Google and clears it.
//
// The refresh token reaches only that mailbox. Nothing here touches DWD.
// =============================================================================

var h = require(__hooks + "/lib/helpers.js");

const STATE_TTL_SEC = 600;
const REQUIRED_SCOPES = [h.GMAIL_SCOPE, h.GMAIL_SEND_SCOPE, h.CAL_SCOPE, h.CAL_READ_SCOPE];

function requireAdmin(e) {
  const actor = h.actorFromEvent(e);
  if (!actor || !actor.isAdmin) {
    h.fail(e, 403, "admin_required", "Admin access required");
    return null;
  }
  return actor;
}

// Absolute base for the redirect URI. Must match what Google has registered.
function baseUrl(e) {
  const env = ($os.getenv("MAILBOX_PUBLIC_URL") || "").trim().replace(/\/+$/, "");
  if (env) return env;
  let proto = "";
  try { proto = e.request.header.get("X-Forwarded-Proto") || ""; } catch (_) {}
  if (!proto) proto = /^(127\.0\.0\.1|localhost)(:\d+)?$/.test(String(e.request.host || "")) ? "http" : "https";
  return proto.split(",")[0].trim() + "://" + e.request.host;
}

function redirectUri(e) {
  return baseUrl(e) + "/api/mailbox/oauth/google/callback";
}

function hexToBytes(hex) {
  const out = [];
  for (let i = 0; i < hex.length; i += 2) out.push(parseInt(hex.substr(i, 2), 16));
  return out;
}

function pkceChallenge(verifier) {
  return h.b64urlEncodeBinary(hexToBytes($security.sha256(verifier)));
}

function decodeJwtPayload(jwt) {
  const parts = String(jwt || "").split(".");
  if (parts.length < 2) return {};
  let b64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
  while (b64.length % 4) b64 += "=";
  try { return JSON.parse(h.b64DecodeUtf8(b64)); } catch (_) { return {}; }
}

function backToSettings(e, params) {
  const q = Object.keys(params).map((k) => k + "=" + encodeURIComponent(params[k])).join("&");
  e.redirect(302, "/settings?" + q);
}

// ---------------------------------------------------------------------------
// 1. start
// ---------------------------------------------------------------------------
function handleStart(e) {
  if (h.addCorsHeaders(e, "POST, OPTIONS")) return;
  const admin = requireAdmin(e);
  if (!admin) return;
  const inbox = h.safeFindById("inboxes", e.request.pathValue("id"));
  if (!inbox) return h.fail(e, 404, "not_found", "Mailbox not found");
  const client = h.oauthClient();
  if (!client) return h.fail(e, 400, "oauth_client_missing", "Google sign-in is not configured, so there is no OAuth client to connect with.");
  try { h.tokenKey(); } catch (err) { return h.fail(e, 400, "token_key_missing", "MAILBOX_TOKEN_KEY (32 characters) must be set on the server before connecting mailboxes."); }

  const state = $security.randomString(40);
  const verifier = $security.randomString(64);
  const ru = redirectUri(e);
  $app.store().set("gwmb_oauth_state:" + state, {
    inboxId: inbox.id,
    verifier: verifier,
    redirectUri: ru,
    adminId: admin.id,
    exp: Math.floor(Date.now() / 1000) + STATE_TTL_SEC
  });
  const params = {
    client_id: client.clientId,
    redirect_uri: ru,
    response_type: "code",
    scope: h.OAUTH_SCOPES.join(" "),
    access_type: "offline",
    prompt: "consent select_account", // always return a refresh token; let them pick the mailbox account
    include_granted_scopes: "false",
    login_hint: inbox.getString("email_address"),
    state: state,
    code_challenge: pkceChallenge(verifier),
    code_challenge_method: "S256"
  };
  e.json(200, { ok: true, url: h.OAUTH_AUTH_URL + "?" + h.formEncode(params), redirectUri: ru });
}

// ---------------------------------------------------------------------------
// 3. callback (public: authorised only by the one-time state)
// ---------------------------------------------------------------------------
function handleCallback(e) {
  const q = e.request.url.query();
  const state = q.get("state") || "";
  const store = $app.store();
  const key = "gwmb_oauth_state:" + state;
  const st = state ? store.get(key) : null;
  if (st) store.remove(key); // one-time use
  if (!st || st.exp < Math.floor(Date.now() / 1000)) {
    return backToSettings(e, { mb_oauth: "error", reason: "This connect link expired or was already used. Start again from Settings." });
  }
  const inbox = h.safeFindById("inboxes", st.inboxId);
  if (!inbox) return backToSettings(e, { mb_oauth: "error", reason: "Mailbox no longer exists." });
  const mbEmail = inbox.getString("email_address").toLowerCase();

  const gErr = q.get("error") || "";
  if (gErr) {
    return backToSettings(e, { mb_oauth: "error", mb: inbox.id, reason: gErr === "access_denied" ? "Access was not granted." : "Google returned: " + gErr });
  }
  const code = q.get("code") || "";
  if (!code) return backToSettings(e, { mb_oauth: "error", mb: inbox.id, reason: "No authorization code returned." });

  const client = h.oauthClient();
  if (!client) return backToSettings(e, { mb_oauth: "error", mb: inbox.id, reason: "OAuth client not configured." });

  let tok;
  try {
    const resp = $http.send({
      url: h.OAUTH_TOKEN_URL,
      method: "POST",
      body: h.formEncode({
        grant_type: "authorization_code",
        code: code,
        redirect_uri: st.redirectUri,
        client_id: client.clientId,
        client_secret: client.clientSecret,
        code_verifier: st.verifier
      }),
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      timeout: 15
    });
    tok = resp.json || {};
    if (!tok.access_token) {
      h.warn("oauth code exchange failed for", mbEmail, JSON.stringify(tok).slice(0, 300));
      return backToSettings(e, { mb_oauth: "error", mb: inbox.id, reason: "Google rejected the sign-in (" + (tok.error || resp.statusCode) + ")." });
    }
  } catch (err) {
    return backToSettings(e, { mb_oauth: "error", mb: inbox.id, reason: "Could not reach Google." });
  }

  // The id_token comes straight from Google's token endpoint over TLS in
  // exchange for our client secret, so its claims can be trusted without a
  // separate signature check (OIDC Core 3.1.3.7).
  const claims = decodeJwtPayload(tok.id_token);
  const who = String(claims.email || "").toLowerCase();
  const revokeQuietly = () => {
    try { $http.send({ url: h.OAUTH_REVOKE_URL, method: "POST", body: h.formEncode({ token: tok.refresh_token || tok.access_token }), headers: { "Content-Type": "application/x-www-form-urlencoded" }, timeout: 10 }); } catch (_) {}
  };
  if (!who || claims.email_verified === false || who !== mbEmail) {
    revokeQuietly();
    return backToSettings(e, { mb_oauth: "error", mb: inbox.id,
      reason: "You signed in as " + (who || "an unknown account") + ", but this mailbox is " + mbEmail + ". Sign in as the mailbox itself." });
  }
  const granted = String(tok.scope || "").split(/\s+/);
  const missing = REQUIRED_SCOPES.filter((s) => granted.indexOf(s) === -1);
  if (missing.length) {
    revokeQuietly();
    return backToSettings(e, { mb_oauth: "error", mb: inbox.id,
      reason: "Some permissions were unticked on Google's screen (" + missing.map((s) => s.split("/").pop()).join(", ") + "). Connect again and allow all of them." });
  }
  if (!tok.refresh_token) {
    revokeQuietly();
    return backToSettings(e, { mb_oauth: "error", mb: inbox.id, reason: "Google did not return a long-lived grant. Connect again." });
  }

  const fresh = $app.findRecordById("inboxes", inbox.id);
  fresh.set("oauth_refresh_token", h.encryptToken(tok.refresh_token));
  fresh.set("oauth_email", who);
  fresh.set("oauth_connected_at", new DateTime().string());
  fresh.set("oauth_error", "");
  fresh.set("sync_error", "");
  $app.save(fresh);
  h.clearOAuthTokenCache(inbox.id);
  $app.store().set("gwmb_oauth_at:" + inbox.id, { token: tok.access_token, exp: Math.floor(Date.now() / 1000) + (tok.expires_in || 3600) });
  h.log("mailbox connected via Google OAuth:", who);
  backToSettings(e, { mb_oauth: "ok", mb: inbox.id });
}

// ---------------------------------------------------------------------------
// 4. disconnect
// ---------------------------------------------------------------------------
function revokeAndClear(inboxRec) {
  const enc = inboxRec.getString("oauth_refresh_token");
  if (enc) {
    try {
      const refresh = h.decryptToken(enc);
      $http.send({ url: h.OAUTH_REVOKE_URL, method: "POST", body: h.formEncode({ token: refresh }), headers: { "Content-Type": "application/x-www-form-urlencoded" }, timeout: 10 });
    } catch (err) {
      h.warn("oauth revoke failed for", inboxRec.getString("email_address"), (err && err.message) || err);
    }
  }
  h.clearOAuthTokenCache(inboxRec.id);
}

function handleDisconnect(e) {
  if (h.addCorsHeaders(e, "POST, OPTIONS")) return;
  if (!requireAdmin(e)) return;
  const inbox = h.safeFindById("inboxes", e.request.pathValue("id"));
  if (!inbox) return h.fail(e, 404, "not_found", "Mailbox not found");
  revokeAndClear(inbox);
  inbox.set("oauth_refresh_token", "");
  inbox.set("oauth_email", "");
  inbox.set("oauth_connected_at", "");
  inbox.set("oauth_error", "");
  $app.save(inbox);
  e.json(200, { ok: true });
}

module.exports = { handleStart, handleCallback, handleDisconnect, revokeAndClear, redirectUri };
