/// <reference path="../pb_data/types.d.ts" />
// =============================================================================
// gw-mailbox — per-mailbox Google OAuth
//
// Replaces domain-wide delegation as the way the server reaches Gmail and
// Calendar. Each mailbox is connected once by someone signing in AS that
// mailbox; the server keeps that mailbox's refresh token, which can only ever
// reach that one mailbox (DWD reaches every user in the domain).
//
//   oauth_refresh_token  text (HIDDEN) — encrypted with MAILBOX_TOKEN_KEY;
//                                        never returned by the records API
//   oauth_email          email — the Google account that granted access
//   oauth_connected_at   date
//   oauth_error          text  — e.g. "reconnect needed" after revocation
// =============================================================================
migrate((app) => {
  const coll = app.findCollectionByNameOrId("inboxes");
  const add = [];
  if (!coll.fields.getByName("oauth_refresh_token")) add.push({ name: "oauth_refresh_token", type: "text", max: 4000, hidden: true });
  if (!coll.fields.getByName("oauth_email")) add.push({ name: "oauth_email", type: "email" });
  if (!coll.fields.getByName("oauth_connected_at")) add.push({ name: "oauth_connected_at", type: "date" });
  if (!coll.fields.getByName("oauth_error")) add.push({ name: "oauth_error", type: "text", max: 500 });
  if (add.length) {
    coll.fields.addMarshaledJSON(JSON.stringify(add));
    app.save(coll);
    console.log("[gw-mailbox] inboxes oauth fields added");
  } else {
    console.log("[gw-mailbox] inboxes oauth fields already exist");
  }
}, (app) => {
  // Downgrade: leave fields (non-destructive).
});
