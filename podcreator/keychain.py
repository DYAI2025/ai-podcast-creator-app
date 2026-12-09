"""Zugriff auf den macOS-Schlüsselbund. Geheimnisse bleiben im Arbeitsspeicher und werden nie geloggt."""
from __future__ import annotations

import re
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


KONTO = "podcast-terminal"


def write(service: str, secret: str) -> bool:
    """Legt einen Eintrag an oder ersetzt ihn.

    Das Geheimnis geht über die Standardeingabe an das Schlüsselbund-Werkzeug, nicht als Programmargument:
    So taucht es in keiner Prozessliste auf.
    """
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,80}", service or ""):
        raise ValueError("Ungültiger Name für den Schlüsselbund-Eintrag.")
    if not re.fullmatch(r"[A-Za-z0-9._-]{8,400}", secret or ""):
        raise ValueError("Das sieht nicht wie ein Schlüssel aus: erlaubt sind Buchstaben, Ziffern, Punkt, Binde- und Unterstrich.")
    sec = _security()
    if not sec:
        return False
    befehl = f'add-generic-password -U -s "{service}" -a "{KONTO}" -w "{secret}"\n'
    try:
        r = subprocess.run([sec, "-i"], input=befehl, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and exists(service)


def delete(service: str) -> bool:
    sec = _security()
    if not sec or not service:
        return False
    try:
        return subprocess.run([sec, "delete-generic-password", "-s", service], capture_output=True, text=True, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
