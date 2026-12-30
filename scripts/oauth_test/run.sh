#!/usr/bin/env bash
# Per-mailbox OAuth regression test: throwaway copy of the app + fake Google.
# Usage: scripts/oauth_test/run.sh   (needs python3; repo untouched)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"; HERE="$REPO/scripts/oauth_test"
T="$(mktemp -d)"; FPORT=18998; PPORT=18091
cleanup() { kill "${PB_PID:-}" "${FK_PID:-}" 2>/dev/null || true; rm -rf "$T"; }
trap cleanup EXIT
cp -r "$REPO/pb_hooks" "$REPO/pb_migrations" "$REPO/pocketbase" "$T/"
cp "$HERE/zz_test.pb.js" "$T/pb_hooks/"
sed -i "s#https://gmail.googleapis.com/gmail/v1#http://127.0.0.1:$FPORT/gmail/v1#" "$T/pb_hooks/lib/helpers.js"
python3 "$HERE/fake_google.py" $FPORT >"$T/fake.log" 2>&1 & FK_PID=$!
# No service account and an empty DWD allowlist: everything must work via OAuth alone.
(cd "$T" && MAILBOX_ADMIN_EMAIL=admin@test.local MAILBOX_ADMIN_PASSWORD=Testpass12345 \
  MAILBOX_TOKEN_KEY=0123456789abcdef0123456789abcdef MAILBOX_ALLOWED_MAILBOXES= \
  GOOGLE_OAUTH_TOKEN_URL=http://127.0.0.1:$FPORT/token GOOGLE_OAUTH_REVOKE_URL=http://127.0.0.1:$FPORT/revoke \
  exec ./pocketbase serve --http=127.0.0.1:$PPORT --dir="$T/pb_data" >"$T/pb.log" 2>&1) & PB_PID=$!
for _ in $(seq 30); do curl -sf "http://127.0.0.1:$PPORT/api/health" >/dev/null && break; sleep 0.5; done
python3 "$HERE/drive.py" || { echo "--- pb.log (tail)"; tail -30 "$T/pb.log"; exit 1; }
