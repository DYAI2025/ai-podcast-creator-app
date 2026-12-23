"""Durchlauf ohne Netz und ohne Sprachmodell: Claude ist durch feste Antworten ersetzt, die Stimmen durch Testtöne.

Geprüft wird die eigene Logik: Einlesen, Belegprüfung, Schnitt, Archiv, API. Start: python -m pytest tests -q
"""
import json
import os
import tempfile
import time

os.environ["PODCREATOR_DATA"] = tempfile.mkdtemp(prefix="podcreator-test-")

from fastapi.testclient import TestClient  # noqa: E402

from podcreator import audio, config, llm, scriptgen  # noqa: E402
from podcreator.server import app  # noqa: E402

SOURCE = (
    "Der Bodensee ist der drittgrößte See Mitteleuropas. Er fasst rund 48 Kubikkilometer Wasser "
    "und versorgt etwa vier Millionen Menschen mit Trinkwasser. Die tiefste Stelle liegt bei 251 Metern. "
    "Seit den 1980er Jahren ist der Phosphorgehalt stark gesunken, was Fischer kritisieren, weil die Fänge zurückgehen."
)

BOARD = {
    "titel": "Der Bodensee: sauber, aber leer?",
    "kernfrage": "Ist ein sehr sauberer See ein guter See?",
    "beschreibung": "Warum der See so sauber ist und wer das beklagt.",
    "fakten": [
        {"id": "F1", "aussage": "Der Bodensee versorgt rund vier Millionen Menschen mit Trinkwasser.", "quelle": "K1",
         "zitat": "versorgt etwa vier Millionen Menschen mit Trinkwasser"},
        {"id": "F2", "aussage": "Die tiefste Stelle liegt bei 251 Metern.", "quelle": "K1",
         "zitat": "Die tiefste Stelle liegt bei 251 Metern"},
        {"id": "F3", "aussage": "Der See ist 900 Meter tief.", "quelle": "K1",
         "zitat": "Der See erreicht eine Tiefe von 900 Metern im Süden"},
    ],
    "offene_punkte": ["Wie stark die Fänge zurückgehen, steht nicht im Material."],
    "beats": [
        {"nr": 1, "titel": "Cold Open", "funktion": "cold_open", "ziel": "Neugier", "frage": "Zu sauber?", "spannung": 4, "fakten": ["F1", "F3"], "kniff": "Paradox"},
        {"nr": 2, "titel": "Auflösung", "funktion": "aufloesung", "ziel": "Einordnung", "frage": "Was bleibt offen?", "spannung": 2, "fakten": ["F2"], "kniff": "Fazit"},
    ],
}
TURNS = {"turns": [
    {"sprecher": "MARA", "text": "Stell dir vor, ein See ist so sauber, dass sich Leute darüber beschweren.", "regie": "Intrigued, playful.", "beat": 1, "fakten": []},
    {"sprecher": "JONAS", "text": "Moment, was?", "regie": "Surprised.", "beat": 1, "fakten": []},
    {"sprecher": "MARA", "text": "Der Bodensee versorgt rund vier Millionen Menschen mit Trinkwasser. [lacht] Und genau das ist der Punkt.", "regie": "Warm.", "beat": 1, "fakten": ["F1", "F3"]},
    {"sprecher": "JONAS", "text": "Okay. Und wie tief ist er?", "regie": "Curious.", "beat": 1, "fakten": []},
    {"sprecher": "MARA", "text": "An der tiefsten Stelle zweihunderteinundfünfzig Meter.", "regie": "Calm.", "beat": 2, "fakten": ["F2"]},
    {"sprecher": "JONAS", "text": "Was die Fänge angeht, gibt unser Material keine Zahl her. Das bleibt offen.", "regie": "Serious.", "beat": 2, "fakten": []},
    {"sprecher": "MARA", "text": "Danke fürs Zuhören. Bis zum nächsten Mal!", "regie": "Bright.", "beat": 2, "fakten": []},
]}


def fake_complete(system, user, max_tokens, settings, on_progress=None):
    payload = BOARD if "Storyboard für eine Podcast-Folge" in user else TURNS
    return {"text": "Hier das Ergebnis:\n```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```", "input_tokens": 100, "output_tokens": 200, "backend": "api", "cost_usd": 0.0}


def test_belegpruefung_streicht_erfundenes_zitat():
    facts = scriptgen.check_facts(BOARD["fakten"], [{"text": SOURCE}])
    assert [f["beleg"] for f in facts] == ["belegt", "belegt", "nicht_gefunden"]


def test_split_text_haelt_grenze_und_verliert_nichts():
    text = "Erster Satz mit einigen Wörtern. " * 30
    chunks = audio.split_text(text, 120)
    assert all(len(c) <= 120 for c in chunks)
    assert " ".join(chunks).split() == text.split()


def test_json_aus_antwort_mit_drumherum():
    assert llm.parse_json('Text davor {"a": [1, 2,], } danach') == {"a": [1, 2]}


def test_durchlauf_ueber_die_api(monkeypatch):
    monkeypatch.setattr(llm, "complete", fake_complete)
    config.save_settings({"tts_engine": "mock", "hosts": {"MARA": {"cloud_rate": 1.0}, "JONAS": {"cloud_voice": "xunanchuan"}}})
    c = TestClient(app, base_url="http://127.0.0.1:8765")

    r = c.post("/api/contexts/files", files=[("files", ("bodensee.txt", SOURCE.encode(), "text/plain")), ("files", ("bild.png", b"x", "image/png"))])
    body = r.json()
    assert len(body["added"]) == 1 and len(body["errors"]) == 1
    ctx_id = body["added"][0]["id"]

    job = c.post("/api/generate", json={"context_ids": [ctx_id], "topic": "Bodensee", "format": "kritisch", "minutes": 1}).json()
    assert c.post("/api/generate", json={"context_ids": [ctx_id], "format": "kritisch", "minutes": 1}).status_code == 409
    for _ in range(200):
        job = c.get(f"/api/jobs/{job['id']}").json()
        if job["status"] not in ("wartet", "laeuft"):
            break
        time.sleep(0.1)
    assert job["status"] == "fertig", job
    ep = c.get(f"/api/podcasts/{job['result']['episode_id']}").json()

    assert ep["pruefung"]["fakten_belegt"] == 2 and ep["pruefung"]["fakten_gestrichen"] == 1
    assert all("F3" not in t["fakten"] for t in ep["turns"]), "gestrichener Fakt darf im Skript nicht mehr referenziert sein"
    assert "[lacht]" not in ep["turns"][2]["text"]
    assert ep["audio"]["simuliert"] is True and ep["audio"]["dauer_s"] > 5
    starts = [t["start_s"] for t in ep["turns"]]
    assert starts == sorted(starts) and ep["turns"][-1]["ende_s"] <= ep["audio"]["dauer_s"] + 0.2

    mp3 = c.get(f"/api/podcasts/{ep['id']}/audio")
    assert mp3.status_code == 200 and len(mp3.content) > 10000
    part = c.get(f"/api/podcasts/{ep['id']}/audio", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100

    assert c.get("/api/podcasts").json()[0]["status"] == "entwurf"
    saved = c.post(f"/api/podcasts/{ep['id']}/save", json={"title": "Bodensee, neu betitelt"}).json()
    assert saved["status"] == "gespeichert"
    assert c.get(f"/api/podcasts/{ep['id']}/audio").headers["content-disposition"].count("Bodensee-neu-betitelt.mp3") == 1
    assert (config.PODCAST_DIR / ep["id"] / "skript.md").read_text("utf-8").count("GESTRICHEN") == 1
    assert not (config.PODCAST_DIR / ep["id"] / "_segments").exists()

    assert c.delete(f"/api/podcasts/{ep['id']}").json() == {"ok": True}
    assert c.get("/api/podcasts").json() == []


def test_fremde_herkunft_wird_abgewiesen():
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    assert c.get("/api/status", headers={"host": "evil.example"}).status_code == 403
    assert c.post("/api/contexts/text", json={"text": "x" * 50}, headers={"origin": "https://evil.example"}).status_code == 403


def test_jeder_startaufruf_der_oberflaeche_hat_eine_route():
    """Die Oberfläche lädt beim Start feste Adressen. Fehlt eine davon im Server, bleibt ein Teil der Seite leer."""
    import re

    js = (config.WEB_DIR / "app.js").read_text("utf-8")
    paths = sorted(set(re.findall(r"api\('(/api/[a-z/]+)'\)", js)))
    assert {"/api/status", "/api/formats", "/api/settings", "/api/voices", "/api/charaktere"} <= set(paths)
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    assert {p: c.get(p).status_code for p in paths} == {p: 200 for p in paths}
    assert [f["id"] for f in c.get("/api/formats").json()] == ["kritisch", "ausfuehrlich", "kontrovers"]
    v = c.get("/api/voices").json()
    assert ["longanlingxin", "Long An Lingxin, mehrsprachig"] in v["f"] and ["xunanchuan", "Xu Nanchuan, mehrsprachig"] in v["m"]


def test_pausen_und_redaktionsregeln():
    from podcreator import cloud_tts, prompts

    # Einwürfe sitzen dichter als normale Sprecherwechsel, neue Abschnitte bekommen Luft
    assert audio.gap_before("Das kostet viel.", "Echt jetzt?", False) < audio.gap_before("Das kostet viel.", "Und woher weißt du das so genau, Jonas?", False) < audio.gap_before("x", "Jetzt zu etwas ganz anderem, das mich überrascht hat.", True)
    assert cloud_tts.tempo_wert(0.2) == 0.75 and cloud_tts.tempo_wert("0.9") == 0.9 and cloud_tts.tempo_wert(None) == 1.0
    # Die Hosts reden nicht über Lücken im Material, und im Streitgespräch gibt niemand schnell recht
    p = prompts.script_prompt({"beats": [], "offene_punkte": ["Wer hat gemessen?"]}, [{"id": "F1", "aussage": "x"}], "kontrovers", 5, 700, True, True)
    assert "Niemand gibt schnell recht" in p and "nicht als Hinweis auf fehlendes Material" in p
    assert "das gibt unser Material nicht her" in prompts.SYSTEM and "kommen nicht vor" in prompts.SYSTEM


def test_zugaenge_schluessel_und_gpt_qwen(monkeypatch):
    """Schlüssel landen nur im Schlüsselbund (hier ersetzt), GPT und Qwen laufen über dieselbe Chat-Schnittstelle."""
    import io

    from podcreator import keychain

    bund: dict[str, str] = {}
    monkeypatch.setattr(keychain, "write", lambda service, secret: bund.__setitem__(service, secret) or True)
    monkeypatch.setattr(keychain, "exists", lambda service: service in bund)
    monkeypatch.setattr(keychain, "read", lambda service: bund.get(service))
    monkeypatch.setattr(llm, "claude_cli_path", lambda: None)
    config.save_settings({"tts_engine": "dashscope", "llm_backend": "openai"})
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    st = c.get("/api/status").json()
    assert st["einrichtung_noetig"] is True and st["llm"]["ready"] is False and st["llm"]["name"] == "GPT"
    assert c.post("/api/zugang/schluessel", json={"dienst": "unbekannt", "schluessel": "abcdefgh1234"}).status_code == 422
    assert c.post("/api/zugang/schluessel", json={"dienst": "openai", "schluessel": "sk-test-0123456789"}).json() == {"ok": True}
    assert c.post("/api/zugang/schluessel", json={"dienst": "qwen", "schluessel": "sk-test-qwen-0123456789"}).json() == {"ok": True}
    assert bund == {"podcast-terminal-openai": "sk-test-0123456789", "podcast-terminal-qwen": "sk-test-qwen-0123456789"}
    assert "sk-test" not in json.dumps(c.get("/api/settings").json()) + json.dumps(c.get("/api/status").json())
    st = c.get("/api/status").json()
    assert st["einrichtung_noetig"] is False and st["llm"]["keys"] == {"anthropic": False, "openai": True, "qwen": True}

    gesendet = []

    def fake_urlopen(req, timeout=0, context=None):
        gesendet.append((req.full_url, req.headers.get("Authorization"), json.loads(req.data)))
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 9, "completion_tokens": 1}}).encode())

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    r = c.post("/api/zugang/pruefen", json={"was": "skript"}).json()
    assert r["ok"] is True and "GPT" in r["text"]
    assert gesendet[-1][0] == "https://api.openai.com/v1/chat/completions" and gesendet[-1][1] == "Bearer sk-test-0123456789" and gesendet[-1][2]["model"] == "gpt-6.2-sol"
    config.save_settings({"llm_backend": "qwen"})
    assert c.post("/api/zugang/pruefen", json={"was": "skript"}).json()["ok"] is True
    assert gesendet[-1][0] == "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions" and gesendet[-1][1] == "Bearer sk-test-qwen-0123456789" and gesendet[-1][2]["model"] == "qwen-max"
    config.save_settings({"llm_backend": "api", "tts_engine": "mock"})


def test_schluessel_nur_mit_erlaubten_zeichen():
    from podcreator import keychain

    for schlecht in ("kurz", 'mit"anfuehrung-0123456789', "mit leerzeichen 0123456789", "zeile\numbruch-0123456789"):
        try:
            keychain.write("podcast-terminal-test", schlecht)
        except ValueError:
            continue
        raise AssertionError(f"angenommen: {schlecht!r}")


