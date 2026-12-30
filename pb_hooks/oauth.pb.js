/// <reference path="../pb_data/types.d.ts" />
// =============================================================================
// gw-mailbox — oauth.pb.js (registrar)
// Per-mailbox Google OAuth. Logic lives in lib/oauth_engine.js; handlers inline
// a literal require() (PB 0.39: callbacks only see globals + args).
// =============================================================================

routerAdd("POST", "/api/mailbox/settings/inboxes/{id}/oauth/start", (e) => {
  require(__hooks + "/lib/oauth_engine.js").handleStart(e);
}, $apis.requireAuth());

routerAdd("POST", "/api/mailbox/settings/inboxes/{id}/oauth/disconnect", (e) => {
  require(__hooks + "/lib/oauth_engine.js").handleDisconnect(e);
}, $apis.requireAuth());

// Public: authorised only by the one-time, 10-minute state it carries.
routerAdd("GET", "/api/mailbox/oauth/google/callback", (e) => {
  require(__hooks + "/lib/oauth_engine.js").handleCallback(e);
});

console.log("[gw-mailbox] oauth.pb.js loaded — per-mailbox Google OAuth routes registered");
