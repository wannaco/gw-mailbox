#!/usr/bin/env python3
"""Fake Google OAuth + Gmail profile endpoint for scripts/oauth_test/run.sh.

/token   authorization_code (checks client secret, redirect_uri, PKCE S256)
         refresh_token      (or invalid_grant when /ctl sets revoked=True)
/revoke  records revoked tokens
/gmail/v1/users/<email>/profile  requires a Bearer access token we issued
/ctl     POST json to change behaviour: {"email": ..., "scope": ..., "revoked": bool}
/state   GET what happened (revocations, last token request)
"""
import base64, hashlib, json, sys, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

CLIENT_ID, CLIENT_SECRET = "cid.apps.googleusercontent.com", "test-secret"
FULL = ("openid https://www.googleapis.com/auth/userinfo.email "
        "https://www.googleapis.com/auth/gmail.modify https://www.googleapis.com/auth/gmail.send "
        "https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.readonly")
S = {"email": "team@test.local", "scope": FULL, "revoked": False, "revocations": [], "codes": {}, "access": {}, "n": 0}

def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def idtok(email): return ".".join([b64u(b'{"alg":"RS256"}'), b64u(json.dumps({"email": email, "email_verified": True}).encode()), "sig"])

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/state":
            return self.send(200, {k: S[k] for k in ("revocations", "n")})
        if u.path == "/mint-code":  # test helper: what Google would return to the browser
            q = urllib.parse.parse_qs(u.query)
            S["n"] += 1; code = "code%d" % S["n"]
            S["codes"][code] = {"challenge": q["challenge"][0], "redirect_uri": q["redirect_uri"][0]}
            return self.send(200, {"code": code})
        if u.path.startswith("/gmail/v1/users/") and u.path.endswith("/profile"):
            who = urllib.parse.unquote(u.path.split("/")[4])
            tok = (self.headers.get("Authorization") or "").replace("Bearer ", "")
            if S["access"].get(tok) != who:
                return self.send(401, {"error": {"code": 401, "message": "bad token for " + who}})
            return self.send(200, {"emailAddress": who, "historyId": "100", "messagesTotal": 7})
        self.send(404, {})
    def do_POST(self):
        u = urllib.parse.urlparse(self.path); raw = self.body()
        if u.path == "/ctl":
            S.update(json.loads(raw or "{}")); return self.send(200, {"ok": True})
        f = {k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}
        if u.path == "/revoke":
            S["revocations"].append(f.get("token", "")); return self.send(200, {})
        if u.path == "/token":
            if f.get("client_id") != CLIENT_ID or f.get("client_secret") != CLIENT_SECRET:
                return self.send(401, {"error": "invalid_client"})
            if f.get("grant_type") == "authorization_code":
                c = S["codes"].pop(f.get("code", ""), None)
                if not c: return self.send(400, {"error": "invalid_grant"})
                if c["redirect_uri"] != f.get("redirect_uri"): return self.send(400, {"error": "redirect_uri_mismatch"})
                if b64u(hashlib.sha256(f.get("code_verifier", "").encode()).digest()) != c["challenge"]:
                    return self.send(400, {"error": "invalid_grant", "error_description": "pkce"})
                S["n"] += 1; at = "at%d" % S["n"]; S["access"][at] = S["email"]
                return self.send(200, {"access_token": at, "expires_in": 3600, "refresh_token": "rt-" + S["email"],
                                       "scope": S["scope"], "id_token": idtok(S["email"])})
            if f.get("grant_type") == "refresh_token":
                if S["revoked"]: return self.send(400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
                who = f.get("refresh_token", "")[3:]
                S["n"] += 1; at = "at%d" % S["n"]; S["access"][at] = who
                return self.send(200, {"access_token": at, "expires_in": 3600})
        self.send(404, {})

HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
