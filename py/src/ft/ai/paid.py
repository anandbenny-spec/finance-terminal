"""Which AI tasks may spend money (config/ai_paid.yaml). It fails closed: no file or no list means nothing may spend."""
from __future__ import annotations

from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config" / "ai_paid.yaml"


def paid_tasks() -> frozenset[str]:
    try:
        data = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return frozenset()
    return frozenset(data.get("paid_tasks") or ())
