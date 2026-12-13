#!/usr/bin/env bash
set -Eeuo pipefail

commit="${1:?commit SHA required}"
if [[ ! "$commit" =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]]; then
  printf '%s\n' 'status=FAIL_RECOVERABLE' >&2
  printf '%s\n' 'reason=Commit identifier must be a full 40- or 64-character lowercase hexadecimal SHA.' >&2
  printf '%s\n' 'next=Supply the exact immutable commit SHA and retry.' >&2
  exit 2
fi

if [[ "${OWNER_APPROVED_DEPLOY:-0}" != "1" ]]; then
  printf '%s\n' 'status=REQUIRE_CONFIRMATION' >&2
  printf '%s\n' 'reason=This operation changes the active release pointer.' >&2
  printf '%s\n' 'next=Review the release manifest, rollback target, and SCAR receipt path; then set OWNER_APPROVED_DEPLOY=1 for the approved deployment.' >&2
  exit 5
fi

root="${SOVEREIGN_RELEASE_ROOT:-/var/lib/sovereignty/releases}"
current="${SOVEREIGN_CURRENT_LINK:-/var/lib/sovereignty/current}"
source_dist="${SOVEREIGN_SOURCE_DIST:-dist}"
scar_root="${SOVEREIGN_SCAR_ROOT:-/var/lib/sovereignty/scar}"
release="${root}/${commit}"
receipt_log="${scar_root}/deployment-receipts.jsonl"
staging_dir=""

mkdir -p "$root" "$scar_root" "$(dirname "$current")"

if [[ -e "$current" && ! -L "$current" ]]; then
  printf '%s\n' 'status=REQUIRE_CONFIRMATION' >&2
  printf 'reason=Current release path exists but is not a symbolic link: %s\n' "$current" >&2
  printf '%s\n' 'next=Inspect and back up the existing path manually; this script will not replace it or create a release.' >&2
  exit 5
fi

if [[ ! -d "$source_dist" ]]; then
  printf 'status=FAIL_RECOVERABLE\n' >&2
  printf 'reason=Source distribution directory does not exist: %s\n' "$source_dist" >&2
  printf '%s\n' 'next=Build the release artifact and set SOVEREIGN_SOURCE_DIST to its directory.' >&2
  exit 3
fi

source_file="$(find "$source_dist" -type f -print -quit)"
if [[ -z "$source_file" ]]; then
  printf 'status=FAIL_RECOVERABLE\n' >&2
  printf 'reason=Source distribution contains no regular files: %s\n' "$source_dist" >&2
  printf '%s\n' 'next=Populate the release artifact directory and retry.' >&2
  exit 3
fi

if [[ -e "$release" ]]; then
  printf '%s\n' 'status=REQUIRE_CONFIRMATION' >&2
  printf 'reason=Immutable release path already exists: %s\n' "$release" >&2
  printf '%s\n' 'next=Verify the existing release checksums. Do not overwrite it; use a new immutable commit identifier for a different artifact.' >&2
  exit 5
fi

staging_dir="$(mktemp -d "${root}/.${commit}.staging.XXXXXX")"
cleanup() {
  local original_status=$?
  trap - EXIT
  if [[ "$original_status" -ne 0 && -n "$staging_dir" && -d "$staging_dir" ]]; then
    printf 'FAIL_RECOVERABLE: staging evidence preserved at %s\n' "$staging_dir" >&2
    printf '%s\n' 'next=Inspect the preserved staging tree and its command diagnostics before retrying.' >&2
  fi
  return "$original_status"
}
trap cleanup EXIT

cp -a "$source_dist/." "$staging_dir/"

python3 - "$staging_dir" <<'PY'
import hashlib
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
entries = []
for path in sorted(root.rglob("*")):
    if path.is_file() and path.name != "SHA256SUMS":
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        entries.append(f"{digest}  {path.relative_to(root).as_posix()}")
manifest = root / "SHA256SUMS"
with manifest.open("x", encoding="utf-8") as stream:
    stream.write("\n".join(entries) + "\n")
    stream.flush()
    os.fsync(stream.fileno())
print(f"RELEASE_MANIFEST=PASS files={len(entries)} path={manifest}")
PY

mv "$staging_dir" "$release"
staging_dir=""

