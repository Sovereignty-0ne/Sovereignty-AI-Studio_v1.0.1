#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
TEST_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/sovereign-ca-make-test.XXXXXX")"
FAKE_BIN="$TEST_ROOT/bin"
WORK="$TEST_ROOT/work"
CALL_LOG="$TEST_ROOT/openssl.calls"
mkdir -p "$FAKE_BIN" "$WORK/ca/private" "$WORK/ca/certs" "$WORK/ca/crl" "$WORK/ca/newcerts"
cp "$ROOT_DIR/Makefile" "$WORK/Makefile"
printf '%s\n' 'test-ca-config' > "$WORK/ca.cnf"

cat > "$FAKE_BIN/openssl" <<'SH'
#!/usr/bin/env bash
set -Eeuo pipefail
printf 'OPENSSL_CALL=%s\n' "$*" >> "$OPENSSL_CALL_LOG"
if [[ "$1" == "x509" ]]; then
  printf '%s\n' 'SHA384 Fingerprint=CI-TEST'
else
  printf 'UNEXPECTED_OPENSSL_MUTATION=%s\n' "$*" >&2
  exit 90
fi
SH
chmod 700 "$FAKE_BIN/openssl"

printf '%s\n' 'existing-ca-key' > "$WORK/ca/private/ca.key"
printf '%s\n' 'existing-ca-cert' > "$WORK/ca/certs/ca.crt"
printf '%s\n' 'existing-index-record' > "$WORK/ca/index.txt"
printf '%s\n' '1234' > "$WORK/ca/serial"
ln -s ca.crt "$WORK/ca/cacert.pem"
printf '%s\n' 'existing-service-key' > "$WORK/gateone-server.key"
printf '%s\n' 'existing-service-cert' > "$WORK/gateone-server.crt"
printf '%s\n' 'existing-service-csr' > "$WORK/gateone-server.csr"
printf '%s\n' 'existing-client-key' > "$WORK/keycloak-client.key"
printf '%s\n' 'existing-client-cert' > "$WORK/keycloak-client.crt"
printf '%s\n' 'existing-client-csr' > "$WORK/keycloak-client.csr"

export OPENSSL_CALL_LOG="$CALL_LOG"
export PATH="$FAKE_BIN:$PATH"
cd "$WORK"

make dirs
[[ "$(cat ca/serial)" == "1234" ]]
[[ "$(cat ca/index.txt)" == "existing-index-record" ]]
make ca
make service
make client

[[ -s gateone-server.csr ]]
[[ -s keycloak-client.csr ]]
[[ -s gateone-server.key ]]
[[ -s keycloak-client.key ]]

python3 - "$CALL_LOG" <<'PY'
import sys
from pathlib import Path
calls = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
assert calls
assert all(line.startswith("OPENSSL_CALL=x509 ") for line in calls), calls
print(f"PASS: existing CA/service/client identities inspected only; calls={len(calls)}")
PY

make clean-plan
clean_status=0
make clean || clean_status=$?
if [[ "$clean_status" -ne 2 ]]; then
  printf 'FAIL: expected clean confirmation exit 5, received %s\n' "$clean_status" >&2
  exit 1
fi
[[ -s ca/private/ca.key ]]
[[ -s gateone-server.key ]]
[[ -s keycloak-client.key ]]
printf '%s\n' 'PASS: clean requires owner approval and preserves active material'

OWNER_APPROVED_CA_CLEAN=1 make clean
[[ ! -e ca ]]
ca_archive="$(find . -maxdepth 1 -type d -name 'ca.archive.*' -print -quit)"
service_archive="$(find . -maxdepth 1 -type f -name 'gateone-server.key.archive.*' -print -quit)"
client_archive="$(find . -maxdepth 1 -type f -name 'keycloak-client.key.archive.*' -print -quit)"
[[ -n "$ca_archive" ]]
[[ -n "$service_archive" ]]
[[ -n "$client_archive" ]]
printf '%s\n' 'MAKEFILE_CA_PRESERVATION=PASS'
printf 'TEST_EVIDENCE_ROOT=%s\n' "$TEST_ROOT"