def test_lokale_stimmen_nur_auf_wunsch(monkeypatch, tmp_path):
    """Ohne Bausteine und Modell gibt es keine lokale Wahl; das Laden startet nur über den eigenen Aufruf."""
    from podcreator import lokal

    # Leerer Modell-Cache, damit bereits geladene lokale Stimmen auf dem Rechner das Ergebnis nicht ändern
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    z = c.get("/api/status").json()["lokal"]
    assert z["bereit"] is False and z["download_gb"] > 2
    monkeypatch.setattr(lokal, "zustand", lambda s: {"moeglich": False, "bausteine": False, "modell": False, "bereit": False, "download_gb": 3.4})
    assert c.post("/api/lokal/einrichten").status_code == 422
    monkeypatch.setattr(lokal, "zustand", lambda s: {"moeglich": True, "bausteine": False, "modell": False, "bereit": False, "download_gb": 3.4})
    schritte = []

    def fake(settings, say, progress, cancelled):
        progress("bausteine", 1.0); schritte.append("bausteine")
        progress("modell", 0.5); schritte.append("modell")
        say("Lokale Stimmen sind eingerichtet.")

    monkeypatch.setattr(lokal, "richte_ein", fake)
    job = c.post("/api/lokal/einrichten").json()
    for _ in range(100):
        job = c.get(f"/api/jobs/{job['id']}").json()
        if job["status"] not in ("wartet", "laeuft"):
            break
        time.sleep(0.05)
    assert job["status"] == "fertig" and schritte == ["bausteine", "modell"] and job["kind"] == "lokal"


def test_cloud_stimmen_mit_ersetztem_netz(monkeypatch):
    """Die Alibaba-Cloud ist hier durch eine Attrappe ersetzt: geprüft wird, was die App sendet und wie sie die Antwort verarbeitet."""
    import io
    import wave

    from podcreator import cloud_tts

    sent = []

    def wav_bytes(seconds):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes((b"\x00\x10" * int(24000 * seconds)))
        raw = bytearray(buf.getvalue())
        raw[40:44] = (0x7FFFFFFF).to_bytes(4, "little")  # wie bei Alibaba: Platzhalter-Länge im Kopf
        return bytes(raw)

    def fake_post(url, body, key):
        sent.append((url, body, key))
        return 200, {"output": {"audio": {"url": f"https://example.invalid/{len(body['input']['text'])}.wav"}}}

    def fake_get(url):
        return 200, wav_bytes(int(url.rsplit("/", 1)[1].split(".")[0]) * 0.068)

    monkeypatch.setattr(cloud_tts, "_post_json", fake_post)
    monkeypatch.setattr(cloud_tts, "_get_bytes", fake_get)
    monkeypatch.setattr(cloud_tts.keychain, "read", lambda service: "geheim")
    monkeypatch.setattr(llm, "complete", fake_complete)
    config.save_settings({"tts_engine": "dashscope", "hosts": {"MARA": {"cloud_rate": 0.9}, "JONAS": {"cloud_voice": "lenn"}}})  # Lenn läuft über ein anderes Modell ohne Regie
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    ctx_id = c.post("/api/contexts/text", json={"title": "See", "text": SOURCE}).json()["id"]
    job = c.post("/api/generate", json={"context_ids": [ctx_id], "format": "kritisch", "minutes": 1}).json()
    for _ in range(200):
        job = c.get(f"/api/jobs/{job['id']}").json()
        if job["status"] not in ("wartet", "laeuft"):
            break
        time.sleep(0.1)
    assert job["status"] == "fertig", job
    ep = c.get(f"/api/podcasts/{job['result']['episode_id']}").json()
    assert ep["audio"]["ort"] == "cloud" and ep["audio"]["simuliert"] is False
    assert ep["audio"]["sprecher"] == {"MARA": "longanlingxin", "JONAS": "lenn"} and ep["regie_sprache"] == "de"
    assert len(sent) == len(ep["turns"])
    assert all(key == "geheim" and url.startswith("https://dashscope-intl.aliyuncs.com/") for url, _, key in sent)
    texts = [(b["input"]["voice"], b["input"]["text"]) for _, b, _ in sent]
    assert len(texts) == len(set(texts)), "keine Zeile darf doppelt bezahlt werden"
    mara = [b for _, b, _ in sent if b["model"] == "qwen-audio-3.1-tts-flash"]
    lenn = [b for _, b, _ in sent if b["model"] == "qwen3-tts-flash"]
    assert mara and all(b["input"]["voice"] == "longanlingxin_v3.1" and b["input"]["language_hints"] == ["de"] and b["input"]["instruction"].startswith("Podcast-Moderatorin im Gespräch unter Freunden: frei gesprochen") and b["input"]["rate"] == 0.9 for b in mara)
    assert lenn and all("instruction" not in b["input"] and b["input"]["language_type"] == "German" for b in lenn)
    assert "geheim" not in (config.PODCAST_DIR / ep["id"] / "episode.json").read_text("utf-8")
    config.save_settings({"tts_engine": "mock", "hosts": {"MARA": {"cloud_rate": 1.0}, "JONAS": {"cloud_voice": "xunanchuan"}}})


LESETEXT = """# Der Bodensee

Der Bodensee ist der drittgrößte See Mitteleuropas. Er fasst rund 48 Kubikkilometer Wasser
und versorgt etwa vier Millionen Menschen mit Trinkwasser, z. B. in Stuttgart.

Offene Fragen
Wie stark die Fänge zurückgehen, sagt das **Material** nicht. Mehr dazu [hier](https://example.invalid/see).

- Tiefe: 251 Meter
- Fläche: 536 Quadratkilometer
"""


def test_gliederung_behaelt_den_wortlaut():
    from podcreator import vorlesen

    teile = vorlesen.gliedern(LESETEXT)
    assert [t["art"] for t in teile] == ["ueberschrift", "absatz", "ueberschrift", "absatz", "punkt", "punkt"]
    assert teile[1]["text"].startswith("Der Bodensee ist") and "Wasser und versorgt" in teile[1]["text"], "harte Umbrüche werden wieder ein Satz"
    assert teile[3]["text"] == "Wie stark die Fänge zurückgehen, sagt das Material nicht. Mehr dazu hier."
    assert [t["pause_vor"] for t in teile] == [0.3, 0.6, 0.8, 0.6, 0.8, 0.4]
    # jedes Wort des Textes kommt an, nur Formatierung und Link-Adresse fallen weg
    gesprochen = " ".join(t["text"] for t in teile).split()
    erwartet = [w.strip("#*-") for w in LESETEXT.replace("[hier](https://example.invalid/see)", "hier").split() if w.strip("#*-")]
    assert gesprochen == erwartet
    # "z. B." trennt keinen Satz
    assert all(not c.endswith("z.") for c in audio.split_text("Das ist z. B. so. " * 30, 60))


def test_vorlesen_ueber_die_api_mit_ersetzter_cloud(monkeypatch):
    import io
    import wave

    from podcreator import cloud_tts

    sent = []

    def fake_post(url, body, key):
        sent.append(body)
        return 200, {"output": {"audio": {"url": f"https://example.invalid/{len(body['input']['text'])}.wav"}}}

    def fake_get(url):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes(b"\x00\x10" * int(24000 * int(url.rsplit("/", 1)[1].split(".")[0]) * 0.068))
        return 200, buf.getvalue()

    monkeypatch.setattr(cloud_tts, "_post_json", fake_post)
    monkeypatch.setattr(cloud_tts, "_get_bytes", fake_get)
    monkeypatch.setattr(cloud_tts.keychain, "read", lambda service: "geheim")
    config.save_settings({"tts_engine": "dashscope"})
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    tempo_vorher = c.get("/api/settings").json()["words_per_minute_cloud"]

    assert c.post("/api/vorlesen", json={"text": "   "}).status_code == 422
    assert c.post("/api/vorlesen", json={"text": "Hallo.", "cloud_voice": "gibtsnicht"}).status_code == 422
    stil = "Ruhig und warm, wie ein Hörbuch am Abend."
    job = c.post("/api/vorlesen", json={"text": LESETEXT, "cloud_voice": "longanhuan", "cloud_rate": 0.9, "stil": stil}).json()
    assert job["result"]["episode_id"]
    for _ in range(200):
        job = c.get(f"/api/jobs/{job['id']}").json()
        if job["status"] not in ("wartet", "laeuft"):
            break
        time.sleep(0.1)
    assert job["status"] == "fertig", job
    ep = c.get(f"/api/podcasts/{job['result']['episode_id']}").json()
    assert ep["art"] == "vorlesen" and ep["titel"] == "Der Bodensee" and ep["summary"]["art"] == "vorlesen"
    assert ep["audio"]["sprecher"]["LESER"] == "longanhuan"
    assert all(b["input"]["voice"] == "longanhuan_v3.1" and b["input"]["instruction"] == stil and b["input"]["rate"] == 0.9 for b in sent)
    assert [b["input"]["text"] for b in sent] and sorted(b["input"]["text"] for b in sent) == sorted(t["text"] for t in ep["turns"])
    starts = [t["start_s"] for t in ep["turns"]]
    assert starts == sorted(starts) and starts[2] - ep["turns"][1]["ende_s"] >= 0.79, "Absatz bekommt seine Pause"
    d = config.PODCAST_DIR / ep["id"]
    assert (d / "text.txt").read_text("utf-8") == LESETEXT.strip()
    assert (d / "skript.md").read_text("utf-8").startswith("# Der Bodensee\n\n## Der Bodensee")
    # die Wahl gilt für die nächste Lesung, Sendungstempo bleibt unberührt
    s = c.get("/api/settings").json()
    assert s["vorlesen"] == {"cloud_voice": "longanhuan", "local_voice": "jonas", "cloud_rate": 0.9, "stil": stil}
    assert s["words_per_minute_cloud"] == tempo_vorher
    assert "geheim" not in (d / "episode.json").read_text("utf-8")
    c.delete(f"/api/podcasts/{ep['id']}")
    config.save_settings({"tts_engine": "mock"})


def test_vorlesen_mit_betonung_je_abschnitt(monkeypatch):
    import io
    import wave

    from podcreator import cloud_tts

    sent, asked = [], []

    def fake_llm(system, user, max_tokens, settings, on_progress=None):
        asked.append(user)
        n = user.count("\n[")  + (1 if user.startswith("[") else 0)
        regie = [{"nr": i, "anweisung": f"Ruhig, Abschnitt {i}."} for i in range(1, n + 1) if i != 2]  # einer fehlt absichtlich
        return {"text": json.dumps({"regie": regie}), "input_tokens": 10, "output_tokens": 10, "backend": "api", "cost_usd": 0.0}

    def fake_post(url, body, key):
        sent.append(body)
        return 200, {"output": {"audio": {"url": f"https://example.invalid/{len(body['input']['text'])}.wav"}}}

    def fake_get(url):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes(b"\x00\x10" * int(24000 * int(url.rsplit("/", 1)[1].split(".")[0]) * 0.068))
        return 200, buf.getvalue()

    monkeypatch.setattr(llm, "complete", fake_llm)
    monkeypatch.setattr(llm, "status", lambda s: {"ready": True, "name": "Test", "model": "test", "keys": {}})
    monkeypatch.setattr(cloud_tts, "_post_json", fake_post)
    monkeypatch.setattr(cloud_tts, "_get_bytes", fake_get)
    monkeypatch.setattr(cloud_tts.keychain, "read", lambda service: "geheim")
    config.save_settings({"tts_engine": "dashscope"})
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    stil = "W" * 200  # volle Länge: die Regie des Abschnitts darf trotzdem nicht abgeschnitten werden
    job = c.post("/api/vorlesen", json={"text": LESETEXT, "cloud_voice": "xunanchuan", "stil": stil, "betonung": True}).json()
    for _ in range(200):
        job = c.get(f"/api/jobs/{job['id']}").json()
        if job["status"] not in ("wartet", "laeuft"):
            break
        time.sleep(0.1)
    assert job["status"] == "fertig", job
    assert len(asked) == 1 and stil in asked[0]
    ep = c.get(f"/api/podcasts/{job['result']['episode_id']}").json()
    assert ep["turns"][0]["regie"] == "Ruhig, Abschnitt 1." and ep["turns"][1]["regie"] == ""
    assert [t["text"] for t in ep["turns"]] == [t["text"] for t in __import__("podcreator.vorlesen", fromlist=["x"]).gliedern(LESETEXT)], "Wortlaut unverändert"
    by_text = {b["input"]["text"]: b["input"]["instruction"] for b in sent}
    first = by_text[ep["turns"][0]["text"]]
    assert len(first) <= 200 and first.endswith("Ruhig, Abschnitt 1.")
    assert by_text[ep["turns"][1]["text"]] == stil
    c.delete(f"/api/podcasts/{ep['id']}")
    config.save_settings({"tts_engine": "mock", "vorlesen": {"stil": ""}})


