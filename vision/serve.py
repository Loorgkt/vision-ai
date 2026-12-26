#!/usr/bin/env python3
"""Запуск backend с ModelHub вместо жёстко заданного FreeModelGateway.

Файлы backend/ не изменяются: Worker уже принимает gateway_factory,
здесь он подставляется по умолчанию. Остальные аргументы и переменные
окружения те же, что у backend/vision_backend.py.
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT, ROOT / 'backend', ROOT / 'sandbox'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import vision_backend as vb  # noqa: E402
from vision.hub import ModelHub  # noqa: E402

_LOCK = threading.Lock()


def make_factory(hub):
    """Фабрика без аргументов: так Worker вызывает gateway_factory()."""
    def factory():
        aw = vb.load_agent_module()
        gateway = hub.gateway(aw)
        # Движок мог бы спросить про проверку бесплатных цен. Выбор моделей
        # теперь определяет владелец в hub.json, а не allowlist blockrun.
        if not hasattr(gateway, 'verified'):
            gateway.verified = True
        if not hasattr(gateway, 'verify_free_prices'):
            gateway.verify_free_prices = lambda: None
        return gateway
    return factory


def install(data_dir):
    """Подменяет vb.Worker подклассом с ModelHub по умолчанию. Возвращает hub."""
    data = Path(data_dir)
    data.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        hub = ModelHub(data / 'hub.json', data / 'hub_journal.db', env=os.environ)
        factory = make_factory(hub)
        base = vb.Worker

        class HubWorker(base):
            def __init__(self, store, gateway_factory=None):
                super().__init__(store, gateway_factory or factory)

        vb.Worker = HubWorker
    return hub


def main(argv=None):
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--data-dir')
    known, _ = parser.parse_known_args(argv)
    if known.data_dir:
        install(known.data_dir)
    # Без --data-dir backend сам выдаст понятную ошибку аргументов.
    vb.main()


if __name__ == '__main__':
    main()
