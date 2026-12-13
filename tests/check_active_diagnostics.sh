#!/usr/bin/env bash
set -Eeuo pipefail

FILES=(
  .github/workflows/docker-publish.yml
  .github/workflows/rust-clippy.yml
  .github/workflows/Diamond_5D_Memory_Core.yml
  .github/workflows/sovereign-oauth-generator.yml
  scripts/deploy-sovereign.sh
  scripts/eeg_streaming.py
  scripts/sovereignty-gate-live.html
  .devcontainer/sovereignty-gate-live.html
  Makefile
)

for file in "${FILES[@]}"; do
  if [[ ! -f "$file" ]]; then
    printf 'FAIL_RECOVERABLE: expected active file missing: %s\n' "$file" >&2
    printf '%s\n' 'next=Restore the file or update the explicit active-file inventory in this test.' >&2
    exit 2
  fi
  if matches="$(grep -nE '2>/dev/null|&>/dev/null|2>nul|rm[[:space:]]+-rf([[:space:]]|$)' "$file")"; then
    printf 'FAIL: suppressed diagnostics or recursive deletion in %s\n' "$file" >&2
    printf '%s\n' "$matches" >&2
    printf '%s\n' 'next=Preserve stderr, replace destructive cleanup with an owner-approved reversible archive, and rerun.' >&2
    exit 3
  else
    grep_status=$?
    if [[ "$grep_status" -ne 1 ]]; then
      printf 'FAIL_RECOVERABLE: grep scan error %s for %s\n' "$grep_status" "$file" >&2
      printf '%s\n' 'next=Inspect the visible filesystem or permission error and rerun.' >&2
      exit "$grep_status"
    fi
  fi
  printf 'DIAGNOSTICS_POLICY=PASS file=%s\n' "$file"
done
