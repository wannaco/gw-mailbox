// Test-only routes for scripts/throttle_test (copied into a temp app; never deployed).
routerAdd("POST", "/api/test/step/{id}", (e) => {
  const gm = require(__hooks + "/lib/gmail_engine.js");
  const inbox = $app.findRecordById("inboxes", e.request.pathValue("id"));
  return e.json(200, gm.stepBackfill(inbox, 4, 3));
});
routerAdd("POST", "/api/test/queue/{id}", (e) => {
  const inbox = $app.findRecordById("inboxes", e.request.pathValue("id"));
  inbox.set("backfill_state", JSON.stringify({ status: "queued" }));
  $app.save(inbox);
  return e.json(200, { ok: true });
});
routerAdd("POST", "/api/test/unthrottle/{id}", (e) => {
  const inbox = $app.findRecordById("inboxes", e.request.pathValue("id"));
  const st = JSON.parse(inbox.getString("backfill_state") || "{}");
  st.throttled_until = new Date(Date.now() - 1000).toISOString();
  inbox.set("backfill_state", JSON.stringify(st));
  $app.save(inbox);
  return e.json(200, st);
});
routerAdd("POST", "/api/test/sync/{id}", (e) => {
  const gm = require(__hooks + "/lib/gmail_engine.js");
  const inbox = $app.findRecordById("inboxes", e.request.pathValue("id"));
  try { return e.json(200, { ok: true, r: gm.syncInbox(inbox, {}) }); }
  catch (err) { return e.json(200, { ok: false, error: String(err.message || err) }); }
});
routerAdd("GET", "/api/test/inbox/{id}", (e) => {
  const inbox = $app.findRecordById("inboxes", e.request.pathValue("id"));
  const threads = $app.findRecordsByFilter("threads", "inbox = {:i}", "", 0, 0, { i: inbox.id });
  const msgs = $app.findRecordsByFilter("messages", "thread.inbox = {:i}", "", 0, 0, { i: inbox.id });
  return e.json(200, { history_id: inbox.getString("history_id"), backfill_state: inbox.getString("backfill_state"),
    threads: threads.length, messages: msgs.map((m) => m.getString("gmail_message_id")).sort() });
});
