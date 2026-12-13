#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY_SCRIPT="$ROOT_DIR/scripts/deploy-sovereign.sh"
TEST_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/sovereign-deploy-test.XXXXXX")"
RELEASE_ROOT="$TEST_ROOT/releases"
CURRENT_LINK="$TEST_ROOT/current"
SOURCE_DIST="$TEST_ROOT/dist"
SCAR_ROOT="$TEST_ROOT/scar"
COMMIT_ONE="1111111111111111111111111111111111111111"
COMMIT_TWO="2222222222222222222222222222222222222222"

mkdir -p "$SOURCE_DIST"
printf '%s\n' 'test-release-payload-v1' > "$SOURCE_DIST/app.txt"
printf 'TEST_EVIDENCE_ROOT=%s\n' "$TEST_ROOT"

# An unapproved deployment must return a recoverable confirmation state.
approval_status=0
env SOVEREIGN_RELEASE_ROOT="$RELEASE_ROOT" \
    SOVEREIGN_CURRENT_LINK="$CURRENT_LINK" \
    SOVEREIGN_SOURCE_DIST="$SOURCE_DIST" \
    SOVEREIGN_SCAR_ROOT="$SCAR_ROOT" \
    bash "$DEPLOY_SCRIPT" "$COMMIT_ONE" || approval_status=$?
if [[ "$approval_status" -ne 5 ]]; then
  printf 'FAIL: expected approval exit 5, received %s\n' "$approval_status" >&2
  exit 1
fi
[[ ! -e "$RELEASE_ROOT" ]]
printf '%s\n' 'PASS: deployment requires explicit owner approval'

# First deployment creates an immutable release and append-only receipt pair.
env OWNER_APPROVED_DEPLOY=1 \
    SCAR_ACTOR=ci-deploy-contract-test \
    SOVEREIGN_DEPLOY_REASON=automated-contract-test \
    SOVEREIGN_RELEASE_ROOT="$RELEASE_ROOT" \
    SOVEREIGN_CURRENT_LINK="$CURRENT_LINK" \
    SOVEREIGN_SOURCE_DIST="$SOURCE_DIST" \
    SOVEREIGN_SCAR_ROOT="$SCAR_ROOT" \
    bash "$DEPLOY_SCRIPT" "$COMMIT_ONE"

[[ -L "$CURRENT_LINK" ]]
[[ "$(readlink "$CURRENT_LINK")" == "$RELEASE_ROOT/$COMMIT_ONE" ]]
[[ -s "$RELEASE_ROOT/$COMMIT_ONE/SHA256SUMS" ]]
(
  cd "$RELEASE_ROOT/$COMMIT_ONE"
  sha256sum --check SHA256SUMS
)

# Reusing an immutable release path is rejected without overwriting it.
duplicate_status=0
env OWNER_APPROVED_DEPLOY=1 \
    SOVEREIGN_RELEASE_ROOT="$RELEASE_ROOT" \
    SOVEREIGN_CURRENT_LINK="$CURRENT_LINK" \
    SOVEREIGN_SOURCE_DIST="$SOURCE_DIST" \
    SOVEREIGN_SCAR_ROOT="$SCAR_ROOT" \
    bash "$DEPLOY_SCRIPT" "$COMMIT_ONE" || duplicate_status=$?
if [[ "$duplicate_status" -ne 5 ]]; then
  printf 'FAIL: expected duplicate-release exit 5, received %s\n' "$duplicate_status" >&2
  exit 1
fi
[[ "$(readlink "$CURRENT_LINK")" == "$RELEASE_ROOT/$COMMIT_ONE" ]]

# A second release preserves the previous active symlink as a rollback target.
env OWNER_APPROVED_DEPLOY=1 \
    SCAR_ACTOR=ci-deploy-contract-test \
    SOVEREIGN_DEPLOY_REASON=automated-contract-test \
    SOVEREIGN_RELEASE_ROOT="$RELEASE_ROOT" \
    SOVEREIGN_CURRENT_LINK="$CURRENT_LINK" \
    SOVEREIGN_SOURCE_DIST="$SOURCE_DIST" \
    SOVEREIGN_SCAR_ROOT="$SCAR_ROOT" \
    bash "$DEPLOY_SCRIPT" "$COMMIT_TWO"

[[ "$(readlink "$CURRENT_LINK")" == "$RELEASE_ROOT/$COMMIT_TWO" ]]
backup_link="$(find "$TEST_ROOT" -maxdepth 1 -type l -name 'current.previous.*' -print -quit)"
[[ -n "$backup_link" ]]
[[ "$(readlink "$backup_link")" == "$RELEASE_ROOT/$COMMIT_ONE" ]]

python3 - "$SCAR_ROOT/deployment-receipts.jsonl" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
assert [item["what"] for item in records] == [
    "RELEASE_PREPARED",
    "DEPLOYED",
    "RELEASE_PREPARED",
    "DEPLOYED",
]
assert all(item["who"] == "ci-deploy-contract-test" for item in records)
assert all(item["schema"] == "SCAR-DEPLOYMENT-RECEIPT-v2" for item in records)
print(f"PASS: append-only SCAR receipts={len(records)}")
PY

printf '%s\n' 'DEPLOY_SO VEREIGN_CONTRACT=PASS'
