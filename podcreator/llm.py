"""Wer das Skript schreibt: Claude (Abo über Claude Code oder Anthropic-Schlüssel), GPT (OpenAI-Schlüssel) oder Qwen (Alibaba-Schlüssel).

Schlüssel kommen aus dem macOS-Schlüsselbund, bleiben im Arbeitsspeicher und werden nie geloggt oder gespeichert.
"""
from __future__ import annotations

import json
import os
import shutil
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from . import config, keychain


class LLMError(Exception):
    pass


def _find_bin(name: str, extra: tuple[str, ...] = ()) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for p in extra:
        if Path(p).expanduser().exists():
            return str(Path(p).expanduser())
    return None


def claude_cli_path() -> str | None:
    return _find_bin("claude", ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"))


def get_api_key(service: str) -> tuple[str | None, str]:
    """Liest den Schlüssel aus dem Schlüsselbund; nur wenn dort nichts liegt, aus ANTHROPIC_API_KEY."""
    key = keychain.read(service)
    if key:
        return key, f"Schlüsselbund ({service})"
    env = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if env:
        return env, "Umgebungsvariable ANTHROPIC_API_KEY"
    return None, "nicht gefunden"


def api_key_present(service: str) -> tuple[bool, str]:
    """Prüft nur, ob es den Eintrag gibt. Der Schlüssel selbst wird dabei nicht gelesen."""
    if keychain.exists(service):
        return True, f"Schlüsselbund ({service})"
    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
        return True, "Umgebungsvariable ANTHROPIC_API_KEY"
    return False, "nicht gefunden"


NAMEN = {"cli": "Claude (Abo)", "api": "Claude", "openai": "GPT", "qwen": "Qwen"}


def status(settings: dict) -> dict:
    found, source = api_key_present(settings.get("keychain_service", ""))
    cli = bool(claude_cli_path())
    keys = {
        "anthropic": found,
        "openai": keychain.exists(settings.get("openai_keychain_service", "")),
        "qwen": keychain.exists(settings.get("dashscope_keychain_service", "")),
    }
    backend = settings.get("llm_backend")
    return {
        "api_key_found": found,
        "api_key_source": source,
        "cli_found": cli,
        "keys": keys,
        # bereit heißt: Für den gewählten Weg ist alles da. Ob der Schlüssel gilt, zeigt erst "Zugang prüfen".
        "ready": {"cli": cli, "api": found, "openai": keys["openai"], "qwen": keys["qwen"]}.get(backend, False),
        "backend": backend,
        "name": NAMEN.get(backend, "?"),
        "model": {"openai": settings.get("openai_model"), "qwen": settings.get("qwen_model")}.get(backend, settings.get("llm_model")),
        "effort": settings.get("llm_effort"),
    }


def complete(
    system: str,
    user: str,
    max_tokens: int,
    settings: dict,
    on_progress: Callable[[int], None] | None = None,
) -> dict:
    """Ein Aufruf. Gibt {"text", "input_tokens", "output_tokens", "backend", "cost_usd"} zurück."""
    backend = settings.get("llm_backend", "api")
    if backend == "cli":
        return _complete_cli(system, user, settings)
    if backend == "openai":
        return _complete_chat(system, user, settings.get("openai_base_url", ""), settings.get("openai_keychain_service", ""), settings.get("openai_model", ""), "openai", "OpenAI")
    if backend == "qwen":
        base = str(settings.get("dashscope_host", "")).rstrip("/") + "/compatible-mode/v1"
        return _complete_chat(system, user, base, settings.get("dashscope_keychain_service", ""), settings.get("qwen_model", ""), "qwen", "Alibaba")
    return _complete_api(system, user, max_tokens, settings, on_progress)


def check(settings: dict) -> dict:
    """Kleiner echter Aufruf über den gewählten Weg: zeigt, ob Zugang und Modellname stimmen."""
    res = complete("Du antwortest immer nur mit dem einen Wort OK.", "Antworte mit OK.", 2000, settings)
    return {"ok": True, "backend": res["backend"], "antwort": res["text"].strip()[:40]}


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _complete_chat(system: str, user: str, base_url: str, service: str, model: str, backend: str, anbieter: str) -> dict:
    """Chat-Schnittstelle nach OpenAI-Muster; so sprechen OpenAI und Alibaba (Qwen)."""
    key = keychain.read(service)
    if not key:
        raise LLMError(f"Für {anbieter} ist noch kein Schlüssel hinterlegt. Unter Einstellungen, Zugänge eintragen.")
    if not base_url.startswith("https://") or not model:
        raise LLMError(f"Für {anbieter} fehlt die Adresse oder der Modellname.")
    body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=1200, context=_ssl_context()) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read() or b"{}")
            detail = (detail.get("error") or {}).get("message") or detail.get("message") or ""
        except ValueError:
            detail = ""
        if exc.code == 401:
            raise LLMError(f"{anbieter} lehnt den Schlüssel ab (401).") from exc
        raise LLMError(f"{anbieter} meldet Fehler {exc.code}: {str(detail)[:300]}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise LLMError(f"{anbieter} ist nicht erreichbar: {type(exc).__name__}") from exc
    choice = (data.get("choices") or [{}])[0]
    text = (choice.get("message") or {}).get("content") or ""
    if choice.get("finish_reason") == "length":
        raise LLMError("Die Antwort wurde am Token-Limit abgeschnitten. Kürzere Zieldauer wählen oder weniger Kontext laden.")
    if not text.strip():
        raise LLMError(f"{anbieter} hat eine leere Antwort geliefert (Modell {model}).")
    usage = data.get("usage") or {}
    return {"text": text, "input_tokens": usage.get("prompt_tokens", 0), "output_tokens": usage.get("completion_tokens", 0), "backend": backend, "cost_usd": 0.0}


def _complete_api(system, user, max_tokens, settings, on_progress) -> dict:
    key, source = get_api_key(settings.get("keychain_service", ""))
    if not key:
        raise LLMError(
            "Kein Anthropic-API-Schlüssel gefunden. Erwartet wird der Schlüsselbund-Eintrag "
            f"„{settings.get('keychain_service')}“. Unter Einstellungen, Zugänge eintragen oder einen anderen Weg wählen."
        )
    try:
        import anthropic
    except ImportError as exc:
        raise LLMError("Das Python-Paket anthropic fehlt.") from exc

    client = anthropic.Anthropic(api_key=key, timeout=1200.0, max_retries=2)
    parts: list[str] = []
    try:
        with client.messages.stream(
            model=settings.get("llm_model", "claude-opus-5-5"),
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            # Opus 5.5 denkt immer adaptiv; die Tiefe steuert output_config.effort.
            extra_body={"output_config": {"effort": settings.get("llm_effort", "medium")}},
        ) as stream:
            n = 0
            for chunk in stream.text_stream:
                parts.append(chunk)
                n += len(chunk)
                if on_progress:
                    on_progress(n)
            msg = stream.get_final_message()
    except anthropic.AuthenticationError as exc:
        raise LLMError(f"Der API-Schlüssel aus {source} wurde abgelehnt (401).") from exc
    except anthropic.APIStatusError as exc:
        raise LLMError(f"Anthropic-API meldet Fehler {exc.status_code}: {str(exc.message)[:300]}") from exc
    except anthropic.APIError as exc:
        raise LLMError(f"Anthropic-API nicht erreichbar: {type(exc).__name__}") from exc

    if msg.stop_reason == "max_tokens":
        raise LLMError("Die Antwort wurde am Token-Limit abgeschnitten. Kürzere Zieldauer wählen oder weniger Kontext laden.")
    tin, tout = msg.usage.input_tokens, msg.usage.output_tokens
    return {
        "text": "".join(parts),
        "input_tokens": tin,
        "output_tokens": tout,
        "backend": "api",
        "cost_usd": round(tin / 1e6 * config.PRICE_IN_PER_MTOK + tout / 1e6 * config.PRICE_OUT_PER_MTOK, 4),
    }


def _complete_cli(system, user, settings) -> dict:
    cli = claude_cli_path()
    if not cli:
        raise LLMError("Claude Code wurde auf diesem Mac nicht gefunden. Unter Einstellungen, Zugänge einen anderen Weg wählen.")
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    cmd = [
        cli, "-p",
        "--model", settings.get("llm_model", "claude-opus-5-5"),
        "--effort", settings.get("llm_effort", "medium"),
        "--output-format", "json",
        "--tools", "",
        # ohne diese drei Schalter lädt die CLI alle eingerichteten MCP-Server und Skills in den Prompt
        "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
        "--system-prompt", system,
    ]
    with tempfile.TemporaryDirectory(prefix="podcreator-cli-") as tmp:
        try:
            r = subprocess.run(cmd, input=user, capture_output=True, text=True, env=env, cwd=tmp, timeout=2400)
        except subprocess.TimeoutExpired as exc:
            raise LLMError("Die claude-CLI hat nach 40 Minuten nicht geantwortet.") from exc
    if r.returncode != 0 and not r.stdout.strip():
        raise LLMError(f"claude-CLI endete mit Fehler {r.returncode}: {r.stderr.strip()[:300]}")
    try:
        data = json.loads(r.stdout)
    except ValueError as exc:
        raise LLMError(f"Unerwartete Ausgabe der claude-CLI: {r.stdout.strip()[:200]}") from exc
    if isinstance(data, list):  # manche Versionen liefern eine Ereignisliste
        data = next((d for d in reversed(data) if isinstance(d, dict) and d.get("type") == "result"), {})
    if data.get("is_error") or "result" not in data:
        raise LLMError(f"claude-CLI meldet einen Fehler: {str(data.get('result') or data)[:300]}")
    usage = data.get("usage") or {}
    return {
        "text": data["result"],
        "input_tokens": usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0) + usage.get("cache_read_input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "backend": "cli",
        "cost_usd": 0.0,
    }


def parse_json(text: str) -> dict:
    """Holt das JSON-Objekt aus einer Modellantwort, auch wenn Text oder Code-Zäune drumherum stehen."""
    s = text.strip()
    a, b = s.find("{"), s.rfind("}")
    if a < 0 or b <= a:
        raise LLMError("Die Antwort enthält kein JSON-Objekt.")
    raw = s[a : b + 1]
    try:
        return json.loads(raw)
    except ValueError:
        import re

        fixed = re.sub(r",\s*([}\]])", r"\1", raw)
        try:
            return json.loads(fixed)
        except ValueError as exc:
            raise LLMError(f"Die Antwort ist kein gültiges JSON ({exc}).") from exc
