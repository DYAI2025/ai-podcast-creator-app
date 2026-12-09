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
    config.save_settings({"tts_engine": "mock"})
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
