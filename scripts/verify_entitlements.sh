#!/usr/bin/env bash
# Assert the exact entitlement sets of a built MarcutApp.app and its Ollama helper.
#
#   app    = app-sandbox, files.user-selected.read-write, files.bookmarks.app-scope,
#            network.client, network.server
#            (+ com.apple.application-identifier and com.apple.developer.team-identifier,
#             only in App Store mode)
#   helper = app-sandbox + inherit, nothing else
#
# App Store mode is selected with --appstore, or detected from
# Contents/embedded.provisionprofile.
#
# Usage: scripts/verify_entitlements.sh [--appstore] /path/to/MarcutApp.app [helper.app]
set -euo pipefail

APPSTORE_MODE=0
if [ "${1:-}" = "--appstore" ]; then
  APPSTORE_MODE=1
  shift
fi

APP_BUNDLE=${1:?"Usage: scripts/verify_entitlements.sh [--appstore] /path/to/MarcutApp.app [helper.app]"}
HELPER_BUNDLE=${2:-"${APP_BUNDLE}/Contents/Helpers/Ollama.app"}

if [ -f "${APP_BUNDLE}/Contents/embedded.provisionprofile" ]; then
  APPSTORE_MODE=1
fi

APP_EXPECTED=(
  "com.apple.security.app-sandbox"
  "com.apple.security.files.user-selected.read-write"
  "com.apple.security.files.bookmarks.app-scope"
  "com.apple.security.network.client"
  "com.apple.security.network.server"
)
APP_STORE_ONLY=(
  "com.apple.application-identifier"
  "com.apple.developer.team-identifier"
)
HELPER_EXPECTED=(
  "com.apple.security.app-sandbox"
  "com.apple.security.inherit"
)

# Prints the sorted entitlement key set of a signed bundle, one per line.
entitlement_keys() {
  codesign -d --entitlements :- "$1" 2>/dev/null | python3 -c '
import plistlib, sys
raw = sys.stdin.buffer.read()
start = raw.find(b"<?xml")
if start < 0:
    sys.exit(3)
for key in sorted(plistlib.loads(raw[start:])):
    print(key)
'
}

# check_entitlements <label> <bundle> <allow-optional: 1|0> <expected...>
check_entitlements() {
  local label="$1" bundle="$2" allow_optional="$3"
  shift 3
  local -a expected=("$@")
  if [ ! -e "$bundle" ]; then
    echo "ENTITLEMENTS: FAILED (${label} not found at ${bundle})" >&2
    return 1
  fi
  echo "ENTITLEMENTS: ${label} ${bundle}"
  local actual
  if ! actual="$(entitlement_keys "$bundle")" || [ -z "$actual" ]; then
    echo "ENTITLEMENTS: FAILED (${label} has no readable entitlements)" >&2
    return 1
  fi
  printf '  %s\n' $actual

  local want
  want="$(printf '%s\n' "${expected[@]}" | sort)"
  local extra missing
  extra="$(comm -13 <(printf '%s\n' "$want") <(printf '%s\n' "$actual"))"
  missing="$(comm -23 <(printf '%s\n' "$want") <(printf '%s\n' "$actual"))"
  if [ "$allow_optional" = "1" ] && [ -n "$extra" ]; then
    local remaining="" key
    while IFS= read -r key; do
      local allowed=0 opt
      for opt in "${APP_STORE_ONLY[@]}"; do
        [ "$key" = "$opt" ] && allowed=1
      done
      [ "$allowed" = "0" ] && remaining+="${key}"$'\n'
    done <<< "$extra"
    extra="${remaining%$'\n'}"
  fi
  local failed=0
  if [ -n "$extra" ]; then
    echo "ENTITLEMENTS: FAILED (${label} has unexpected entitlements: $(echo "$extra" | tr '\n' ' '))" >&2
    failed=1
  fi
  if [ -n "$missing" ]; then
    echo "ENTITLEMENTS: FAILED (${label} is missing entitlements: $(echo "$missing" | tr '\n' ' '))" >&2
    failed=1
  fi
  return "$failed"
}

status=0
if [ "$APPSTORE_MODE" = "1" ]; then
  # App Store mode REQUIRES the identifier entitlements on the main app.
  check_entitlements "app" "$APP_BUNDLE" 0 "${APP_EXPECTED[@]}" "${APP_STORE_ONLY[@]}" || status=1
else
  check_entitlements "app" "$APP_BUNDLE" 0 "${APP_EXPECTED[@]}" || status=1
fi
check_entitlements "ollama-helper" "$HELPER_BUNDLE" 0 "${HELPER_EXPECTED[@]}" || status=1

# The App Store rejects application-identifier on nested code: nothing under Frameworks may
# carry entitlements at all.
if [ -d "${APP_BUNDLE}/Contents/Frameworks" ]; then
  while IFS= read -r nested; do
    if codesign -d --entitlements :- "$nested" 2>/dev/null | grep -q "<key>"; then
      echo "ENTITLEMENTS: FAILED (nested code ${nested} carries entitlements)" >&2
      status=1
    fi
  done < <(find "${APP_BUNDLE}/Contents/Frameworks" -type f \( -name "*.dylib" -o -name "*.so" -o -path "*/Versions/*/Python" \) 2>/dev/null)
fi

if [ "$status" -eq 0 ]; then
  echo "ENTITLEMENTS: OK"
fi
exit "$status"
