# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
from pathlib import Path

try:
    __version__ = (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()
except OSError:  # pragma: no cover - VERSION missing in odd packaging
    __version__ = "0.0.0"
