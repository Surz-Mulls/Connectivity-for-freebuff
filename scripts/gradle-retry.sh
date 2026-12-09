#!/usr/bin/env bash
# Run one Gradle invocation and retry only recognised transient dependency-download failures.
#
# Usage: scripts/gradle-retry.sh <log-file> <command> [args...]
#
# The classifier is deliberately narrow: HTTP 429, selected HTTP 5xx, refused/reset connections,
# DNS failure and socket timeouts. Compile errors, test failures and any other non-zero exit are
# returned at once, so a real source defect can never be hidden by a retry.
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "usage: $0 <log-file> <command> [args...]" >&2
  exit 2
fi

LOG="$1"
shift
mkdir -p "$(dirname "$LOG")"
MAX_ATTEMPTS="${GRADLE_RETRY_ATTEMPTS:-3}"
SLEEP_BASE="${GRADLE_RETRY_SLEEP:-20}"

transient() {
  # Fail closed: only these exact patterns count as a transient network/dependency failure.
  grep -Eiq \
    'HTTP (429|500|502|503|504)|Could not (GET|HEAD|resolve)|Connection reset|Connection refused|Read timed out|connect timed out|Temporary failure in name resolution|Remote host terminated|SSLException: Connection reset' \
    "$LOG"
}

attempt=1
while [ "$attempt" -le "$MAX_ATTEMPTS" ]; do
  echo "== gradle attempt ${attempt}/${MAX_ATTEMPTS}: $*" | tee -a "$LOG"
  set +e
  "$@" 2>&1 | tee -a "$LOG"
  status=${PIPESTATUS[0]}
  set -e
  if [ "$status" -eq 0 ]; then
    exit 0
  fi
  if [ "$attempt" -ge "$MAX_ATTEMPTS" ]; then
    echo "gradle failed after ${MAX_ATTEMPTS} attempts (exit ${status}); full log: ${LOG}" >&2
    exit "$status"
  fi
  if ! transient; then
    echo "gradle failed with a non-transient error (exit ${status}); not retrying. Log: ${LOG}" >&2
    exit "$status"
  fi
  delay=$(( SLEEP_BASE * attempt ))
  echo "transient dependency failure detected; retrying in ${delay}s" | tee -a "$LOG"
  sleep "$delay"
  attempt=$(( attempt + 1 ))
done
