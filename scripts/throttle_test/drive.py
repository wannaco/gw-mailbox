# Scenarios for scripts/throttle_test/run.sh (expects the app on :18090, fake Gmail on :18999).
import json, urllib.request, sys
PB = "http://127.0.0.1:18090"; FK = "http://127.0.0.1:18999"
def call(base, method, path, body=None, tok=None):
    h = {"Content-Type": "application/json"}
    if tok: h["Authorization"] = tok
    r = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
    with urllib.request.urlopen(r, timeout=120) as resp: return json.loads(resp.read() or b"{}")
ok_all = True
def check(name, cond, detail=""):
    global ok_all; ok_all &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> " + str(detail)))
tok = call(PB, "POST", "/api/collections/_superusers/auth-with-password", {"identity": "admin@test.local", "password": "Testpass12345"})["token"]
def mk_inbox(addr, hist=""):
    return call(PB, "POST", "/api/collections/inboxes/records", {"name": addr, "email_address": addr, "is_active": True, "import_history": True, "history_id": hist}, tok)["id"]
ctl = lambda **kw: call(FK, "POST", "/ctl", kw)
state = lambda i: call(PB, "GET", "/api/test/inbox/" + i)

# ---------- 1. import: thread fetch throttled beyond in-place retries ----------
ib = mk_inbox("a@test.local")
call(PB, "POST", "/api/test/queue/" + ib)
ctl(plan={"thread:t5": 5}, reset_hits=True)        # 5 x 429 > 1 try + 2 retries
r = call(PB, "POST", "/api/test/step/" + ib)
st = json.loads(state(ib)["backfill_state"])
check("1a throttled step reports throttled", r.get("throttled"), r)
check("1b status stays running, not error", st["status"] == "running", st)
check("1c cursor NOT advanced past page with t5", st.get("next_page") == "1", st)
check("1d throttled_until set", bool(st.get("throttled_until")), st)
check("1e in-place retries happened (3 calls to t5)", call(FK, "GET", "/hits").get("thread:t5") == 3, call(FK, "GET", "/hits"))
r = call(PB, "POST", "/api/test/step/" + ib)
check("1f next tick while paused is skipped", r.get("throttled") and call(FK, "GET", "/hits").get("thread:t5") == 3, r)
call(PB, "POST", "/api/test/unthrottle/" + ib)
r = call(PB, "POST", "/api/test/step/" + ib)       # t5 has 2 failures left -> retried in place, succeeds
s = state(ib); st = json.loads(s["backfill_state"])
check("1g import resumes and finishes", st["status"] == "done", st)
exp = sorted("m-t%d" % i for i in range(1, 10) if i != 7)
check("1h every thread imported, none lost (t7=404 skipped)", s["messages"] == exp, s["messages"])
check("1i permanent 404 counted as failed=1", st.get("failed") == 1, st)
check("1j no duplicates after re-reading page", len(s["messages"]) == len(set(s["messages"])), s["messages"])

# ---------- 2. import: list call 503 is transient, not fatal ----------
ib2 = mk_inbox("b@test.local")
call(PB, "POST", "/api/test/queue/" + ib2)
ctl(plan={"list:0": 5}, status=503, body={"error": {"code": 503, "message": "backend error"}})
r = call(PB, "POST", "/api/test/step/" + ib2)
st = json.loads(state(ib2)["backfill_state"])
check("2a 503 on list -> paused, not error", st["status"] == "running" and st.get("throttled_until"), st)
ctl(plan={}, status=429, body=None)

# ---------- 3. import: long Retry-After is honoured, not slept on ----------
ib3 = mk_inbox("c@test.local")
call(PB, "POST", "/api/test/queue/" + ib3)
ctl(plan={"list:0": 1}, retry_after=600, reset_hits=True)
import time; t0 = time.time()
call(PB, "POST", "/api/test/step/" + ib3)
st = json.loads(state(ib3)["backfill_state"])
from datetime import datetime, timezone
wait = (datetime.fromisoformat(st["throttled_until"].replace("Z", "+00:00")) - datetime.now(timezone.utc)).total_seconds()
check("3a Retry-After 600 -> no in-place sleep", time.time() - t0 < 5, time.time() - t0)
check("3b pause honours Retry-After (~600s)", 550 < wait <= 600, wait)
ctl(plan={}, retry_after=None)

# ---------- 4. live sync: throttled message is not lost ----------
ib4 = mk_inbox("d@test.local", hist="100")
ctl(plan={"msg:m103": 5}, reset_hits=True)
r = call(PB, "POST", "/api/test/sync/" + ib4)
s = state(ib4)
check("4a sync reports failure", not r["ok"] and "rate limited" in r["error"], r)
check("4b cursor saved up to last fully processed entry (102)", s["history_id"] == "102", s)
check("4c m101, m102 stored", s["messages"] == ["m101", "m102"], s["messages"])
r = call(PB, "POST", "/api/test/sync/" + ib4)       # 2 failures left -> retried in place
s = state(ib4)
check("4d next sync recovers m103..m105", r["ok"] and s["messages"] == ["m101", "m102", "m103", "m104", "m105"], (r, s))
check("4e cursor at 105", s["history_id"] == "105", s)

# ---------- 5. live sync: permanent 404 still skipped (unchanged behaviour) ----------
ib5 = mk_inbox("e@test.local", hist="100")
ctl(plan={"msg:m102": 1}, status=404, body={"error": {"code": 404, "message": "Not Found"}})
r = call(PB, "POST", "/api/test/sync/" + ib5)
s = state(ib5)
check("5a 404 message skipped, sync ok, cursor advances", r["ok"] and s["history_id"] == "105" and "m102" not in s["messages"], (r, s))
ctl(plan={}, status=429, body=None)
print("ALL PASS" if ok_all else "SOME FAILED")
