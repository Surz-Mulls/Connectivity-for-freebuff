#!/usr/bin/env bash
# Fixture test for scripts/gradle-retry.sh: transient failures retry, real failures do not.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export GRADLE_RETRY_SLEEP=0
export GRADLE_RETRY_ATTEMPTS=3

fail() { echo "FAIL: $*" >&2; exit 1; }

# 1. A transient HTTP 429 fails twice, then succeeds.
cat > "$WORK/flaky.sh" <<'EOS'
#!/usr/bin/env bash
count_file="$1"
count=0
[ -f "$count_file" ] && count=$(cat "$count_file")
count=$((count + 1))
echo "$count" > "$count_file"
if [ "$count" -lt 3 ]; then
  echo "Could not GET 'https://repo.maven.apache.org/x.jar'. Received status code 429 from server: Too Many Requests" >&2
  exit 1
fi
echo "BUILD SUCCESSFUL"
EOS
chmod +x "$WORK/flaky.sh"
bash "$ROOT/scripts/gradle-retry.sh" "$WORK/flaky.log" "$WORK/flaky.sh" "$WORK/count" >/dev/null
[ "$(cat "$WORK/count")" -eq 3 ] || fail "transient failure was not retried exactly three times"

# 2. A compile error must not be retried.
cat > "$WORK/compile.sh" <<'EOS'
#!/usr/bin/env bash
count_file="$1"
count=0
[ -f "$count_file" ] && count=$(cat "$count_file")
echo $((count + 1)) > "$count_file"
echo "e: file.kt:12:1 Unresolved reference: Foo" >&2
exit 1
EOS
chmod +x "$WORK/compile.sh"
set +e
bash "$ROOT/scripts/gradle-retry.sh" "$WORK/compile.log" "$WORK/compile.sh" "$WORK/compile-count" >/dev/null 2>&1
status=$?
set -e
[ "$status" -eq 1 ] || fail "compile failure exit code was not preserved"
[ "$(cat "$WORK/compile-count")" -eq 1 ] || fail "compile failure was retried"

# 3. An exhausted transient series stays red after the bounded attempt count.
cat > "$WORK/always.sh" <<'EOS'
#!/usr/bin/env bash
count_file="$1"
count=0
[ -f "$count_file" ] && count=$(cat "$count_file")
echo $((count + 1)) > "$count_file"
echo "Connection reset" >&2
exit 7
EOS
chmod +x "$WORK/always.sh"
set +e
bash "$ROOT/scripts/gradle-retry.sh" "$WORK/always.log" "$WORK/always.sh" "$WORK/always-count" >/dev/null 2>&1
status=$?
set -e
[ "$status" -eq 7 ] || fail "exhausted retry series did not return the command exit code"
[ "$(cat "$WORK/always-count")" -eq 3 ] || fail "retry limit was not enforced"

echo "OK: gradle retry fixture tests passed"
