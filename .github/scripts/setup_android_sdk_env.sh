# Source from the Ubuntu Android smoke step; do not rely on the runner PATH.
# GitHub's image installs sdkmanager under cmdline-tools/latest/bin.
# https://github.com/actions/runner-images/blob/ubuntu24/20261129.29/images/ubuntu/scripts/build/install-android-sdk.sh
if [[ -n "${ANDROID_HOME:-}" && -n "${ANDROID_SDK_ROOT:-}" && ! "$ANDROID_HOME" -ef "$ANDROID_SDK_ROOT" ]]; then
    echo "Android SDK environment paths disagree: ANDROID_HOME and ANDROID_SDK_ROOT" >&2
    return 1
fi
android_sdk_root="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-/usr/local/lib/android/sdk}}"
if [[ ! -d "$android_sdk_root" ]]; then
    echo "Android SDK directory not found: $android_sdk_root" >&2
    return 1
fi

android_tools_bin=""
# Prefer the image's documented layout, then its versioned 12.0 layout.
for candidate in "$android_sdk_root/cmdline-tools/latest/bin" "$android_sdk_root/cmdline-tools/12.0/bin"; do
    if [[ -x "$candidate/sdkmanager" && -x "$candidate/avdmanager" ]]; then
        android_tools_bin="$candidate"
        break
    fi
done
if [[ -z "$android_tools_bin" ]]; then
    echo "Android SDK command-line tools (sdkmanager and avdmanager) missing under $android_sdk_root/cmdline-tools/{latest,12.0}/bin" >&2
    return 1
fi
if [[ -z "${JAVA_HOME_17_X64:-}" || ! -x "$JAVA_HOME_17_X64/bin/java" ]]; then
    echo "Runner JDK 17 not found" >&2
    return 1
fi

# GITHUB_ENV/PATH apply to subsequent steps, not this shell.
export ANDROID_HOME="$android_sdk_root"
export ANDROID_SDK_ROOT="$android_sdk_root"
export JAVA_HOME="$JAVA_HOME_17_X64"
export PATH="$JAVA_HOME/bin:$android_tools_bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
printf '%s\n' "ANDROID_HOME=$ANDROID_HOME" "ANDROID_SDK_ROOT=$ANDROID_SDK_ROOT" "JAVA_HOME=$JAVA_HOME" >> "$GITHUB_ENV"
printf '%s\n' "$JAVA_HOME/bin" "$android_tools_bin" "$ANDROID_HOME/platform-tools" "$ANDROID_HOME/emulator" >> "$GITHUB_PATH"
