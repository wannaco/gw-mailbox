#!/usr/bin/env bash
# Rate-limit regression test: runs a throwaway copy of the app against a fake
# Gmail API that returns 429/503 on cue, and checks no mail is lost.
# Usage: scripts/throttle_test/run.sh   (needs python3 + openssl; repo untouched)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"; HERE="$REPO/scripts/throttle_test"
T="$(mktemp -d)"; FPORT=18999; PPORT=18090
cleanup() { kill "${PB_PID:-}" "${FK_PID:-}" 2>/dev/null || true; rm -rf "$T"; }
trap cleanup EXIT
cp -r "$REPO/pb_hooks" "$REPO/pb_migrations" "$REPO/pocketbase" "$T/"
cp "$HERE/zz_test.pb.js" "$T/pb_hooks/"
sed -i "s#https://gmail.googleapis.com/gmail/v1#http://127.0.0.1:$FPORT/gmail/v1#; s#\"https://oauth2.googleapis.com/token\",\$#\"http://127.0.0.1:$FPORT/token\",#" "$T/pb_hooks/lib/helpers.js"
openssl genrsa -out "$T/key.pem" 2048 2>/dev/null
python3 -c "import json,sys;json.dump({'client_email':'t@t.iam.gserviceaccount.com','private_key':open(sys.argv[1]).read()},open(sys.argv[2],'w'))" "$T/key.pem" "$T/sa.json"
python3 "$HERE/fake_gmail.py" $FPORT >"$T/fake.log" 2>&1 & FK_PID=$!
(cd "$T" && GOOGLE_SA_FILE="$T/sa.json" MAILBOX_ALLOWED_MAILBOXES="a@test.local,b@test.local,c@test.local,d@test.local,e@test.local" MAILBOX_ADMIN_EMAIL=admin@test.local MAILBOX_ADMIN_PASSWORD=Testpass12345 \
  exec ./pocketbase serve --http=127.0.0.1:$PPORT --dir="$T/pb_data" >"$T/pb.log" 2>&1) & PB_PID=$!
for _ in $(seq 30); do curl -sf "http://127.0.0.1:$PPORT/api/health" >/dev/null && break; sleep 0.5; done
python3 "$HERE/drive.py"
