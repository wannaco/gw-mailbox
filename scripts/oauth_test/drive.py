#!/usr/bin/env python3
"""Per-mailbox OAuth end-to-end checks (driven by run.sh)."""
import json, sys, urllib.parse, urllib.request, urllib.error
PB, FK = "http://127.0.0.1:18091", "http://127.0.0.1:18998"
P = F = 0
def check(name, ok, detail=""):
    global P, F
    P, F = P + bool(ok), F + (not ok)
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  " + str(detail)[:300]))
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
opener = urllib.request.build_opener(NoRedirect)
def call(base, method, path, body=None, tok=None, raw=False):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, method=method)
    req.add_header("Content-Type", "application/json")
    if tok: req.add_header("Authorization", tok)
    try:
        with opener.open(req, timeout=20) as r: s, h, b = r.status, r.headers, r.read()
    except urllib.error.HTTPError as e: s, h, b = e.code, e.headers, e.read()
    if raw: return s, h
    try: return s, json.loads(b or b"{}")
    except Exception: return s, {"_raw": b[:200].decode("utf-8", "replace")}

s, r = call(PB, "POST", "/api/collections/_superusers/auth-with-password", {"identity": "admin@test.local", "password": "Testpass12345"})
SU = r["token"]
# Reuse path: the OAuth client comes from the users collection's Google sign-in config.
s, r = call(PB, "PATCH", "/api/collections/users", {"oauth2": {"enabled": True, "providers": [
    {"name": "google", "clientId": "cid.apps.googleusercontent.com", "clientSecret": "test-secret"}]}}, SU)
check("enable google sign-in on users", s == 200, r)
call(PB, "POST", "/api/collections/users/records", {"email": "boss@test.local", "password": "Testpass12345", "passwordConfirm": "Testpass12345", "name": "Boss", "verified": True, "role": "admin"}, SU)
s, r = call(PB, "POST", "/api/collections/users/auth-with-password", {"identity": "boss@test.local", "password": "Testpass12345"})
TA = r["token"]

s, r = call(PB, "GET", "/api/mailbox/settings", tok=TA)
o = r.get("oauth") or {}
check("settings: oauth client found + token key set", o.get("clientConfigured") and o.get("tokenKeySet"), r)
check("settings: redirect URI", o.get("redirectUri", "").endswith("/api/mailbox/oauth/google/callback"), o)

s, r = call(PB, "POST", "/api/mailbox/settings/inboxes", {"name": "Team", "email_address": "team@test.local"}, TA)
check("create mailbox without DWD allowlist", s == 200, r)
IB = r["inbox"]["id"]
s, r = call(PB, "POST", "/api/mailbox/settings/inboxes", {"name": "Other", "email_address": "other@test.local"}, TA)
IB2 = r["inbox"]["id"]

def start(ib):
    s, r = call(PB, "POST", "/api/mailbox/settings/inboxes/%s/oauth/start" % ib, {}, TA)
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(r.get("url", "")).query).items()}
    return s, r, q
def finish(q, state=None):
    code = call(FK, "GET", "/mint-code?" + urllib.parse.urlencode({"challenge": q["code_challenge"], "redirect_uri": q["redirect_uri"]}))[1]["code"]
    s, h = call(PB, "GET", "/api/mailbox/oauth/google/callback?" + urllib.parse.urlencode({"code": code, "state": state or q["state"]}), raw=True)
    return s, urllib.parse.unquote(h.get("Location", ""))

s, r, q = start(IB)
check("start: consent URL", s == 200 and q.get("client_id") == "cid.apps.googleusercontent.com" and q.get("access_type") == "offline"
      and q.get("login_hint") == "team@test.local" and q.get("code_challenge_method") == "S256" and "gmail.modify" in q.get("scope", ""), r)
s, r = call(PB, "POST", "/api/mailbox/settings/inboxes/%s/oauth/start" % IB, {}, None)
check("start: requires auth", s in (401, 403), r)

call(FK, "POST", "/ctl", {"email": "team@test.local"})
s, loc = finish(q)
check("callback: success redirect", s == 302 and "mb_oauth=ok" in loc, (s, loc))
s, loc2 = finish(q)
check("callback: state is one-time", s == 302 and "mb_oauth=error" in loc2, loc2)

