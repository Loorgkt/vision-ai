#!/usr/bin/env python3
"""Choose an available iPhone by UDID, preferring runtime <= selected SDK."""
import json
import re
import sys


def version(value):
    return tuple(int(x) for x in value.split('.'))


def select(data, sdk):
    candidates = []
    sdk_version = version(sdk)
    preferred = ('iPhone 17 Pro', 'iPhone 17', 'iPhone 16 Pro', 'iPhone 16')
    for runtime, devices in data.get('devices', {}).items():
        match = re.search(r'(?:^|\.)iOS-(\d+(?:-\d+)*)$', runtime)
        if not match:
            continue
        runtime_version = tuple(int(x) for x in match.group(1).split('-'))
        # Matching the SDK major/minor avoids silently choosing a newer runtime.
        if runtime_version > sdk_version:
            continue
        for device in devices:
            name = device.get('name', '')
            udid = device.get('udid', '')
            if not device.get('isAvailable', False) or not name.startswith('iPhone ') or not re.fullmatch(r'[0-9A-Fa-f-]{36}', udid):
                continue
            rank = preferred.index(name) if name in preferred else len(preferred)
            candidates.append((runtime_version, -rank, name, udid))
    if not candidates:
        raise ValueError('Нет доступного iPhone simulator с версией runtime не новее SDK ' + sdk)
    return max(candidates)[3]


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Usage: select_ios_simulator.py SDK_VERSION < simctl.json')
    try:
        print('platform=iOS Simulator,id=' + select(json.load(sys.stdin), sys.argv[1]))
    except (ValueError, KeyError, json.JSONDecodeError) as error:
        raise SystemExit(str(error))


if __name__ == '__main__':
    main()