append_receipt() {
  local event="$1"
  local previous_target="$2"
  local backup_link="$3"
  python3 - "$receipt_log" "$event" "$commit" "$release" "$current" "$previous_target" "$backup_link" <<'PY'
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

output, event, commit, release, current, previous, backup = sys.argv[1:]
path = Path(output)
path.parent.mkdir(parents=True, exist_ok=True)
payload = {
    "schema": "SCAR-DEPLOYMENT-RECEIPT-v2",
    "who": os.environ.get("SCAR_ACTOR") or os.environ.get("GITHUB_ACTOR") or os.environ.get("USER") or "unknown",
    "what": event,
    "when": datetime.now(timezone.utc).isoformat(),
    "where": {"release_path": release, "current_link": current, "receipt_log": str(path)},
    "why": os.environ.get("SOVEREIGN_DEPLOY_REASON", "owner-approved release operation"),
    "how": {
        "commit": commit,
        "previous_target": previous or None,
        "previous_target_backup": backup or None,
        "manifest": str(Path(release) / "SHA256SUMS"),
    },
    "status": event,
}
record = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
try:
    written = 0
    while written < len(record):
        written += os.write(fd, record[written:])
    os.fsync(fd)
finally:
    os.close(fd)
dir_fd = os.open(path.parent, os.O_RDONLY)
try:
    os.fsync(dir_fd)
finally:
    os.close(dir_fd)
print(f"SCAR_RECEIPT_APPEND=PASS event={event} path={path}")
PY
}

previous_target=""
backup_link=""
if [[ -L "$current" ]]; then
  previous_target="$(readlink "$current")"
  backup_link="${current}.previous.$(date -u +%Y%m%dT%H%M%SZ).$"
fi

if ! append_receipt "RELEASE_PREPARED" "$previous_target" "$backup_link"; then
  printf '%s\n' 'status=FAIL_RECOVERABLE' >&2
  printf 'reason=Release was staged at %s but the preparation receipt could not be appended; active pointer was not changed.\n' "$release" >&2
  printf 'next=Repair write access to %s and append a RELEASE_PREPARED receipt before retrying.\n' "$receipt_log" >&2
  exit 7
fi

if [[ -n "$previous_target" ]]; then
  if ! ln -s "$previous_target" "$backup_link"; then
    printf '%s\n' 'status=FAIL_RECOVERABLE' >&2
    printf 'reason=Could not preserve previous current-link target at %s.\n' "$backup_link" >&2
    printf 'next=Inspect the existing current link and backup path; the prepared release remains at %s and the active pointer is unchanged.\n' "$release" >&2
    exit 8
  fi
  printf 'PREVIOUS_RELEASE_BACKUP=%s\n' "$backup_link"
fi

next_link="${current}.next.$(date -u +%Y%m%dT%H%M%SZ).$$"
if ! ln -s "$release" "$next_link"; then
  printf '%s\n' 'status=FAIL_RECOVERABLE' >&2
  printf 'reason=Could not create next release link: %s.\n' "$next_link" >&2
  printf 'next=Inspect directory permissions; the prepared release remains at %s and the active pointer is unchanged.\n' "$release" >&2
  exit 8
fi
if ! mv -Tf "$next_link" "$current"; then
  printf '%s\n' 'status=FAIL_RECOVERABLE' >&2
  printf 'reason=Atomic current-link switch failed; next link preserved at %s.\n' "$next_link" >&2
  printf '%s\n' 'next=Inspect the current link and preserved next link; retry only after resolving the filesystem error.' >&2
  exit 8
fi

if ! append_receipt "DEPLOYED" "$previous_target" "$backup_link"; then
  printf '%s\n' 'status=DEPLOYED_RECEIPT_PENDING' >&2
  printf 'current=%s\n' "$current" >&2
  printf 'release=%s\n' "$release" >&2
  printf 'previous_release_backup=%s\n' "${backup_link:-none}" >&2
  printf 'next=Deployment pointer changed. Restore receipt-log write access and append the DEPLOYED event to %s.\n' "$receipt_log" >&2
  exit 9
fi

printf '%s\n' 'SOVEREIGN_ARTIFACT_DEPLOYMENT=PASS'
printf 'SOVEREIGN_RELEASE=%s\n' "$release"
printf 'SOVEREIGN_CURRENT=%s\n' "$current"
printf 'SOVEREIGN_PREVIOUS=%s\n' "${previous_target:-none}"
printf 'SOVEREIGN_SCAR_RECEIPTS=%s\n' "$receipt_log"