s, r = call(PB, "GET", "/api/mailbox/settings/inboxes", tok=TA)
mb = [m for m in r["inboxes"] if m["id"] == IB][0]
check("mailbox shows connected", mb["oauth_connected"] and mb["oauth_email"] == "team@test.local" and not mb["oauth_error"], mb)

s, r = call(PB, "GET", "/api/collections/inboxes/records/" + IB, tok=SU)
enc = r.get("oauth_refresh_token", "")
check("refresh token stored encrypted", enc and "rt-team" not in enc, enc[:40])
s, r = call(PB, "GET", "/api/collections/inboxes/records/" + IB, tok=TA)
check("refresh token hidden from app users", "oauth_refresh_token" not in r, list(r)[:20])

s, r = call(PB, "POST", "/api/mailbox/settings/test-connection", {"subject": "team@test.local"}, TA)
check("Gmail call works via OAuth (no DWD, not allowlisted)", r.get("ok") and r.get("emailAddress") == "team@test.local", r)
call(PB, "POST", "/api/test/oauth-cache-clear/" + IB)
s, r = call(PB, "POST", "/api/mailbox/settings/test-connection", {"subject": "team@test.local"}, TA)
check("refresh-token flow mints a new access token", r.get("ok"), r)

s, r = call(PB, "POST", "/api/mailbox/settings/test-connection", {"subject": "other@test.local"}, TA)
check("unconnected, non-allowlisted mailbox still blocked", r.get("ok") is False and "mailbox_not_allowed" in r.get("message", ""), r)

# wrong account consents
before = len(call(FK, "GET", "/state")[1]["revocations"])
s, r, q = start(IB2)
call(FK, "POST", "/ctl", {"email": "intruder@test.local"})
s, loc = finish(q)
st = call(FK, "GET", "/state")[1]
mb2 = [m for m in call(PB, "GET", "/api/mailbox/settings/inboxes", tok=TA)[1]["inboxes"] if m["id"] == IB2][0]
check("wrong account rejected", "mb_oauth=error" in loc and "intruder@test.local" in loc and not mb2["oauth_connected"], loc)
check("wrong account's grant revoked", len(st["revocations"]) == before + 1, st)

# unticked scope
s, r, q = start(IB2)
call(FK, "POST", "/ctl", {"email": "other@test.local", "scope": "openid https://www.googleapis.com/auth/gmail.modify"})
s, loc = finish(q)
check("partial scopes rejected", "mb_oauth=error" in loc and "gmail.send" in loc, loc)

# revoked grant -> reconnect needed
call(FK, "POST", "/ctl", {"revoked": True})
call(PB, "POST", "/api/test/oauth-cache-clear/" + IB)
s, r = call(PB, "POST", "/api/mailbox/settings/test-connection", {"subject": "team@test.local"}, TA)
check("revoked grant -> clear error", r.get("ok") is False and "oauth_reconnect_needed" in r.get("message", ""), r)
mb = [m for m in call(PB, "GET", "/api/mailbox/settings/inboxes", tok=TA)[1]["inboxes"] if m["id"] == IB][0]
check("mailbox flagged reconnect needed", mb["oauth_error"].startswith("reconnect_needed"), mb)
call(FK, "POST", "/ctl", {"revoked": False})

# disconnect revokes + clears
s, r = call(PB, "POST", "/api/mailbox/settings/inboxes/%s/oauth/disconnect" % IB, {}, TA)
st = call(FK, "GET", "/state")[1]
mb = [m for m in call(PB, "GET", "/api/mailbox/settings/inboxes", tok=TA)[1]["inboxes"] if m["id"] == IB][0]
check("disconnect revokes at Google", "rt-team@test.local" in st["revocations"], st)
check("disconnect clears the mailbox", s == 200 and not mb["oauth_connected"] and not mb["oauth_email"], mb)

# delete a connected mailbox -> revoked
s, r, q = start(IB2)
call(FK, "POST", "/ctl", {"email": "other@test.local", "scope":
     "openid https://www.googleapis.com/auth/userinfo.email https://www.googleapis.com/auth/gmail.modify https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.readonly"})
s, loc = finish(q)
s, r = call(PB, "DELETE", "/api/mailbox/settings/inboxes/" + IB2, None, TA)
st = call(FK, "GET", "/state")[1]
check("deleting a connected mailbox revokes its grant", s == 200 and "rt-other@test.local" in st["revocations"], st)

print("\nRESULT: %d passed, %d failed" % (P, F))
sys.exit(1 if F else 0)
