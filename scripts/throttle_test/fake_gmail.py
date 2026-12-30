import json, base64, re, sys, threading
# Fake Gmail API for scripts/throttle_test: serves threads/history/messages and fails on cue (POST /ctl).
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

PLAN = {}            # key -> remaining failures
FAIL = {"status": 429, "body": None, "retry_after": None}
HITS = {}
THREADS = ["t%d" % i for i in range(1, 10)]   # 9 threads, 3 per page
HISTORY = list(range(101, 106))               # history ids 101..105 -> message m101..m105

def msg(mid, tid):
    body = base64.urlsafe_b64encode(("body of " + mid).encode()).decode()
    return {"id": mid, "threadId": tid, "labelIds": ["INBOX"], "internalDate": "1764000000000",
            "payload": {"mimeType": "text/plain", "headers": [
                {"name": "From", "value": "Cust <cust@example.com>"},
                {"name": "To", "value": "support@test.local"},
                {"name": "Subject", "value": "Subject " + tid},
                {"name": "Message-ID", "value": "<%s@example.com>" % mid}],
                "body": {"data": body, "size": 10}}}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, obj, headers=None):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items(): self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def maybe_fail(self, key):
        HITS[key] = HITS.get(key, 0) + 1
        if PLAN.get(key, 0) > 0:
            PLAN[key] -= 1
            hdr = {"Retry-After": str(FAIL["retry_after"])} if FAIL["retry_after"] else {}
            body = FAIL["body"] or {"error": {"code": FAIL["status"], "message": "Too many requests",
                                              "status": "RESOURCE_EXHAUSTED",
                                              "errors": [{"reason": "rateLimitExceeded"}]}}
            self.send(FAIL["status"], body, hdr); return True
        return False
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); raw = self.rfile.read(n)
        if self.path == "/token": return self.send(200, {"access_token": "tok", "expires_in": 3600})
        if self.path == "/ctl":
            c = json.loads(raw or b"{}")
            PLAN.clear(); PLAN.update(c.get("plan", {}))
            FAIL.update({k: c.get(k) for k in ("status", "body", "retry_after") if k in c})
            if c.get("reset_hits"): HITS.clear()
            return self.send(200, {"ok": True})
        self.send(404, {})
    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query); p = u.path
        if p == "/hits": return self.send(200, HITS)
        m = re.match(r"^/gmail/v1/users/[^/]+/(.*)$", p)
        if not m: return self.send(404, {})
        rest = m.group(1)
        if rest == "threads":
            page = int((q.get("pageToken") or ["0"])[0])
            if self.maybe_fail("list:%d" % page): return
            ids = THREADS[page*3:(page+1)*3]
            out = {"threads": [{"id": t} for t in ids], "resultSizeEstimate": len(THREADS)}
            if (page+1)*3 < len(THREADS): out["nextPageToken"] = str(page+1)
            return self.send(200, out)
        if rest.startswith("threads/"):
            tid = rest.split("/")[1]
            if self.maybe_fail("thread:" + tid): return
            if tid == "t7": return self.send(404, {"error": {"code": 404, "message": "Not Found"}})
            return self.send(200, {"id": tid, "messages": [msg("m-" + tid, tid)]})
        if rest == "history":
            start = int(q["startHistoryId"][0])
            if self.maybe_fail("history"): return
            ents = [{"id": str(h), "messagesAdded": [{"message": {"id": "m%d" % h, "threadId": "h%d" % h}}]}
                    for h in HISTORY if h > start]
            return self.send(200, {"history": ents, "historyId": str(HISTORY[-1])})
        if rest.startswith("messages/"):
            mid = rest.split("/")[1]
            if self.maybe_fail("msg:" + mid): return
            return self.send(200, msg(mid, "h" + mid[1:]))
        if rest.startswith("profile"): return self.send(200, {"historyId": "100"})
        self.send(404, {})

ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
