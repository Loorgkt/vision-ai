#!/bin/bash
# Возвращает -destination для xcodebuild: первый доступный iPhone-симулятор.
set -euo pipefail

DEVICES="$(xcrun simctl list devices available || true)"

# Предпочтительные модели (если есть в образе Xcode)
for PREFERRED in "iPhone 17 Pro" "iPhone 17" "iPhone 16 Pro" "iPhone 16"; do
  if echo "$DEVICES" | grep -q "${PREFERRED} ("; then
    echo "platform=iOS Simulator,name=${PREFERRED}"
    exit 0
  fi
done

# Иначе — первый доступный iPhone
DEVICE="$(echo "$DEVICES" | sed -n 's/^ *\(iPhone [^(]*\) (.*/\1/p' | head -n 1 | sed 's/ *$//')"
if [ -z "$DEVICE" ]; then
  echo "ERROR: на раннере нет доступных iPhone-симуляторов" >&2
  exit 1
fi
echo "platform=iOS Simulator,name=${DEVICE}"
