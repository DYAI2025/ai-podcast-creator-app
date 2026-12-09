"""Zugriff auf den macOS-Schlüsselbund. Geheimnisse bleiben im Arbeitsspeicher und werden nie geloggt."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def _security() -> str | None:
    return shutil.which("security") or ("/usr/bin/security" if Path("/usr/bin/security").exists() else None)


def read(service: str) -> str | None:
    """Liest das Geheimnis eines Eintrags."""
    sec = _security()
    if not sec or not service:
        return None
    try:
        r = subprocess.run([sec, "find-generic-password", "-s", service, "-w"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    value = r.stdout.strip()
    return value if r.returncode == 0 and value else None


def exists(service: str) -> bool:
    """Prüft nur, ob es den Eintrag gibt. Das Geheimnis wird dabei nicht gelesen."""
    sec = _security()
    if not sec or not service:
        return False
    try:
        return subprocess.run([sec, "find-generic-password", "-s", service], capture_output=True, text=True, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