def _sprech_wav(sekunden: float, sr: int = 44100, ton: float = 180.0, silben_hz: float = 3.0, pegel: float = 0.3) -> bytes:
    """Ersatz für eine Sprachaufnahme: Silben aus Tönen mit kurzen Pausen, als 44,1-kHz-Stereo-WAV."""
    import io
    import wave

    import numpy as np

    t = np.arange(int(sekunden * sr)) / sr
    silben = (np.sin(2 * np.pi * silben_hz * t) > -0.3).astype(np.float32)  # dreimal pro Sekunde kurz Stille
    a = pegel * np.sin(2 * np.pi * ton * t) * silben
    stereo = np.stack([a, a * 0.5], axis=1)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((stereo * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def test_stimmen_werkstatt_klonen_variante_loeschen(monkeypatch):
    from podcreator import cloud_tts, stimmen

    calls = []

    def fake_post(url, body, key):
        calls.append((url, body))
        inp = body["input"]
        if url.endswith("/tts/customization"):
            if inp["action"] == "create_voice":
                assert inp["audio"].startswith("data:audio/wav;base64,") and inp["target_model"] == "qwen-audio-3.1-tts-flash"
                assert inp["max_prompt_audio_length"] == 30.0 and inp["language_hints"] == ["de"], "ohne die Angabe wertet der Dienst nur 10 s aus"
                return 200, {"output": {"voice_id": f"qwen-audio-3.1-tts-flash-{inp['prefix']}-{len(calls)}"}}
            if inp["action"] == "query_voice":
                return 200, {"output": {"status": "OK"}}
            if inp["action"] == "delete_voice":
                return 200, {"output": {}}
        return 200, {"output": {"audio": {"url": "https://example.invalid/40.wav"}}}

    def fake_get(url):
        import io
        import wave
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes(b"\x00\x10" * 24000 * 3)
        return 200, buf.getvalue()

    monkeypatch.setattr(cloud_tts, "_post_json", fake_post)
    monkeypatch.setattr(cloud_tts, "_get_bytes", fake_get)
    monkeypatch.setattr(stimmen.keychain, "read", lambda service: "geheim")
    monkeypatch.setattr(stimmen.keychain, "exists", lambda service: True)
    import podcreator.server as srv
    monkeypatch.setattr(srv.keychain, "exists", lambda service: True)
    monkeypatch.setattr(cloud_tts.keychain, "read", lambda service: "geheim")
    monkeypatch.setattr(stimmen.time, "sleep", lambda s: None)
    c = TestClient(app, base_url="http://127.0.0.1:8765")

    def warte(job):
        for _ in range(200):
            job = c.get(f"/api/jobs/{job['id']}").json()
            if job["status"] not in ("wartet", "laeuft"):
                return job
            time.sleep(0.05)
        return job

    # Prüfen: falsches Format, zu kurz, bis 29 s bleibt die Aufnahme ganz, Stereo wird mono
    assert c.post("/api/stimmen/pruefen", files={"dateien": ("x.txt", b"123", "text/plain")}).status_code == 422
    kaputt = c.post("/api/stimmen/pruefen", files={"dateien": ("x.ogg", b"123", "audio/ogg")}).json()
    assert kaputt["probleme"] and not kaputt["marke"] and "lesen" in kaputt["quellen"][0]["hinweis"]
    kurz = c.post("/api/stimmen/pruefen", files={"dateien": ("kurz.wav", _sprech_wav(3), "audio/wav")}).json()
    assert kurz["probleme"] and "5" in kurz["probleme"][0]
    lang = c.post("/api/stimmen/pruefen", files={"dateien": ("lang.wav", _sprech_wav(26), "audio/wav")}).json()
    assert lang["probleme"] == [] and not lang["gekuerzt"] and lang["wortlaut_passt"] and lang["abtastrate"] == 44100 and lang["kanaele"] == 2 and 25.5 < lang["dauer_s"] < 26.5
    zulang = c.post("/api/stimmen/pruefen", files={"dateien": ("zulang.wav", _sprech_wav(45), "audio/wav")}).json()
    assert zulang["probleme"] == [] and zulang["gekuerzt"] and not zulang["wortlaut_passt"] and 15 < zulang["dauer_s"] <= 29.0
    assert c.get(f"/api/stimmen/eingang/{zulang['marke']}").status_code == 200 and c.get("/api/stimmen/eingang/zzz").status_code == 404

    # Klonen nur mit Einwilligung
    r = c.post("/api/stimmen/klonen", json={"marke": lang["marke"], "name": "Meine Stimme", "einwilligung": False})
    assert r.status_code == 422
    r = c.post("/api/stimmen/klonen", json={"marke": lang["marke"], "name": "Meine Stimme", "einwilligung": True, "wortlaut": "Hallo.", "geschlecht": "m"}).json()
    k = r["stimme"]["kennung"]
    assert warte(r["auftrag"])["status"] == "fertig"
    e = next(x for x in c.get("/api/stimmen").json()["eigene"] if x["kennung"] == k)
    assert e["cloud"] and e["lokal"] and 25.5 < e["dauer_s"] < 26.5, "bis 29 s bleibt die Aufnahme ganz"
    assert cloud_tts.stimme("eigen:" + k)["voice"].startswith("qwen-audio-3.1-tts-flash-meinestim")
    assert "geheim" not in (stimmen.pfad(k) / "stimme.json").read_text("utf-8")
    assert c.post("/api/stimmen/klonen", json={"marke": lang["marke"], "name": "Meine Stimme", "einwilligung": True}).status_code in (404, 422)

    # In Auswahllisten und als Vorlesestimme nutzbar
    eigene = c.get("/api/voices").json()["eigene"]
    assert {"key": "eigen:" + k, "label": "Meine Stimme", "cloud": True, "lokal": True, "geschlecht": "m"} in eigene, eigene
    assert c.post("/api/settings", json={"hosts": {"JONAS": {"cloud_voice": "eigen:" + k}}}).status_code == 200
    assert c.post("/api/settings", json={"hosts": {"JONAS": {"cloud_voice": "eigen:gibtsnicht"}}}).status_code == 422

    # Variante: tiefer, Tempo gleich
    v = c.post(f"/api/stimmen/{k}/variante", json={"halbtoene": -2, "klang": "dunkler"}).json()
    assert warte(v["auftrag"])["status"] == "fertig"
    vk = v["stimme"]["kennung"]
    assert v["stimme"]["name"] == "Meine Stimme, 2 Halbtöne tiefer, dunkler" and abs(v["stimme"]["dauer_s"] - e["dauer_s"]) < 0.3

    # Löschen: hier und in der Cloud, Einstellung fällt auf die Voreinstellung zurück
    assert c.delete(f"/api/stimmen/{k}").json()["ok"]
    assert any(b["input"].get("action") == "delete_voice" for _, b in calls)
    assert c.get("/api/settings").json()["hosts"]["JONAS"]["cloud_voice"] == config.DEFAULTS["hosts"]["JONAS"]["cloud_voice"]
    c.delete(f"/api/stimmen/{vk}")
    assert c.get("/api/stimmen").json()["eigene"] == []


def test_trennlinien_html_und_zitate_werden_nicht_gesprochen():
    from podcreator import render, vorlesen

    text = "Erster Absatz.¹\n\n---\n\nVers eins,<br>Vers zwei\n\n> Zitat eins\n> Zitat zwei\n\n* * *\nEnde."
    teile = vorlesen.gliedern(text)
    assert [t["text"] for t in teile] == ["Erster Absatz.", "Vers eins,", "Vers zwei", "Zitat eins", "Zitat zwei", "Ende."]
    assert [t["pause_vor"] for t in teile] == [0.3, 1.4, 0.4, 0.8, 0.4, 1.4]
    assert all(vorlesen.sprechbar(t["text"]) for t in teile) and not vorlesen.sprechbar("— — —")
    # Eine ältere Lesung, in der "---" noch als Abschnitt steht, lässt sich trotzdem vertonen
    from podcreator import library
    config.save_settings({"tts_engine": "mock"})
    ep = library.create_lesung("Alt", "Satz eins.\n\nSatz zwei.", {"cloud_voice": "xunanchuan", "local_voice": "jonas", "speaker": "ryan", "cloud_rate": 1.0, "persona_de": "", "persona": ""})
    ep["turns"].insert(1, {"sprecher": "LESER", "text": "---", "pause_vor": 0.8, "abschnitt": "absatz"})
    library.store(ep)
    fertig = render.render(ep["id"], config.load_settings(), lambda m: None, lambda *a, **k: None, lambda: False)
    assert fertig["audio"]["dauer_s"] > 1 and fertig["turns"][1].get("start_s") is None
    library.delete(ep["id"])


def test_klonprobe_aus_mehreren_aufnahmen(monkeypatch):
    """Mehrere Aufnahmen rein, ein Knopf: die App stellt eine Probe bis 29 s zusammen und klont sie."""
    from podcreator import cloud_tts, stimmen

    gesendet = []

    def fake_post(url, body, key):
        inp = body["input"]
        if inp["action"] == "create_voice":
            gesendet.append(inp)
            return 200, {"output": {"voice_id": "qwen-audio-3.1-tts-flash-mehrere-1"}}
        if inp["action"] == "query_voice":
            return 200, {"output": {"status": "OK"}}
        return 200, {"output": {}}

    monkeypatch.setattr(cloud_tts, "_post_json", fake_post)
    monkeypatch.setattr(stimmen.keychain, "read", lambda service: "geheim")
    import podcreator.server as srv
    monkeypatch.setattr(srv.keychain, "exists", lambda service: True)
    monkeypatch.setattr(stimmen.time, "sleep", lambda s: None)
    c = TestClient(app, base_url="http://127.0.0.1:8765")

    dateien = [
        ("dateien", ("ruhig.wav", _sprech_wav(40, ton=110, silben_hz=2.0, pegel=0.1), "audio/wav")),
        ("dateien", ("lebhaft.m4a.wav", _sprech_wav(30, ton=240, silben_hz=5.0, pegel=0.6), "audio/wav")),
        ("dateien", ("frage.wav", _sprech_wav(12, ton=170, silben_hz=3.5), "audio/wav")),
        ("dateien", ("zu-leise-abgetastet.wav", _sprech_wav(10, sr=8000), "audio/wav")),
    ]
    a = c.post("/api/stimmen/pruefen", files=dateien).json()
    assert a["probleme"] == [] and a["zusammengestellt"] and not a["wortlaut_passt"]
    assert 27 <= a["dauer_s"] <= 29.0, a["dauer_s"]
    genutzt = {q["name"]: q["genutzt_s"] for q in a["quellen"]}
    assert genutzt["ruhig.wav"] > 0 and genutzt["lebhaft.m4a.wav"] > 0 and genutzt["frage.wav"] > 0, genutzt
    assert genutzt["zu-leise-abgetastet.wav"] == 0 and "16.000" in a["quellen"][3]["hinweis"]

    # Die Probe ist auf gleiche Sprechlautstärke gebracht: leise und laute Aufnahme liegen nah beieinander
    import numpy as np
    probe, sr = audio.read_wav(stimmen.eingang_wav(a["marke"]))
    assert probe.size / sr <= 29.0 and float(np.max(np.abs(probe))) <= 0.9
    r = int(0.02 * sr)
    fenster = np.sqrt(np.mean(probe[: probe.size // r * r].reshape(-1, r) ** 2, axis=1))
    db = 20 * np.log10(fenster[fenster > fenster.max() * 0.1])
    assert np.percentile(db, 95) - np.percentile(db, 25) < 3, "Aufnahmen mit 0,1 und 0,6 Pegel (15,6 dB Abstand) sind angeglichen"

    r = c.post("/api/stimmen/klonen", json={"marke": a["marke"], "name": "Vielfalt", "einwilligung": True, "wortlaut": "passt nicht"}).json()
    job = r["auftrag"]
    for _ in range(200):
        job = c.get(f"/api/jobs/{job['id']}").json()
        if job["status"] not in ("wartet", "laeuft"):
            break
        time.sleep(0.05)
    assert job["status"] == "fertig"
    assert len(gesendet) == 1 and gesendet[0]["max_prompt_audio_length"] == 30.0
    e = r["stimme"]
    assert not e["lokal"] and e["herkunft"] == "Aus 3 Aufnahmen zusammengestellt", e
    c.delete(f"/api/stimmen/{e['kennung']}")


def test_klonprobe_waehlt_vielfalt_statt_anfang():
    """Steckt das Lebhafte am Ende einer langen, gleichförmigen Aufnahme, holt die Auswahl es trotzdem hinein."""
    import numpy as np

    from podcreator import klonprobe

    sr = 24000

    def ton(sek, hz, silben):
        t = np.arange(int(sek * sr)) / sr
        return (0.3 * np.sin(2 * np.pi * hz * t) * (np.sin(2 * np.pi * silben * t) > -0.3)).astype(np.float32)

    a = np.concatenate([ton(50, 110, 2.0), np.zeros(sr, dtype=np.float32), ton(10, 260, 5.0)])
    probe, bericht = klonprobe.zusammenstellen([("lang.wav", a)], sr)
    assert probe.size / sr <= klonprobe.ZIEL_S and not bericht["unveraendert"]
    # Anteil hoher Töne in der Probe: der lebhafte Teil (260 Hz) muss vorkommen
    spek = np.abs(np.fft.rfft(probe))
    f = np.fft.rfftfreq(probe.size, 1 / sr)
    hoch = spek[(f > 240) & (f < 280)].sum() / spek[(f > 90) & (f < 280)].sum()
    assert hoch > 0.15, hoch
    # Die lange Aufnahme zerfällt in viele Abschnitte, aus denen gewählt wird
    assert len(klonprobe.sprechstellen(a, sr)) > 5


def test_regie_betonung_nur_wenn_das_wort_im_text_steht():
    from podcreator import regie

    text = "Das hat er nie gesagt. Wirklich nie."
    assert regie.betonung_pruefen("Ruhig, verschmitzt, Betonung auf «nie».", text) == "Ruhig, verschmitzt, Betonung auf «nie»."
    assert regie.betonung_pruefen("Betonung auf „nie“, ruhig.", text) == "Betonung auf «nie», ruhig."
    assert regie.betonung_pruefen("Ruhig, Betonung auf «immer», langsamer.", text) == "Ruhig, langsamer."
    assert regie.betonung_pruefen("Ruhig, Betonung auf «ni».", text) == "Ruhig.", "nur ganze Wörter"
    assert regie.betonung_pruefen("Betonung auf «immer».", text) == ""
    assert regie.betonung_pruefen("", text) == ""
    lang = "Nachdenklich, etwas langsamer, lässt den letzten Satz wirken, Betonung auf «nie», zum Schluss leiser werdend und fast flüsternd"
    k = regie.kuerzen(lang, 60)
    assert len(k) <= 60 and k.endswith(".") and not k.endswith(" .")
    # Skripttext: die Regie bleibt außerhalb des Textes, eine erfundene Betonung fällt weg
    turns = scriptgen.clean_turns([
        {"sprecher": "MARA", "text": "Der See ist zu sauber.", "regie": "Verschmitzt, Betonung auf «sauber».", "beat": 1},
        {"sprecher": "JONAS", "text": "Echt jetzt?", "regie": "Ungläubig, Betonung auf «Fische».", "beat": 1},
    ], set())
    assert [t["text"] for t in turns] == ["Der See ist zu sauber.", "Echt jetzt?"]
    assert turns[0]["regie"] == "Verschmitzt, Betonung auf «sauber»." and turns[1]["regie"] == "Ungläubig."


def test_regieanweisung_und_sprechgerechtes_schreiben_im_auftrag():
    from podcreator import prompts, vorlesen

    p = prompts.script_prompt({"beats": []}, [{"id": "F1", "aussage": "x"}], "ausfuehrlich", 5, 700, True, True)
    assert "Betonung auf «Wort»" in p and "Anweisungsfeld" in p
    assert "das Wort, auf das es ankommt, steht am Ende" in p and "Sprechfluss statt Stakkato" in p
    assert "Keine Regieanweisungen im Text" in p, "die Regie geht ins Anweisungsfeld, nicht in den gesprochenen Text"
    assert "Betonung auf «Wort»" in vorlesen.REGIE_SYSTEM and "Du änderst den Text nicht" in vorlesen.REGIE_SYSTEM


def test_betonung_gilt_nur_fuer_das_stueck_mit_dem_wort(monkeypatch):
    """Ein langer Abschnitt wird für die Synthese geteilt: „Betonung auf «Wort»“ geht nur an das Stück, in dem das Wort steht."""
    import numpy as np

    from podcreator import library, render, tts

    gesendet = []

    class Attrappe:
        parallel, load_s = 1, 0.0

        def close(self):
            pass

    def fake_synth(worker, text, speaker, instruct, language, out, ersatz=()):
        gesendet.append((text, instruct))
        audio.write_wav(out, np.full(int(24000 * 0.068 * len(text)), 0.1, dtype=np.float32), 24000)
        return {"ok": True, "audio_s": 0.068 * len(text), "proc_s": 0.0}

    monkeypatch.setattr(tts, "get_worker", lambda s: Attrappe())
    monkeypatch.setattr(render, "synth_line", fake_synth)
    teil1 = "Der Bodensee ist ein großer See im Süden. " * 8  # über 300 Zeichen: wird geteilt
    teil2 = "Und am Ende steht ein Wort, auf das es ankommt: Phosphor."
    vorleser = {"name": "Vorleser", "cloud_voice": "xunanchuan", "local_voice": "jonas", "speaker": "ryan", "cloud_rate": 1.0, "persona_de": "Ruhig vorlesen.", "persona": "", "stil": ""}
    ep = library.create_lesung("Test", teil1 + teil2, vorleser)
    ep["turns"][0]["regie"] = "Sachlich, Betonung auf «Phosphor»."
    ep["regie_sprache"] = "de"
    library.store(ep)
    settings = {**config.load_settings(), "tts_engine": "dashscope"}
    render.render(ep["id"], settings, lambda m: None, lambda *a: None, lambda: False)
    assert len(gesendet) == 2, gesendet
    (t1, i1), (t2, i2) = gesendet
    assert "Phosphor" not in t1 and i1 == "Ruhig vorlesen. Sachlich."
    assert "Phosphor" in t2 and i2 == "Ruhig vorlesen. Sachlich, Betonung auf «Phosphor»."
    assert "".join(t for t, _ in gesendet).replace(" ", "") == (teil1 + teil2).replace(" ", ""), "Wortlaut unverändert"
    library.delete(ep["id"])


def test_regie_ohne_geraeusche():
    from podcreator import regie

    assert regie.fuer_stimme("Stutzt hörbar, ungläubig, Betonung auf «schlecht».", "Moment. Weniger ist schlecht?") == "Ungläubig, Betonung auf «schlecht»."
    assert regie.fuer_stimme("Locker, mit hörbarem Lächeln, kurz.", "Tschüss, bis bald.") == "Locker, kurz."
    assert regie.fuer_stimme("Lacht kurz auf; seufzt.", "Na gut.") == ""
    assert regie.fuer_stimme("Ruhig, ein bisschen verschmitzt, Betonung auf «nie».", "Das hat er nie gesagt.") == "Ruhig, ein bisschen verschmitzt, Betonung auf «nie»."


def test_ausreisser_wird_mit_anderer_anweisung_neu_gesprochen(tmp_path):
    """Gemessen am 20.12.2026: eine Zeile von drei Sekunden lief mit „Stutzt hörbar“ 118 Sekunden. Dann zählt der Ersatz."""
    import numpy as np

    from podcreator import render

    class Stimme:
        def __init__(self, laengen):
            self.laengen, self.gehoert = laengen, []

        def synth(self, text, speaker, instruct, language, out):
            self.gehoert.append(instruct)
            dauer = self.laengen.get(instruct, 2.0)
            audio.write_wav(out, np.full(int(24000 * dauer), 0.1, dtype=np.float32), 24000)
            return {"ok": True, "audio_s": dauer, "proc_s": 0.0}

    text, out = "Moment. Weniger ist schlecht?", str(tmp_path / "z.wav")
    w = Stimme({"Grund. Regie.": 118.0, "Grund.": 2.1})
    res = render.synth_line(w, text, "x", "Grund. Regie.", "German", out, ("Grund.", ""))
    assert w.gehoert == ["Grund. Regie.", "Grund. Regie.", "Grund."] and res["audio_s"] == 2.1
    assert abs(audio.read_wav(out)[0].size / 24000 - 2.1) < 0.01 and sorted(p.name for p in tmp_path.iterdir()) == ["z.wav"]
    # alle Versuche unplausibel: der mit der passendsten Länge bleibt, kein Rest im Ordner
    w = Stimme({"Grund. Regie.": 118.0, "Grund.": 80.0, "": 30.0})
    res = render.synth_line(w, text, "x", "Grund. Regie.", "German", out, ("Grund.", ""))
    assert len(w.gehoert) == 4 and res["audio_s"] == 30.0 and sorted(p.name for p in tmp_path.iterdir()) == ["z.wav"]
    # plausibel beim ersten Mal: genau ein Aufruf, keine Mehrkosten
    w = Stimme({"Grund. Regie.": 2.0})
    render.synth_line(w, text, "x", "Grund. Regie.", "German", out, ("Grund.", ""))
    assert w.gehoert == ["Grund. Regie."]


def test_tags_nur_nach_schema_und_mit_gleichem_wortlaut():
    """Tags laut Alibaba-Doku (Qwen-Audio 3.x): nur bekannte, der Wortlaut ohne Tags bleibt Zeichen für Zeichen gleich."""
    from podcreator import regie

    text = "Moment. Weniger ist schlecht?"
    assert regie.tags_pruefen("[amazed]Moment. Weniger ist schlecht?", text) == "[amazed]Moment. Weniger ist schlecht?"
    assert regie.tags_pruefen("[amazed] Moment. [laughing] Weniger ist schlecht?", text) == "[amazed] Moment. [laughing] Weniger ist schlecht?"
    assert regie.tags_pruefen("[shouting]Moment. Weniger ist schlecht?", text) == "", "nicht in unserer Liste"
    assert regie.tags_pruefen("[erstaunt]Moment. Weniger ist schlecht?", text) == "", "erfundener Tag"
    assert regie.tags_pruefen("[amazed]Moment. Weniger ist richtig schlecht?", text) == "", "Wortlaut geändert"
    assert regie.tags_pruefen("Moment. Weniger ist schlecht? [laughing]", text) == "", "Geräusch am Ende fällt weg, dann bleibt kein Tag"
    assert regie.tags_pruefen("[serious]Moment. [sighing]Weniger ist schlecht? [laughing]", text) == "[serious]Moment. [sighing]Weniger ist schlecht?"
    assert regie.tags_pruefen("[serious]Moment. [sighing]Weniger ist schlecht?", text, geraeusche=False) == "[serious]Moment. Weniger ist schlecht?"
    assert regie.tags_pruefen("[sighing]Moment. [gasp]Weniger ist schlecht?", text) == "[sighing]Moment. Weniger ist schlecht?", "höchstens ein Geräusch"
    assert regie.tags_pruefen("[serious][sad]Moment. Weniger ist schlecht?", text) == "[serious]Moment. Weniger ist schlecht?"
    assert regie.tags_pruefen("", text) == "" and regie.tags_pruefen(text, text) == ""
    assert regie.tags_fortfuehren(["[serious]A. B.", "C. [curious]D.", "E."]) == ["[serious]A. B.", "[serious]C. [curious]D.", "[curious]E."]


def test_drehbuch_tags_werden_geprueft_und_geraeusche_begrenzt():
    from podcreator import scriptgen

    roh = [
        {"sprecher": "MARA", "text": "Das hat er wirklich gesagt. Ich konnte es nicht glauben.", "stimme": "Das hat er wirklich gesagt. [giggles]Ich konnte es nicht glauben."},
        {"sprecher": "JONAS", "text": "Ernsthaft?", "stimme": "[amazed]Ernsthaft?"},
        {"sprecher": "MARA", "text": "Ja. Ganz ernsthaft.", "stimme": "[laughing]Ja. Ganz ernsthaft."},  # zweites Geräusch: zu viel bei vier Beiträgen
        {"sprecher": "JONAS", "text": "Dann weiter.", "stimme": "[serious]Dann geht es weiter."},  # Wortlaut weicht ab
    ]
    turns = scriptgen.clean_turns(roh, set())
    assert [t["stimme"] for t in turns] == [
        "Das hat er wirklich gesagt. [giggles]Ich konnte es nicht glauben.",
        "[amazed]Ernsthaft?",
        "",  # das Lachen fällt weg, weil das eine Geräusch schon vergeben ist
        "",
    ]


def test_tags_gehen_nur_an_stimmen_die_sie_kennen(monkeypatch):
    """Lerche (qwen-audio-3.1) bekommt den Text mit Tags, Lenn (qwen3-tts-flash) nie. Beim Teilen wandert der Steuer-Tag mit."""
    import numpy as np

    from podcreator import library, render, tts

    gesendet = []

    class Attrappe:
        parallel, load_s = 1, 0.0

        def close(self):
            pass

    def fake_synth(worker, text, speaker, instruct, language, out, ersatz=()):
        gesendet.append((speaker, text, ersatz))
        audio.write_wav(out, np.full(int(24000 * 0.068 * len(text)), 0.1, dtype=np.float32), 24000)
        return {"ok": True, "audio_s": 0.068 * len(text), "proc_s": 0.0}

    monkeypatch.setattr(tts, "get_worker", lambda s: Attrappe())
    monkeypatch.setattr(render, "synth_line", fake_synth)
    teil1 = "Der Bodensee ist ein großer See im Süden. " * 8  # über 300 Zeichen: wird geteilt
    teil2 = "Und am Ende steht ein Wort, auf das es ankommt: Phosphor."
    settings = {**config.load_settings(), "tts_engine": "dashscope"}
    for stimme in ("lerche", "lenn"):
        gesendet.clear()
        vorleser = {"name": "Vorleser", "cloud_voice": stimme, "local_voice": "jonas", "speaker": "ryan", "cloud_rate": 1.0, "persona_de": "Ruhig vorlesen.", "persona": "", "stil": ""}
        ep = library.create_lesung("Test", teil1 + teil2, vorleser)
        ep["turns"][0]["stimme"] = "[serious]" + ep["turns"][0]["text"]
        ep["regie_sprache"] = "de"
        library.store(ep)
        render.render(ep["id"], settings, lambda m: None, lambda *a: None, lambda: False)
        texte = [t for _, t, _ in gesendet]
        assert len(texte) == 2, texte
        if stimme == "lerche":
            assert texte[0].startswith("[serious]") and texte[1].startswith("[serious]"), "Steuer-Tag gilt auch im zweiten Stück"
            assert gesendet[0][2][0][0] == texte[0][len("[serious]"):], "erster Ersatz: derselbe Text ohne Tags"
        else:
            assert not any("[" in t for t in texte)
        from podcreator import regie

        assert "".join(regie.ohne_tags(t) for t in texte).replace(" ", "") == (teil1 + teil2).replace(" ", ""), "Wortlaut unverändert"
        library.delete(ep["id"])
    # Tags, deren Wortlaut nicht mehr zum Text passt (Text später geändert), werden nicht gesendet
    gesendet.clear()
    vorleser = {"name": "Vorleser", "cloud_voice": "lerche", "local_voice": "jonas", "speaker": "ryan", "cloud_rate": 1.0, "persona_de": "", "persona": "", "stil": ""}
    ep = library.create_lesung("Test", "Ein kurzer Satz.", vorleser)
    ep["turns"][0]["stimme"] = "[sad]Ein anderer Satz."
    library.store(ep)
    render.render(ep["id"], settings, lambda m: None, lambda *a: None, lambda: False)
    assert [t for _, t, _ in gesendet] == ["Ein kurzer Satz."]
    library.delete(ep["id"])


def test_ausreisser_mit_tags_faellt_auf_den_text_ohne_tags_zurueck(tmp_path):
    import numpy as np

    from podcreator import render

    class Stimme:
        def __init__(self, laengen):
            self.laengen, self.gehoert = laengen, []

        def synth(self, text, speaker, instruct, language, out):
            self.gehoert.append(text)
            dauer = self.laengen.get(text, 2.0)
            audio.write_wav(out, np.full(int(24000 * dauer), 0.1, dtype=np.float32), 24000)
            return {"ok": True, "audio_s": dauer, "proc_s": 0.0}

    sauber, getaggt, out = "Moment. Weniger ist schlecht?", "[amazed]Moment. [laughing]Weniger ist schlecht?", str(tmp_path / "z.wav")
    w = Stimme({getaggt: 118.0, sauber: 2.1})
    res = render.synth_line(w, getaggt, "x", "Grund. Regie.", "German", out, ((sauber, "Grund. Regie."), (sauber, "Grund."), (sauber, "")))
    assert w.gehoert == [getaggt, getaggt, sauber] and res["audio_s"] == 2.1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["z.wav"]
    # ein Lachen verlängert die Zeile: drei Sekunden mit Tags sind noch plausibel, kein Neusprechen
    w = Stimme({getaggt: 3.4})
    render.synth_line(w, getaggt, "x", "Grund. Regie.", "German", out, ((sauber, "Grund. Regie."),))
    assert w.gehoert == [getaggt]


def test_vorlesen_setzt_nur_einen_ton_tag_vorn(monkeypatch):
    from podcreator import scriptgen, vorlesen

    turns = [{"text": t} for t in ("Erster Abschnitt.", "Zweiter Abschnitt.", "Dritter Abschnitt.", "Vierter Abschnitt.", "Fünfter Abschnitt.")]
    antwort = {"regie": [
        {"nr": 1, "anweisung": "Ruhig.", "ton": "serious"},
        {"nr": 2, "anweisung": "Leise.", "ton": "[whispers]"},
        {"nr": 3, "anweisung": "Laut.", "ton": "shouting"},  # nicht in der Liste
        {"nr": 4, "anweisung": "Heiter.", "ton": "laughing"},  # Geräusch: setzt das Vorlesen nie
        {"nr": 5, "anweisung": "Normal."},
    ]}
    monkeypatch.setattr(scriptgen, "_ask_json", lambda *a, **k: (antwort, {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.0}))
    monkeypatch.setattr(llm, "status", lambda s: {"ready": True})
    vorher = [t["text"] for t in turns]
    vorlesen.plane_betonung(turns, "", {}, lambda m: None, lambda f: None, lambda: False)
    assert [t["stimme"] for t in turns] == ["[serious]Erster Abschnitt.", "[whispers]Zweiter Abschnitt.", "", "", ""]
    assert [t["text"] for t in turns] == vorher, "Wortlaut unverändert"
    assert "ton" in vorlesen.REGIE_SYSTEM and "[" not in vorlesen.REGIE_SYSTEM


def test_feinschnitt_einer_lesung_tags_und_regie_von_hand(monkeypatch):
    """Vorschlag ohne Vertonung, dann Tags und Regie je Abschnitt von Hand, dann vertonen. Der Wortlaut bleibt gesperrt."""
    import io
    import wave

    from podcreator import cloud_tts, vorlesen

    sent = []

    def fake_llm(system, user, max_tokens, settings, on_progress=None):
        n = user.count("\n[") + (1 if user.startswith("[") else 0)
        regie = [{"nr": i, "anweisung": f"Ruhig, Abschnitt {i}.", "ton": "serious" if i == 2 else ""} for i in range(1, n + 1)]
        return {"text": json.dumps({"regie": regie}), "input_tokens": 10, "output_tokens": 10, "backend": "api", "cost_usd": 0.0}

    def fake_post(url, body, key):
        sent.append(body)
        return 200, {"output": {"audio": {"url": f"https://example.invalid/{len(body['input']['text'])}.wav"}}}

    def fake_get(url):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes(b"\x00\x10" * int(24000 * int(url.rsplit("/", 1)[1].split(".")[0]) * 0.068))
        return 200, buf.getvalue()

    monkeypatch.setattr(llm, "complete", fake_llm)
    monkeypatch.setattr(llm, "status", lambda s: {"ready": True, "name": "Test", "model": "test", "keys": {}})
    monkeypatch.setattr(cloud_tts, "_post_json", fake_post)
    monkeypatch.setattr(cloud_tts, "_get_bytes", fake_get)
    monkeypatch.setattr(cloud_tts.keychain, "read", lambda service: "geheim")
    config.save_settings({"tts_engine": "dashscope"})
    c = TestClient(app, base_url="http://127.0.0.1:8765")

    def warte(job):
        for _ in range(200):
            job = c.get(f"/api/jobs/{job['id']}").json()
            if job["status"] not in ("wartet", "laeuft"):
                return job
            time.sleep(0.1)
        return job

    assert c.post("/api/vorlesen", json={"text": LESETEXT, "cloud_voice": "lenn", "feinschnitt": True}).status_code == 422, "Lenn kennt keine Tags"
    job = warte(c.post("/api/vorlesen", json={"text": LESETEXT, "cloud_voice": "lerche", "feinschnitt": True}).json())
    assert job["status"] == "fertig", job
    assert job["params"]["nur_planen"] is True, "die Oberfläche erkennt daran den Vorschlag"
    assert sent == [], "der Vorschlag kostet keine Vertonung"
    ep = c.get(f"/api/podcasts/{job['result']['episode_id']}").json()
    assert not ep.get("audio") and ep["turns"][1]["stimme"] == "[serious]" + ep["turns"][1]["text"] and ep["turns"][0]["regie"] == "Ruhig, Abschnitt 1."
    texte = [t["text"] for t in ep["turns"]]
    assert texte == [t["text"] for t in vorlesen.gliedern(LESETEXT)]

    eingabe = [{"regie": t["regie"], "stimme": t["stimme"]} for t in ep["turns"]]
    satz = texte[1]
    mitte = satz.index(". ") + 2
    eingabe[1] = {"regie": "Staunend, Betonung auf «Trinkwasser».", "stimme": f"[amazed]{satz[:mitte]}[laughing]{satz[mitte:]}"}
    falsch = [dict(x) for x in eingabe]
    falsch[2] = {"regie": "", "stimme": "[sad]" + texte[2] + " Und noch ein Satz."}
    r = c.put(f"/api/podcasts/{ep['id']}/abschnitte", json={"abschnitte": falsch})
    assert r.status_code == 422 and "Abschnitt 3" in r.json()["detail"] and "Wortlaut" in r.json()["detail"]
    falsch[2] = {"regie": "", "stimme": "[dracula]" + texte[2]}  # im Schema heißt der Tag [like dracula]
    r = c.put(f"/api/podcasts/{ep['id']}/abschnitte", json={"abschnitte": falsch})
    assert r.status_code == 422 and "[dracula]" in r.json()["detail"]
    eingabe[2] = {"regie": "", "stimme": "[shouting]" + texte[2]}  # von Hand geht die ganze Liste von Alibaba
    assert c.get(f"/api/podcasts/{ep['id']}").json()["turns"][1]["stimme"] == "[serious]" + satz, "bei Fehlern wird nichts übernommen"
    assert c.put(f"/api/podcasts/{ep['id']}/abschnitte", json={"abschnitte": eingabe[:2]}).status_code == 422

    r = c.put(f"/api/podcasts/{ep['id']}/abschnitte", json={"abschnitte": eingabe})
    assert r.status_code == 200, r.text
    gespeichert = c.get(f"/api/podcasts/{ep['id']}").json()
    assert [t["text"] for t in gespeichert["turns"]] == texte, "Wortlaut unverändert"
    assert gespeichert["turns"][1]["stimme"] == eingabe[1]["stimme"] and gespeichert["turns"][1]["regie"] == "Staunend, Betonung auf «Trinkwasser»."

    job = warte(c.post(f"/api/podcasts/{ep['id']}/render").json())
    assert job["status"] == "fertig", job
    by_text = {b["input"]["text"]: b["input"].get("instruction", "") for b in sent}
    assert eingabe[1]["stimme"] in by_text and by_text[eingabe[1]["stimme"]].endswith("Staunend, Betonung auf «Trinkwasser».")
    assert "[shouting]" + texte[2] in by_text, "der von Hand gesetzte Tag geht an die Stimme"
    assert c.get(f"/api/podcasts/{ep['id']}").json()["audio"]
    c.delete(f"/api/podcasts/{ep['id']}")
    config.save_settings({"tts_engine": "mock", "vorlesen": {"stil": "", "cloud_voice": "xunanchuan"}})


def test_alle_tags_von_hand_die_automatik_bleibt_bei_der_ruhigen_auswahl(tmp_path):
    """Von Hand (Feinschnitt) geht die ganze Liste von Alibaba, 23 Ton-Tags und 7 Geräusche. Was die App von selbst setzt,
    bleibt bei der ruhigen Auswahl. Wortlaut-Prüfung und Ausreißer-Schutz gelten für alle."""
    import numpy as np

    from podcreator import prompts, regie, render, vorlesen

    assert len(regie.TAGS_STEUERUNG_ALLE) == 23 and len(set(regie.TAGS_STEUERUNG_ALLE)) == 23
    assert len(regie.TAGS_GERAEUSCH_ALLE) == 7 and len(set(regie.TAGS_GERAEUSCH_ALLE)) == 7
    assert len(regie.TAGS_STEUERUNG) == 14 and set(regie.TAGS_STEUERUNG) < set(regie.TAGS_STEUERUNG_ALLE)
    assert len(regie.TAGS_GERAEUSCH) == 5 and set(regie.TAGS_GERAEUSCH) < set(regie.TAGS_GERAEUSCH_ALLE)
    nur_von_hand = sorted(set(regie.TAGS_STEUERUNG_ALLE + regie.TAGS_GERAEUSCH_ALLE) - set(regie.TAGS_STEUERUNG + regie.TAGS_GERAEUSCH))
    assert nur_von_hand == ["angry", "asmr", "cough", "crying", "deep and loud shouting", "like dracula", "panicked", "scornful", "shouting", "snorts", "trembling"]
    assert set(regie.TAG_NAMEN) == set(regie.TAGS_STEUERUNG_ALLE + regie.TAGS_GERAEUSCH_ALLE), "jeder Tag hat eine deutsche Bezeichnung"
    assert regie.TAG_NAMEN["reluctantly"] == "widerwillig" and regie.TAG_NAMEN["mischievously"] == "schelmisch"
    assert all(n.strip() and n != t for t, n in regie.TAG_NAMEN.items())

    text = "Moment. Weniger ist schlecht?"
    # von Hand: jeder Tag der Liste, im Wortlaut geprüft
    for tag in regie.TAGS_STEUERUNG_ALLE:
        fassung = f"[{tag}]{text}"
        assert regie.tags_fehler(fassung, text) == "", tag
        assert regie.tags_pruefen(fassung, text, alle=True) == fassung, tag
    for tag in regie.TAGS_GERAEUSCH_ALLE:
        fassung = f"Moment. [{tag}]Weniger ist schlecht?"
        assert regie.tags_fehler(fassung, text) == "", tag
        assert regie.tags_pruefen(fassung, text, alle=True) == fassung, tag
        assert regie.geraeusche_in(fassung) == 1, tag
    assert "Wortlaut" in regie.tags_fehler("[crying]Moment. Mehr ist schlecht?", text)
    assert regie.tags_pruefen("[crying]Moment. Mehr ist schlecht?", text, alle=True) == "", "auch mit neuen Tags bleibt der Wortlaut"
    assert "[dracula]" in regie.tags_fehler("[dracula]" + text, text) and "[Angry]" in regie.tags_fehler("[Angry]" + text, text)
    assert regie.tags_pruefen("[dracula]" + text, text, alle=True) == "", "fremde Tags fallen weiter weg"
    assert regie.tags_pruefen("Moment. Weniger ist schlecht? [cough]", text, alle=True) == "", "kein Geräusch am Ende"
    assert regie.tags_pruefen("[cough]Moment. [snorts]Weniger ist schlecht?", text, alle=True) == "[cough]Moment. Weniger ist schlecht?", "die Obergrenze zählt die neuen Geräusche mit"
    assert regie.tags_pruefen("[angry]Moment. [cough]Weniger ist schlecht?", text, alle=True, geraeusche=False) == "[angry]Moment. Weniger ist schlecht?"
    assert regie.tags_fortfuehren(["[panicked]Erster Teil.", "Zweiter Teil."]) == ["[panicked]Erster Teil.", "[panicked]Zweiter Teil."]

    # Automatik: nur die ruhige Auswahl, im Drehbuch wie beim Vorlesen
    assert regie.tags_pruefen("[shouting]" + text, text) == ""
    assert regie.tags_pruefen("[serious]Moment. [cough]Weniger ist schlecht?", text) == "[serious]Moment. Weniger ist schlecht?"
    for tag in nur_von_hand:
        assert f"[{tag}]" not in prompts.TAGS_DE and tag not in vorlesen.REGIE_SYSTEM, tag
    turns = [{"text": "Erster Abschnitt."}]
    uebernommen = vorlesen.abschnitte_uebernehmen(turns, [{"regie": "", "stimme": "[like dracula]Erster [snorts]Abschnitt."}])
    assert uebernommen["ok"] and turns[0]["stimme"] == "[like dracula]Erster [snorts]Abschnitt." and turns[0]["text"] == "Erster Abschnitt."

    # die Oberfläche bekommt die ganze Liste, die ruhige Auswahl und die Bezeichnungen
    tags = TestClient(app, base_url="http://127.0.0.1:8765").get("/api/voices").json()["tags"]
    assert tags["steuerung"] == list(regie.TAGS_STEUERUNG_ALLE) and tags["geraeusch"] == list(regie.TAGS_GERAEUSCH_ALLE)
    assert sorted(tags["automatik"]) == sorted(regie.TAGS_STEUERUNG + regie.TAGS_GERAEUSCH) and tags["namen"] == regie.TAG_NAMEN

    # Ausreißer-Schutz: läuft die Stimme mit einem neuen Tag weg, gilt am Ende der Text ohne Tags
    class Stimme:
        def __init__(self, laengen):
            self.laengen, self.gehoert = laengen, []

        def synth(self, text, speaker, instruct, language, out):
            self.gehoert.append(text)
            dauer = self.laengen.get(text, 2.0)
            audio.write_wav(out, np.full(int(24000 * dauer), 0.1, dtype=np.float32), 24000)
            return {"ok": True, "audio_s": dauer, "proc_s": 0.0}

    getaggt, out = "[deep and loud shouting]Moment. [snorts]Weniger ist schlecht?", str(tmp_path / "z.wav")
    assert render._erwartet(getaggt) == render._erwartet(text) + 1.2, "auch ein neues Geräusch verlängert die erwartete Dauer"
    w = Stimme({getaggt: 118.0, text: 2.1})
    res = render.synth_line(w, getaggt, "x", "Grund.", "German", out, ((text, "Grund."), (text, "")))
    assert w.gehoert == [getaggt, getaggt, text] and res["audio_s"] == 2.1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["z.wav"]


def test_tags_fehler_erklaert_den_grund():
    from podcreator import regie

    assert regie.tags_fehler("[serious]Ja.", "Ja.") == ""
    assert "[Serious]" in regie.tags_fehler("[Serious]Ja.", "Ja.")
    assert "Wortlaut" in regie.tags_fehler("[serious]Nein.", "Ja.")


def test_sprechfluss_wird_gemessen_und_im_auftrag_verlangt():
    """Gemessen am 22.12.2026 an einer gehörten Folge: Sätze im Mittel sechs Wörter lang, jeder mit Schlusston. Das klingt abgelesen."""
    from podcreator import prompts

    stakkato = [
        {"sprecher": "MARA", "text": "Stell dir vor, du trainierst ein winziges Sprachmodell. Also ein Programm. Gefüttert nur mit Gedichten. Dann bekommt es einen Namen. Du nennst es Tochter."},
        {"sprecher": "JONAS", "text": "Echt jetzt?"},
    ]
    bogen = [
        {"sprecher": "MARA", "text": "Stell dir vor, du trainierst ein winziges Sprachmodell, also ein Programm, das nur deine eigenen Gedichte kennt, und dann gibst du ihm einen Namen: Du nennst es deine Tochter."},
        {"sprecher": "JONAS", "text": "Echt jetzt?"},
    ]
    a, b = scriptgen.sprechfluss(stakkato), scriptgen.sprechfluss(bogen)
    assert a["abgehackt"] and not b["abgehackt"]
    assert a["laengste_kette"] >= 3 and b["laengste_kette"] <= 1
    assert a["anteil_kurz"] > 0.5 > b["anteil_kurz"]
    assert a["woerter_je_satz"] < 8 < b["woerter_je_satz"]
    # Einwürfe sind kein Stakkato: gemessen wird nur in Beiträgen, die etwas erklären
    nur_einwuerfe = scriptgen.sprechfluss([{"sprecher": "JONAS", "text": "Echt jetzt?"}, {"sprecher": "MARA", "text": "Ja. Wirklich."}])
    assert not nur_einwuerfe["abgehackt"] and nur_einwuerfe["saetze"] == 0
    p = prompts.script_prompt({"beats": []}, [{"id": "F1", "aussage": "x"}], "ausfuehrlich", 5, 700, True, True)
    assert "Sprechfluss statt Stakkato" in p and "Schlusston" in p and "Anlauf und Landung" in p
    assert "ein Gedanke pro Satz" not in p and "die meisten Sätze unter fünfzehn Wörtern" not in p


def test_regie_beschreibt_den_bogen_und_betont_hoechstens_einmal_je_beat():
    """Gemessen am 22.12.2026: 30 von 61 Beiträgen hatten ein betontes Wort, jede Zeile einen anderen Ton. Das klingt zufällig."""
    from podcreator import prompts, regie

    turns = [
        {"sprecher": "MARA", "text": "Das ist nie passiert.", "regie": "Ruhig, Betonung auf «nie».", "beat": 1},
        {"sprecher": "JONAS", "text": "Echt jetzt?", "regie": "Hakt ein, ungläubig.", "beat": 1},
        {"sprecher": "MARA", "text": "Sie haben es selbst gebaut.", "regie": "Steuert auf den Schluss zu, Betonung auf «selbst».", "beat": 1},
        {"sprecher": "JONAS", "text": "Und dann kam der Wächter.", "regie": "Betonung auf «Wächter».", "beat": 2},
    ]
    aus = regie.betonung_begrenzen(turns)
    assert [t["regie"] for t in aus] == ["Ruhig.", "Hakt ein, ungläubig.", "Steuert auf den Schluss zu, Betonung auf «selbst».", "Betonung auf «Wächter»."]
    assert turns[0]["regie"] == "Ruhig, Betonung auf «nie».", "die Eingabe bleibt unverändert"
    # im Drehbuch: die Grenze gilt schon beim Übernehmen der Antwort des Sprachmodells
    sauber = scriptgen.clean_turns(turns, set())
    assert sum("Betonung" in t["regie"] for t in sauber) == 2 and sauber[0]["regie"] == "Ruhig."
    p = prompts.script_prompt({"beats": []}, [{"id": "F1", "aussage": "x"}], "ausfuehrlich", 5, 700, True, True)
    assert "kennt weder den Beitrag davor" in p and "höchstens einmal pro Beat" in p
    assert "zwei gleiche Anweisungen hintereinander gibt es nicht" not in p, "der Ton wechselt nur, wenn im Gespräch etwas passiert"
    assert "frei gesprochen, nicht vorgelesen" in p


def test_grundhaltung_der_hosts_frei_gesprochen(monkeypatch, tmp_path):
    """Die alte Grundhaltung („ruhig … unaufgeregt“) ging mit jeder Zeile an die Stimme. Wer sie nie geändert hat, bekommt die neue."""
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    alt = {k: dict(v, persona_de=config.PERSONA_DE_ALT[k]) for k, v in config.DEFAULTS["hosts"].items()}
    alt["JONAS"]["persona_de"] = "Meine eigene Haltung."
    (tmp_path / "settings.json").write_text(json.dumps({"hosts": alt}), "utf-8")
    hosts = config.load_settings()["hosts"]
    assert hosts["MARA"]["persona_de"] == config.DEFAULTS["hosts"]["MARA"]["persona_de"]
    assert "nicht vorgelesen" in hosts["MARA"]["persona_de"] and "unaufgeregt" not in hosts["MARA"]["persona_de"]
    assert hosts["JONAS"]["persona_de"] == "Meine eigene Haltung.", "eine selbst gesetzte Haltung bleibt"


def test_lautheit_behaelt_die_dynamik_zwischen_den_beitraegen(monkeypatch):
    """Bisher kam jeder Beitrag auf dieselbe Lautheit: leise gemeinte Sätze wurden so laut wie nachdrückliche."""
    import numpy as np

    from podcreator import library, render, tts

    t = np.arange(24000 * 2) / 24000
    ton = lambda amp: (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    leise, laut = ton(0.05), ton(0.2)  # 12 dB Abstand
    bezug = audio.rms_db(np.concatenate([leise, laut]))
    abstand = audio.rms_db(audio.level_relativ(laut, bezug)) - audio.rms_db(audio.level_relativ(leise, bezug))
    assert 3.0 <= abstand <= 6.5, abstand  # die Hälfte des Abstands bleibt, begrenzt auf drei Dezibel nach oben und unten
    assert abs(audio.rms_db(audio.level(laut)) - audio.rms_db(audio.level(leise))) < 0.1, "der alte Weg macht alles gleich laut"
    assert abs(audio.rms_db(audio.level_relativ(laut, audio.rms_db(laut))) - (-21.0)) < 0.1, "ein Beitrag allein landet auf dem Zielpegel"

    # im Schnitt: zwei Abschnitte derselben Stimme, einer leise, einer laut gesprochen
    class Attrappe:
        parallel, load_s = 1, 0.0

        def close(self):
            pass

    def fake_synth(worker, text, speaker, instruct, language, out, ersatz=()):
        audio.write_wav(out, leise if "leise" in text else laut, 24000)
        return {"ok": True, "audio_s": 2.0, "proc_s": 0.0}

    fertig = {}

    def fake_mp3(wav, mp3, *a, **k):
        fertig["a"], fertig["sr"] = audio.read_wav(wav)
        open(mp3, "wb").close()

    monkeypatch.setattr(tts, "get_worker", lambda s: Attrappe())
    monkeypatch.setattr(render, "synth_line", fake_synth)
    monkeypatch.setattr(audio, "to_mp3", fake_mp3)
    vorleser = {"name": "Vorleser", "cloud_voice": "xunanchuan", "local_voice": "jonas", "speaker": "ryan", "cloud_rate": 1.0, "persona_de": "", "persona": "", "stil": ""}
    ep = library.create_lesung("Dynamik", "Das hier ist ganz leise gesagt.\n\nUnd das hier mit Nachdruck.", vorleser)
    ep = render.render(ep["id"], {**config.load_settings(), "tts_engine": "dashscope"}, lambda m: None, lambda *a: None, lambda: False)
    a, sr = fertig["a"], fertig["sr"]
    pegel = [audio.rms_db(a[int(x["start_s"] * sr) : int(x["ende_s"] * sr)]) for x in ep["turns"]]
    assert len(pegel) == 2 and 3.0 <= pegel[1] - pegel[0] <= 6.5, pegel
    library.delete(ep["id"])
# --- Charaktere: Bibliothek einzelner Figuren, zwei davon führen das Gespräch ---

FIGUR_EIGEN = {
    "titel": "Nüchtern am Zahlenwerk", "rufname": "Luca", "cloud_voice": "xunanchuan", "cloud_rate": 0.9,
    "wesen": "Glaubt erst, was sich nachrechnen lässt.", "antrieb": "Will wissen, was die Zahl wirklich misst.", "ziel": "prüfen",
    "regler": {"pruefschaerfe": 9, "humor": 0}, "antwort": "nachdenklich",
    "tonproben": ["Rechnen wir das einmal ganz langsam nach."], "klang": "Trocken und beiläufig, ohne Eile.",
}
FIGUREN_ANTWORT = {
    "begegnung": {"reibung": "Alex will verstehen, Kim will den Widerspruch zeigen.", "einig": "Beide trauen keiner glatten Erklärung.",
                  "wendung": "Kim räumt ein, dass sauberes Wasser ein Erfolg ist.", "offen": "Ob weniger Fisch der Preis dafür ist."},
    "turns": [
        {"sprecher": "A", "text": "Stell dir vor, ein See ist so sauber, dass sich Leute darüber beschweren.", "regie": "Setzt ruhig an, neugierig.", "beat": 1, "fakten": []},
        {"sprecher": "B", "text": "Ganz toll, wirklich, es hat nur niemand gemerkt, dass der See dabei leer wird.", "regie": "Trocken, beiläufig.", "beat": 1, "fakten": []},
        {"sprecher": "A", "text": "Der Bodensee versorgt rund vier Millionen Menschen mit Trinkwasser, und genau das ist der Punkt.", "regie": "Bestimmt.", "beat": 1, "fakten": ["F1"]},
        {"sprecher": "B", "text": "Und wie tief ist er?", "regie": "Hakt ein.", "beat": 1, "fakten": []},
        {"sprecher": "A", "text": "An der tiefsten Stelle zweihunderteinundfünfzig Meter.", "regie": "Ruhig.", "beat": 2, "fakten": ["F2"]},
        {"sprecher": "KIM", "text": "Dann bleibt die Frage, wer den Preis dafür zahlt.", "regie": "Leiser, lässt offen.", "beat": 2, "fakten": []},
        {"sprecher": "A", "text": "Danke fürs Zuhören, bis zum nächsten Mal.", "regie": "Warm.", "beat": 2, "fakten": []},
    ],
}


def _figuren_llm(gesehen: list, neu: dict | None = None):
    def fake(system, user, max_tokens, settings, on_progress=None):
        gesehen.append((system, user))
        if "Storyboard für eine Podcast-Folge" in user:
            payload = BOARD
        elif "Schreibe einzelne Beiträge neu" in user:
            payload = neu or {"zeilen": [{"nr": 2, "text": "Großartig, nur hat es am Ufer offenbar keiner mitbekommen, dass der See dabei leer wird."}]}
        else:
            payload = FIGUREN_ANTWORT
        return {"text": json.dumps(payload, ensure_ascii=False), "input_tokens": 10, "output_tokens": 20, "backend": "api", "cost_usd": 0.01}
    return fake


def test_charaktere_bibliothek_startfiguren_eigene_und_pruefung():
    from podcreator import charaktere

    start = [f for f in charaktere.alle() if f["herkunft"] == "start"]
    assert [f["id"] for f in start][:2] == ["klar-und-verbunden", "ungeduldig-nach-vorn"] and len(start) == 6
    assert len({f["rufname"] for f in start}) == 6, "jede Startfigur hat einen eigenen Rufnamen, sonst lassen sich zwei nicht zusammen besetzen"
    assert all(f["cloud_voice"] == "" for f in start), "Startfiguren bringen keine Stimme mit; sie nehmen die Stimme des Platzes, bis eine zugewiesen ist"
    assert all(set(f["regler"]) == set(charaktere.REGLER) and f["ziel"] in charaktere.ZIEL and f["tonproben"] for f in start)

    f = charaktere.speichern(FIGUR_EIGEN)
    assert f["id"] == "nuechtern-am-zahlenwerk" and f["herkunft"] == "eigen"
    assert f["regler"]["pruefschaerfe"] == 5 and f["regler"]["humor"] == 1 and f["regler"]["neugier"] == 3, "Regler bleiben zwischen 1 und 5, fehlende stehen in der Mitte"
    assert charaktere.laden(f["id"])["cloud_rate"] == 0.9 and (charaktere.ordner() / "nuechtern-am-zahlenwerk.json").exists()
    assert charaktere.speichern(FIGUR_EIGEN)["id"] == "nuechtern-am-zahlenwerk-2", "gleicher Titel überschreibt nichts"
    assert charaktere.speichern({**FIGUR_EIGEN, "wesen": "Rechnet nach."}, "nuechtern-am-zahlenwerk")["wesen"] == "Rechnet nach."
    for kaputt, wort in (({**FIGUR_EIGEN, "titel": " "}, "Titel"), ({**FIGUR_EIGEN, "ziel": "siegen"}, "Ziel"), ({**FIGUR_EIGEN, "cloud_voice": "gibtsnicht"}, "Stimme"),
                         ({**FIGUR_EIGEN, "rufname": "A"}, "Rufname")):
        try:
            charaktere.speichern(kaputt)
            raise AssertionError(f"hätte abgelehnt werden müssen: {wort}")
        except charaktere.CharakterError as exc:
            assert wort in str(exc)

    # eine Startfigur anpassen legt eine eigene Fassung darüber; Löschen stellt die mitgelieferte wieder her
    angepasst = charaktere.speichern({**charaktere.laden("spitz-mit-ironie"), "rufname": "Charlie"}, "spitz-mit-ironie")
    assert angepasst["herkunft"] == "angepasst" and charaktere.laden("spitz-mit-ironie")["rufname"] == "Charlie"
    assert charaktere.loeschen("spitz-mit-ironie") == "zurueckgesetzt" and charaktere.laden("spitz-mit-ironie")["rufname"] == "Kim"
    try:
        charaktere.loeschen("spitz-mit-ironie")
        raise AssertionError("eine unveränderte Startfigur lässt sich nicht löschen")
    except charaktere.CharakterError:
        pass
    assert charaktere.loeschen("nuechtern-am-zahlenwerk-2") == "geloescht" and charaktere.loeschen("nuechtern-am-zahlenwerk") == "geloescht"
    assert [x["id"] for x in charaktere.alle() if x["herkunft"] != "start"] == []


def test_besetzung_grammatik_kommt_aus_der_stimme():
    """Die Figur hat kein Geschlecht. Selbstbezeichnung und Anrede richten sich nach der Stimme, die sie spricht."""
    from podcreator import charaktere

    s = config.load_settings()
    s["tts_engine"] = "dashscope"
    s["hosts"]["MARA"]["cloud_voice"], s["hosts"]["JONAS"]["cloud_voice"] = "longanlingxin", "xunanchuan"
    b = charaktere.besetzen(["klar-und-verbunden", "spitz-mit-ironie"], s)
    assert (b["MARA"]["name"], b["MARA"]["geschlecht"], b["MARA"]["cloud_voice"]) == ("Alex", "f", "longanlingxin")
    assert (b["JONAS"]["name"], b["JONAS"]["geschlecht"], b["JONAS"]["cloud_voice"]) == ("Kim", "m", "xunanchuan")
    assert "Alex spricht die Figur „Klar und verbunden“. Grammatik: weiblich." in b["MARA"]["baustein"]
    assert "Grammatik: männlich." in b["JONAS"]["baustein"] and charaktere.REGLER["pruefschaerfe"][5] in b["JONAS"]["baustein"]
    assert "ironisch" in b["JONAS"]["baustein"] and "nie wörtlich verwenden" in b["JONAS"]["baustein"]
    # dieselben zwei Figuren, Plätze getauscht: Die Grammatik wandert mit der Stimme, nicht mit der Figur
    t = charaktere.besetzen(["spitz-mit-ironie", "klar-und-verbunden"], s)
    assert t["MARA"]["name"] == "Kim" and "Grammatik: weiblich." in t["MARA"]["baustein"] and "Grammatik: männlich." in t["JONAS"]["baustein"]
    # eine zugewiesene Stimme geht vor der Stimme des Platzes, mit ihrem Geschlecht und ihrem Tempo
    eigen = charaktere.speichern(FIGUR_EIGEN)
    z = charaktere.besetzen([eigen["id"], "klar-und-verbunden"], s)
    assert (z["MARA"]["cloud_voice"], z["MARA"]["cloud_rate"], z["MARA"]["geschlecht"]) == ("xunanchuan", 0.9, "m")
    # eine Stimme ohne Angabe: neutral formulieren
    assert "Grammatik: keine Angabe." in charaktere.baustein(charaktere.laden("klar-und-verbunden"), "Alex", "")
    for ids, wort in ((["klar-und-verbunden"], "zwei"), (["klar-und-verbunden", "klar-und-verbunden"], "zweimal"), (["klar-und-verbunden", "gibtsnicht"], "nicht gefunden")):
        try:
            charaktere.besetzen(ids, s)
            raise AssertionError(f"hätte abgelehnt werden müssen: {ids}")
        except charaktere.CharakterError as exc:
            assert wort in str(exc), exc
    gleich = charaktere.speichern({**FIGUR_EIGEN, "titel": "Zweite Figur", "rufname": "Alex"})
    try:
        charaktere.besetzen(["klar-und-verbunden", gleich["id"]], s)
        raise AssertionError("zwei Figuren mit demselben Rufnamen lassen sich im Gespräch nicht auseinanderhalten")
    except charaktere.CharakterError as exc:
        assert "Rufname" in str(exc)
    charaktere.loeschen(eigen["id"]), charaktere.loeschen(gleich["id"])


def test_drehbuch_aus_zwei_charakteren(monkeypatch):
    """Mit einer Besetzung kommt die Dynamik aus den Figuren: kein fester Host-Text, eine geplante Begegnung, dieselbe Faktenprüfung."""
    from podcreator import charaktere, prompts

    gesehen, meldungen = [], []
    monkeypatch.setattr(llm, "complete", _figuren_llm(gesehen))
    s = {**config.load_settings(), "tts_engine": "dashscope"}
    b = charaktere.besetzen(["klar-und-verbunden", "spitz-mit-ironie"], s)
    kontext = [{"id": "c1", "title": "Bodensee", "kind": "text", "text": SOURCE}]
    skript = scriptgen.make_script(kontext, "Bodensee", "kontrovers", 1, s, meldungen.append, lambda *a: None, besetzung=b, ziel="Am Ende sollen die beiden uneins bleiben.")

    (sys_board, board), (sys_skript, auftrag) = gesehen[0], gesehen[1]
    assert "Mara" not in sys_board and "Jonas" not in sys_skript and "Alex und Kim" in sys_skript
    assert "FIGUR A\nAlex spricht die Figur „Klar und verbunden“" in auftrag and "FIGUR B\nKim spricht die Figur „Spitz mit Ironie“" in auftrag
    assert "REGELN FÜR ALLE" in auftrag and "BEGEGNUNG PLANEN" in auftrag and "Am Ende sollen die beiden uneins bleiben." in auftrag
    assert "kennen sich lange" not in auftrag and "Zustimmung muss man sich verdienen" not in auftrag, "die feste Paardynamik entfällt"
    assert "übernehmen zwei gegensätzliche" not in auftrag and "Die Hosts" not in auftrag and "MARA" not in auftrag
    assert '"sprecher": "A"' in auftrag and "Sprechfluss statt Stakkato" in auftrag, "das Handwerk fürs Ohr bleibt"
    assert '"MARA": "nur im Format kontrovers"' not in board

    assert [t["sprecher"] for t in skript["turns"]] == ["MARA", "JONAS", "MARA", "JONAS", "MARA", "JONAS", "MARA"], "A und B, auch beim Rufnamen genannt, landen auf den zwei Plätzen"
    assert skript["begegnung"]["wendung"].startswith("Kim räumt ein") and skript["gespraechsziel"].startswith("Am Ende")
    assert skript["besetzung"]["JONAS"] == {"charakter": "spitz-mit-ironie", "titel": "Spitz mit Ironie", "name": "Kim", "geschlecht": "m",
                                            "cloud_voice": b["JONAS"]["cloud_voice"], "cloud_rate": b["JONAS"]["cloud_rate"], "klang": b["JONAS"]["klang"]}
    assert skript["positionen"] is None and skript["pruefung"]["fakten_belegt"] == 2

    # ohne Besetzung bleibt alles beim Alten
    gesehen.clear()
    monkeypatch.setattr(llm, "complete", fake_complete)
    alt = scriptgen.make_script(kontext, "Bodensee", "kritisch", 1, s, meldungen.append, lambda *a: None)
    assert alt.get("besetzung") is None and alt.get("begegnung") is None
    assert "kennen sich lange" in prompts.script_prompt(BOARD, [], "kritisch", 1, 150, True, True) and "Mara und Jonas" in prompts.system(None)


def test_abgeschriebene_tonprobe_wird_erkannt_und_neu_geschrieben(monkeypatch):
    """Gemessene Schwäche: Das Modell schreibt Tonproben und Feldtexte ab. Die App findet das und lässt nur diese Beiträge neu schreiben."""
    from podcreator import charaktere

    s = {**config.load_settings(), "tts_engine": "dashscope"}
    b = charaktere.besetzen(["klar-und-verbunden", "spitz-mit-ironie"], s)
    turns = [
        {"sprecher": "JONAS", "text": "Ganz toll, wirklich, es hat nur niemand gemerkt, dass der See dabei leer wird."},
        {"sprecher": "MARA", "text": "Ich suche bei jedem Thema zuerst, was unausgesprochen ist und wen es betrifft."},
        {"sprecher": "MARA", "text": "Da ist was dran, nur machen wir es uns hier zu leicht."},
        {"sprecher": "JONAS", "text": "Wirklich toll ist daran gar nichts, und gemerkt hat es am Ende jeder."},
    ]
    treffer = charaktere.abgeschrieben(turns, b)
    assert [(t["nr"], t["art"]) for t in treffer] == [(1, "tonprobe"), (2, "feld")], treffer
    assert treffer[0]["stelle"].startswith("Ganz toll") and "unausgesprochen ist" in treffer[1]["stelle"]

    kontext = [{"id": "c1", "title": "Bodensee", "kind": "text", "text": SOURCE}]
    gesehen, meldungen = [], []
    monkeypatch.setattr(llm, "complete", _figuren_llm(gesehen))
    skript = scriptgen.make_script(kontext, "Bodensee", "kritisch", 1, s, meldungen.append, lambda *a: None, besetzung=b)
    assert len(gesehen) == 3 and "[2] Kim" in gesehen[2][1] and "Ganz toll" in gesehen[2][1], "nur der betroffene Beitrag geht zurück ans Modell"
    assert skript["turns"][1]["text"].startswith("Großartig, nur hat es am Ufer") and skript["turns"][1]["stimme"] == ""
    assert skript["pruefung"]["abgeschrieben"] == {"gefunden": 1, "neu_geschrieben": 1}
    assert any("Tonprobe" in m and "neu geschrieben" in m for m in meldungen), meldungen
    assert skript["llm"]["cost_usd"] == 0.03

    # eine Neufassung, die wieder abschreibt oder eine neue Zahl einführt, wird nicht übernommen; das bleibt sichtbar
    for schlecht in ("Ganz toll, wirklich, es hat nur niemand gemerkt.", "Großartig, nur haben es 300 Leute am Ufer nicht mitbekommen, dass der See leer wird."):
        gesehen.clear(), meldungen.clear()
        monkeypatch.setattr(llm, "complete", _figuren_llm(gesehen, {"zeilen": [{"nr": 2, "text": schlecht}]}))
        bleibt = scriptgen.make_script(kontext, "Bodensee", "kritisch", 1, s, meldungen.append, lambda *a: None, besetzung=b)
        assert bleibt["turns"][1]["text"].startswith("Ganz toll, wirklich") and bleibt["pruefung"]["abgeschrieben"] == {"gefunden": 1, "neu_geschrieben": 0}
        assert any(m.startswith("Achtung:") and "Beitrag 2" in m for m in meldungen), meldungen


def test_charaktere_ueber_die_api_und_in_der_vertonung(monkeypatch):
    import numpy as np

    from podcreator import charaktere, library, render, tts

    gesehen = []
    monkeypatch.setattr(llm, "complete", _figuren_llm(gesehen))
    config.save_settings({"tts_engine": "mock"})
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    liste = c.get("/api/charaktere").json()
    assert len(liste["charaktere"]) == 6 and liste["charaktere"][0]["baustein"].startswith("Alex spricht die Figur")
    assert set(liste["regler"]) == set(charaktere.REGLER) and liste["ziele"]["prüfen"] and liste["wenn_dann"]["recht"]
    neu = c.post("/api/charaktere", json=FIGUR_EIGEN)
    assert neu.status_code == 200 and neu.json()["id"] == "nuechtern-am-zahlenwerk"
    assert c.post("/api/charaktere", json={**FIGUR_EIGEN, "titel": ""}).status_code == 422
    assert c.put("/api/charaktere/nuechtern-am-zahlenwerk", json={**FIGUR_EIGEN, "rufname": "Noa"}).json()["rufname"] == "Noa"
    assert c.put("/api/charaktere/gibtsnicht", json=FIGUR_EIGEN).status_code == 404
    kopie = c.post("/api/charaktere/nuechtern-am-zahlenwerk/kopie").json()
    assert kopie["id"] == "nuechtern-am-zahlenwerk-kopie" and kopie["titel"].endswith("(Kopie)")
    assert c.delete(f"/api/charaktere/{kopie['id']}").json() == {"ok": True, "was": "geloescht"}
    assert c.delete("/api/charaktere/klar-und-verbunden").status_code == 422
    assert all(v["geschlecht"] in ("f", "m", "") for v in c.get("/api/voices").json()["eigene"]), "eigene Stimmen nennen ihr Geschlecht, daraus folgt die Grammatik der Figur"

    basis = {"context_ids": [], "topic": "Bodensee", "format": "kritisch", "minutes": 1}
    assert c.post("/api/generate", json={**basis, "charaktere": ["klar-und-verbunden"]}).status_code == 422
    assert c.post("/api/generate", json={**basis, "charaktere": ["klar-und-verbunden", "klar-und-verbunden"]}).status_code == 422
    job = c.post("/api/generate", json={**basis, "charaktere": ["nuechtern-am-zahlenwerk", "spitz-mit-ironie"], "ziel": "Kim soll am Ende einen Punkt abgeben."}).json()
    for _ in range(200):
        job = c.get(f"/api/jobs/{job['id']}").json()
        if job["status"] not in ("wartet", "laeuft"):
            break
        time.sleep(0.1)
    assert job["status"] == "fertig", job
    ep = c.get(f"/api/podcasts/{job['result']['episode_id']}").json()
    assert ep["besetzung"]["MARA"]["name"] == "Noa" and ep["besetzung"]["JONAS"]["titel"] == "Spitz mit Ironie" and ep["begegnung"]["offen"]
    assert ep["gespraechsziel"] == "Kim soll am Ende einen Punkt abgeben." and "Kim soll am Ende einen Punkt abgeben." in gesehen[1][1]
    md = (config.PODCAST_DIR / ep["id"] / "skript.md").read_text("utf-8")
    assert "**Noa:**" in md and "**Kim:**" in md and "Mara" not in md and "## Begegnung" in md
    assert c.get("/api/settings").json()["charaktere_zuletzt"] == ["nuechtern-am-zahlenwerk", "spitz-mit-ironie"]

    # Vorschau für den Generator: wer mit welcher Stimme spricht und welche Grammatik daraus folgt
    from podcreator import cloud_tts

    v = c.get("/api/charaktere/besetzung", params={"a": "nuechtern-am-zahlenwerk", "b": "spitz-mit-ironie"}).json()["plaetze"]
    assert [(p["name"], p["titel"], p["grammatik"], p["eigene_stimme"]) for p in v] == [("Noa", "Nüchtern am Zahlenwerk", "männlich", True), ("Kim", "Spitz mit Ironie", "männlich", False)]
    assert v[0]["stimme_name"] == cloud_tts.VOICES["xunanchuan"]["label"] and v[1]["stimme"] == config.load_settings()["hosts"]["JONAS"]["cloud_voice"]
    assert "baustein" not in v[0] and "figur" not in v[0], "die Vorschau schickt nicht den ganzen Bogen"
    assert c.get("/api/charaktere/besetzung", params={"a": "spitz-mit-ironie", "b": "spitz-mit-ironie"}).status_code == 422
    assert c.get("/api/charaktere/besetzung", params={"a": "spitz-mit-ironie", "b": "gibtsnicht"}).status_code == 422
    assert [p["besetzung"] for p in c.get("/api/podcasts").json() if p["id"] == ep["id"]] == [["Noa", "Kim"]], "das Archiv nennt, wer spricht"

    # Vertonung: Die Figur bringt Stimme, Tempo und Klang mit; ohne eigene Stimme spricht die Stimme des Platzes
    gesendet = []

    class Attrappe:
        parallel, load_s = 1, 0.0

        def close(self):
            pass

    def fake_synth(worker, text, speaker, instruct, language, out, ersatz=(), tempo=None):
        gesendet.append({"stimme": speaker, "instruct": instruct})
        audio.write_wav(out, np.full(int(24000 * 0.068 * len(text)), 0.1, dtype=np.float32), 24000)
        return {"ok": True, "audio_s": 0.068 * len(text), "proc_s": 0.0}

    monkeypatch.setattr(tts, "get_worker", lambda s: Attrappe())
    monkeypatch.setattr(render, "synth_line", fake_synth)
    monkeypatch.setattr(audio, "to_mp3", lambda wav, mp3, *a, **k: open(mp3, "wb").close())
    monkeypatch.setattr(config, "save_settings", lambda changes: None)
    cloud = {**config.load_settings(), "tts_engine": "dashscope"}
    cloud["hosts"]["JONAS"]["cloud_voice"] = "longanlingxin"
    ep = library.load(ep["id"])
    ep["regie_sprache"] = "de"
    library.store(ep)
    ep = render.render(ep["id"], cloud, lambda m: None, lambda *a: None, lambda: False)
    noa = [g for g, t in zip(gesendet, ep["turns"]) if t["sprecher"] == "MARA"]
    kim = [g for g, t in zip(gesendet, ep["turns"]) if t["sprecher"] == "JONAS"]
    assert {g["stimme"] for g in noa} == {"xunanchuan"} and all(g["instruct"].startswith("Frei gesprochen, nicht vorgelesen. Trocken und beiläufig, ohne Eile.") for g in noa)
    assert {g["stimme"] for g in kim} == {"longanlingxin"} and all(g["instruct"].startswith("Frei gesprochen, nicht vorgelesen. Trocken und beiläufig, mit gespieltem Ernst.") for g in kim)
    assert ep["audio"]["sprecher"] == {"MARA": "xunanchuan", "JONAS": "longanlingxin"}

    # später eine andere Stimme zuweisen und neu vertonen: Es gilt die Figur, wie sie jetzt in der Bibliothek steht
    charaktere.speichern({**charaktere.laden("nuechtern-am-zahlenwerk"), "cloud_voice": "longanhuan"}, "nuechtern-am-zahlenwerk")
    gesendet.clear()
    render.render(ep["id"], cloud, lambda m: None, lambda *a: None, lambda: False)
    assert "longanhuan" in {g["stimme"] for g in gesendet}
    # ist die Figur gelöscht, spricht die Folge mit dem, was sie sich gemerkt hat
    charaktere.loeschen("nuechtern-am-zahlenwerk")
    gesendet.clear()
    ep = render.render(ep["id"], cloud, lambda m: None, lambda *a: None, lambda: False)
    assert "xunanchuan" in {g["stimme"] for g in gesendet} and ep["besetzung"]["MARA"]["name"] == "Noa"
    library.delete(ep["id"])


def test_charaktere_befunde_aus_der_durchsicht():
    """Vier Befunde aus der Durchsicht des Pull Requests: Klang des Platzes, fester lokaler Sprecher, Warnung, kaputte Eingabe."""
    from podcreator import charaktere

    s = config.load_settings()
    s["tts_engine"] = "dashscope"
    s["hosts"]["MARA"]["cloud_voice"], s["hosts"]["JONAS"]["cloud_voice"] = "longanlingxin", "xunanchuan"
    # eine Figur ohne Klangvorgabe erbt nicht die Haltung von Mara oder Jonas: Die ist auf deren Rolle und Geschlecht geschrieben
    ohne = charaktere.speichern({**FIGUR_EIGEN, "titel": "Ohne Klangvorgabe", "rufname": "Milan", "klang": ""})
    b = charaktere.besetzen([ohne["id"], "klar-und-verbunden"], s)
    h = charaktere.host(charaktere.merken(b["MARA"]), s["hosts"]["MARA"])
    assert h["persona_de"] == charaktere.GRUNDTON, h["persona_de"]
    assert "female" not in h["persona"] and "host" not in h["persona"], h["persona"]
    mit = charaktere.host(charaktere.merken(b["JONAS"]), s["hosts"]["JONAS"])
    assert mit["persona_de"].startswith(charaktere.GRUNDTON) and len(mit["persona_de"]) > len(charaktere.GRUNDTON) and "male" not in mit["persona"]
    # lokales Modell mit festen Sprechern: Es spricht der Sprecher des Platzes, also richtet sich die Grammatik nach ihm,
    # und eine zugewiesene Cloud-Stimme gilt als gerade nicht bereit
    fest = {**s, "tts_engine": "mlx_custom"}
    z = charaktere.besetzen([ohne["id"], "klar-und-verbunden"], fest)
    assert ohne["cloud_voice"] == "xunanchuan" and (z["MARA"]["spricht"], z["MARA"]["geschlecht"]) == ("lokal:serena", "f"), z["MARA"]["spricht"]
    assert z["MARA"]["eigene_stimme"] is False and z["MARA"]["stimme_fehlt"] is True
    assert (z["JONAS"]["spricht"], z["JONAS"]["geschlecht"], z["JONAS"]["stimme_fehlt"]) == ("lokal:ryan", "m", False)
    assert "Grammatik: weiblich." in z["MARA"]["baustein"]
    assert charaktere.stimme_name("lokal:serena").startswith("Serena, lokale Stimme")
    # ein Rufname wie „B“ verschiebt die festen Kürzel A und B nicht
    quer = {"MARA": {"name": "B"}, "JONAS": {"name": "Kim"}}
    assert scriptgen._sprechernamen(quer) == {"B": "JONAS", "KIM": "JONAS", "A": "MARA", "FIGUR A": "MARA", "FIGUR B": "JONAS"}
    # eine Neufassung darf auch keine Zahl einführen, die als Wort dasteht
    assert scriptgen._zahlen("Drei von vier, also 75 Prozent, dreiundzwanzig Millionen, zweimal") == {"drei", "vier", "75", "dreiundzwanzig", "millionen", "zweimal"}
    assert scriptgen._zahlen("Kein Zweifel, das hat sie gestern Nacht gemacht, Achtung!") == set()
    assert not scriptgen._zahlen("Es waren fünf.") <= scriptgen._zahlen("Es waren drei.")
    # in der Cloud bleibt es, wie es war
    assert (b["MARA"]["spricht"], b["MARA"]["geschlecht"], b["MARA"]["eigene_stimme"], b["MARA"]["stimme_fehlt"]) == ("xunanchuan", "m", True, False)
    # eine Zahl oder ein Objekt, wo eine Liste stehen soll, ist kein Serverfehler
    assert charaktere._liste(5, 6, 100) == [] and charaktere._liste({"a": 1}, 6, 100) == [] and charaktere._liste("eins\nzwei", 6, 100) == ["eins", "zwei"]
    assert charaktere.pruefen({**FIGUR_EIGEN, "tonproben": 7, "sagt_nie": True})["tonproben"] == []
    charaktere.loeschen(ohne["id"])
