#!/usr/bin/env bash
# Emulator pairing test body. Run with bash from android-emulator-runner, because
# the action itself executes `script:` lines with /bin/sh (dash on Ubuntu).
set -euo pipefail

export HOME="${RUNNER_TEMP}/continuity-home"
export XDG_CONFIG_HOME="${HOME}/.config"
export XDG_DATA_HOME="${HOME}/.local/share"
export XDG_STATE_HOME="${HOME}/.local/state"

LOG_DIR="artifacts/android-emulator"
mkdir -p "${LOG_DIR}"

collect_adb_logs() {
    local status=$?
    if [ "${status}" -eq 0 ]; then
        return 0
    fi
    echo "Emulator pairing failed with exit code ${status}; collecting ADB logs."
    {
        echo "--- adb devices -l ---"
        adb devices -l || true
        echo "--- adb shell getprop ---"
        adb shell getprop || true
        echo "--- adb shell dumpsys activity activities ---"
        adb shell dumpsys activity activities || true
        echo "--- adb shell dumpsys meminfo dev.continuity.app ---"
        adb shell dumpsys meminfo dev.continuity.app || true
        echo "--- adb shell uiautomator dump ---"
        adb shell uiautomator dump /sdcard/continuity-failure-window.xml || true
        adb shell cat /sdcard/continuity-failure-window.xml || true
    } > "${LOG_DIR}/adb-diagnostics.txt" 2>&1
    adb logcat -d -t 8000 > "${LOG_DIR}/logcat.txt" 2>&1 || true
    return 0
}
trap collect_adb_logs EXIT

adb install -r dist/continuity-android-debug.apk
adb shell pm grant dev.continuity.app android.permission.POST_NOTIFICATIONS
adb logcat -c
python scripts/tests/android_emulator_pairing.py
if adb logcat -d -t 4000 | grep -E "FATAL EXCEPTION|Process: dev.continuity.app"; then
    echo "Android app crashed during emulator pairing" >&2
    exit 1
fi
