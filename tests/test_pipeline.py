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
    assert {"/api/status", "/api/formats", "/api/settings", "/api/voices"} <= set(paths)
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


def test_lokale_stimmen_nur_auf_wunsch(monkeypatch):
    """Ohne Bausteine und Modell gibt es keine lokale Wahl; das Laden startet nur über den eigenen Aufruf."""
    from podcreator import lokal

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
    assert mara and all(b["input"]["voice"] == "longanlingxin_v3.1" and b["input"]["language_hints"] == ["de"] and b["input"]["instruction"].startswith("Podcast-Moderatorin im ruhigen") and b["input"]["rate"] == 0.9 for b in mara)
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
