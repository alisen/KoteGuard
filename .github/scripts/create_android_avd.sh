# Source in the shell that will launch the emulator; create a private AVD root.
# https://developer.android.com/tools/variables
export ANDROID_SDK_HOME="$RUNNER_TEMP/kote-android"
export ANDROID_USER_HOME="$ANDROID_SDK_HOME/.android"
export ANDROID_EMULATOR_HOME="$ANDROID_USER_HOME"
export ANDROID_AVD_HOME="$ANDROID_USER_HOME/avd"
mkdir -p "$ANDROID_AVD_HOME" || return 1

# Both tools see the same environment, even if the image's Java user.home differs.
# Specify the actual data directory as well as the registration directory.
# https://developer.android.com/tools/avdmanager
avd_dir="$ANDROID_AVD_HOME/kote-ci.avd"
avd_ini="$ANDROID_AVD_HOME/kote-ci.ini"
if ! printf 'no\n' | avdmanager create avd --force --name kote-ci --package 'system-images;android-35;google_apis;x86_64' -p "$avd_dir"; then
    echo "AVD creation failed" >&2
    return 1
fi
if [[ ! -s "$avd_ini" || ! -s "$avd_dir/config.ini" ]] || ! grep -Fxq "path=$avd_dir" "$avd_ini"; then
    echo "AVD registration or configuration missing or inconsistent under $ANDROID_AVD_HOME" >&2
    return 1
fi
if ! avd_names=$("$ANDROID_HOME/emulator/emulator" -list-avds); then
    echo "Emulator could not enumerate AVDs" >&2
    return 1
fi
if ! printf '%s\n' "$avd_names" | grep -Fxq kote-ci; then
    echo "Created AVD kote-ci is not visible to the emulator" >&2
    return 1
fi
printf 'Verified AVD kote-ci in %s\n' "$ANDROID_AVD_HOME"
