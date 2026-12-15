#!/bin/bash
# Уникальный UDID: не выбирать одноимённый девайс с несовместимым runtime.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SDK_VERSION="$(xcrun --sdk iphonesimulator --show-sdk-version)"
xcrun simctl list devices available -j | python3 "$SCRIPT_DIR/select_ios_simulator.py" "$SDK_VERSION"
