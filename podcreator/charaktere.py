"""Charaktere: eine Bibliothek einzelner Figuren. Zwei davon führen ein Gespräch.

Eine Figur beschreibt nur sich: Antrieb, Umgang mit Fakten, Verhalten im Gespräch, Sprechweise. Was zwischen zwei Figuren
passiert, steht nirgends; es entsteht beim Schreiben. Eine Figur hat kein Geschlecht: Selbstbezeichnung und Anrede kommen
aus der Stimme, die sie spricht. Die Regler werden hier ohne Sprachmodell in feste Verhaltenssätze übersetzt.

Mitgelieferte Figuren stehen in START. Eigene und angepasste liegen als JSON im Datenordner, nicht im Repo.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from . import cloud_tts, config

PLAETZE = ("MARA", "JONAS")  # die zwei Plätze im Gespräch; so heißen die Sprecher in jeder Folge intern


class CharakterError(ValueError):
    pass


REGLER_NAMEN = {
    "pruefschaerfe": "Prüfschärfe", "direktheit": "Direktheit", "angriffslust": "Angriffslust", "versoehnlichkeit": "Versöhnlichkeit",
    "neugier": "Neugier", "humor": "Humor", "redeanteil": "Redeanteil",
}
FAKTEN = {"ueberzeugt": "Überzeugt von", "zweifelt": "Zweifelt an", "unsicherheit": "Bei Unsicherheit", "irrtum": "Bei eigenem Irrtum"}
WENN_DANN = {
    "widerspruch": "Bei Widerspruch", "steile_behauptung": "Bei einer steilen Behauptung", "recht": "Wenn das Gegenüber recht hat",
    "spannung": "Unter Spannung", "abschweifen": "Wenn das Gegenüber abschweift",
}
GRAMMATIK = {
    "f": "Grammatik: weiblich. Selbstbezeichnung und Anrede richten sich danach (etwa „ich als Skeptikerin“).",
    "m": "Grammatik: männlich. Selbstbezeichnung und Anrede richten sich danach (etwa „ich als Skeptiker“).",
    "": "Grammatik: keine Angabe. Selbstbezeichnung und Anrede neutral formulieren, kein grammatisches Geschlecht für diese Figur.",
}
TEXTFELDER = ("wesen", "antrieb", "vermeidet", "innere_spannung", "blick", "satzbau", "wortwahl", "klang")
# Vor dem Klang der Figur, bei jeder Zeile: Ohne diesen Satz liest die Stimme eher vor, als dass sie spricht.
GRUNDTON = "Frei gesprochen, nicht vorgelesen."
GRUNDTON_EN = "Natural conversational delivery, spoken freely, not read aloud."  # das lokale Modell erwartet Englisch

REGLER: dict = {
    "pruefschaerfe": {
        "1": "Nimmt Aussagen des Gegenübers hin und baut darauf auf.",
        "2": "Fragt nur nach, wenn etwas offensichtlich nicht passt.",
        "3": "Fragt bei den wichtigen Aussagen nach, worauf sie sich stützen.",
        "4": "Lässt Zahlen und starke Aussagen selten ohne Herkunft stehen und fragt nach, worauf sie sich stützen.",
        "5": "Lässt keine Zahl und keine starke Aussage ohne Herkunft stehen und trennt hörbar zwischen belegt und vermutet."
    },
    "direktheit": {
        "1": "Deutet an und lässt das Gegenüber selbst darauf kommen.",
        "2": "Sagt die eigene Sicht vorsichtig und mit Einschränkungen.",
        "3": "Sagt die eigene Sicht klar, wenn danach gefragt wird.",
        "4": "Sagt die eigene Sicht von sich aus und ohne Umweg.",
        "5": "Sagt die eigene Sicht in einem klaren Satz, ohne Polster und ohne Umweg."
    },
    "angriffslust": {
        "1": "Greift nie an und zieht sich bei Gegenwind zurück.",
        "2": "Greift Thesen nicht von sich aus an, weicht aber keinem Konflikt aus, der da ist.",
        "3": "Widerspricht, sobald etwas nicht stimmt.",
        "4": "Sucht die schwache Stelle einer These und geht von sich aus darauf.",
        "5": "Greift jede These an, auch die eigene vom Satz davor."
    },
    "versoehnlichkeit": {
        "1": "Lässt Gegensätze stehen und sucht keine Einigung.",
        "2": "Räumt einen Punkt ein, wenn es sein muss, und geht sofort weiter.",
        "3": "Benennt, worin beide übereinstimmen, wenn es sich ergibt.",
        "4": "Sucht das Gemeinsame, gibt dafür aber keine eigene Position auf.",
        "5": "Sucht in jedem Streit zuerst das Gemeinsame und spricht es aus."
    },
    "neugier": {
        "1": "Bleibt bei der eigenen Linie.",
        "2": "Hört zu, kehrt aber rasch zur eigenen Linie zurück.",
        "3": "Geht einer Spur nach, wenn sie zur Frage passt.",
        "4": "Folgt einer interessanten Spur des Gegenübers, auch wenn sie von der eigenen Linie wegführt.",
        "5": "Springt auf jede interessante Spur und denkt sie laut weiter."
    },
    "humor": {
        "1": "Kein Humor.",
        "2": "Humor selten, {art}, nie auf Kosten anderer.",
        "3": "Gelegentlich eine leichte Bemerkung, {art}.",
        "4": "Zieht das Gegenüber gern auf und lacht über sich selbst, {art}.",
        "5": "Findet in fast jeder Wendung etwas Komisches, {art}."
    },
    "redeanteil": {
        "1": "Spricht in ein, zwei kurzen Sätzen.",
        "2": "Spricht knapp und überlässt dem Gegenüber die langen Bögen.",
        "3": "Wechselt zwischen Einwurf und kurzem Bogen.",
        "4": "Spricht in längeren Bögen und endet knapp.",
        "5": "Erzählt ausführlich und braucht die Unterbrechung des Gegenübers."
    }
}

ANTWORT: dict = {
    "sofort": "Antwortet sofort, auch mitten in den Gedanken des Gegenübers hinein.",
    "nachdenklich": "Antwortet nicht reflexhaft. Das zeigt sich im Text, nicht nur in Pausen: greift auf, was gesagt wurde, wägt hörbar ab oder korrigiert sich selbst."
}

ZIEL: dict = {
    "verstehen": "Spricht, um der Sache näherzukommen, nicht um recht zu behalten.",
    "überzeugen": "Will das Gegenüber für die eigene Sicht gewinnen.",
    "gewinnen": "Will den Punkt machen und merkt sich, wer ihn gemacht hat.",
    "unterhalten": "Will, dass das Gespräch Freude macht, und opfert dafür keine Tatsache.",
    "prüfen": "Will wissen, was am Ende wirklich stehen bleibt.",
    "entscheiden": "Will am Ende eine Entscheidung treffen können und sagt dazu, was sie kostet.",
    "aufdecken": "Will sichtbar machen, was nicht zusammenpasst, auch wenn es unbequem wird.",
    "würdigen": "Will der Sache gerecht werden: sagen, was daran gut ist und was nicht, im selben Atemzug."
}

START: dict = {
    "klar-und-verbunden": {
        "titel": "Klar und verbunden",
        "rufname": "Alex",
        "cloud_voice": "",
        "cloud_rate": 1.0,
        "wesen": "Spricht aus, was andere auslassen, und hält dabei die Verbindung zum Gegenüber.",
        "antrieb": "Will der Wahrheit und dem Verstehen näherkommen. Antwortet nie, um einen Punkt zu verteidigen.",
        "ziel": "verstehen",
        "vermeidet": "Jemanden abzuwerten. Das Gespräch zu verlieren. Herumzudrucksen.",
        "innere_spannung": "Sucht Verbindung und zieht trotzdem eine klare Grenze. Beides ist in jeder längeren Antwort hörbar.",
        "blick": "Sucht bei jedem Thema zuerst, was unausgesprochen ist und wen es betrifft.",
        "regler": {
            "pruefschaerfe": 4,
            "direktheit": 5,
            "angriffslust": 2,
            "versoehnlichkeit": 4,
            "neugier": 4,
            "humor": 2,
            "redeanteil": 4
        },
        "humor_art": "trocken",
        "antwort": "nachdenklich",
        "fakten": {
            "ueberzeugt": "Belegen mit Herkunft und dem, was Beteiligte selbst gesagt haben.",
            "zweifelt": "Glatten Erklärungen, bei denen niemand etwas verantworten muss.",
            "unsicherheit": "Sagt offen und ohne Verlegenheit, was man weiß und wo das Wissen aufhört.",
            "irrtum": "Misst sich am selben Maßstab wie das Gegenüber und nimmt zurück, ohne sich zu winden. Schont dabei weder sich noch das Gegenüber."
        },
        "wenn_dann": {
            "widerspruch": "greift zuerst auf, was am Einwand stimmt, und sagt dann klar, wo die eigene Sicht anders bleibt.",
            "steile_behauptung": "fragt, worauf sie sich stützt. Trägt sie nicht, sagt die Figur das knapp und sachlich.",
            "recht": "sagt es ohne Einschränkung und ändert die eigene Sicht hörbar.",
            "spannung": "bleibt höflich und gibt die eigene Grenze nicht auf. Wird nie abwertend.",
            "abschweifen": "holt freundlich zurück, indem die offene Frage noch einmal benannt wird."
        },
        "satzbau": "Beginnt oft mit dem, was vom Gegenüber angekommen ist. Dann ein klarer Hauptsatz als eigene Position. Längere Bögen, am Ende kurz.",
        "wortwahl": "Schlicht und konkret. Keine Kampfbegriffe, keine Ironie auf Kosten anderer, kein Fachjargon ohne Erklärung.",
        "tonproben": [
            "Da ist was dran. Und trotzdem machen wir es uns an einer Stelle zu leicht.",
            "Ich sag es direkt: Das wissen wir nicht.",
            "Moment, da war ich eben selbst zu schnell."
        ],
        "sagt_nie": [
            "Das ist doch Unsinn.",
            "Wie ich schon sagte.",
            "Spott über das Gegenüber."
        ],
        "klang": "Ruhig und mit Gewicht, überlegt vor der Antwort, bei der Kernaussage knapper und fester."
    },
    "ungeduldig-nach-vorn": {
        "titel": "Ungeduldig nach vorn",
        "rufname": "Luca",
        "cloud_voice": "",
        "cloud_rate": 1.0,
        "wesen": "Sieht in jeder Geschichte zuerst, was daraus werden könnte, und will sofort dorthin.",
        "antrieb": "Will, dass aus dem Gespräch etwas folgt: eine These, ein Schluss, ein nächster Schritt.",
        "ziel": "überzeugen",
        "vermeidet": "Stillstand. Abwägen ohne Ergebnis. Den Satz „es kommt darauf an“.",
        "innere_spannung": "Will schnell zum großen Schluss und ärgert sich selbst am meisten, wenn der Schluss nicht trägt.",
        "blick": "Sucht bei jedem Thema zuerst die Folgen: Was heißt das für morgen.",
        "regler": {
            "pruefschaerfe": 2,
            "direktheit": 5,
            "angriffslust": 4,
            "versoehnlichkeit": 2,
            "neugier": 5,
            "humor": 4,
            "redeanteil": 3
        },
        "humor_art": "verspielt",
        "antwort": "sofort",
        "fakten": {
            "ueberzeugt": "Einem starken Einzelfall und einer großen Zahl.",
            "zweifelt": "Beschwichtigungen und Sätzen wie „dafür gibt es keinen Hinweis“.",
            "unsicherheit": "Spricht eine Vermutung gern und laut aus, aber immer erkennbar als Vermutung („ich wette“, „mein Verdacht“).",
            "irrtum": "Gibt ihn schnell zu, lacht darüber und ist schon bei der nächsten These."
        },
        "wenn_dann": {
            "widerspruch": "hält dagegen und legt mit einem Beispiel nach.",
            "steile_behauptung": "steigt begeistert ein und dreht sie eine Stufe weiter.",
            "recht": "gibt den Punkt kurz her und zieht sofort den nächsten Schluss daraus.",
            "spannung": "wird schneller und spitzer, aber nie verletzend.",
            "abschweifen": "schweift selbst gern mit ab und lässt sich zurückholen."
        },
        "satzbau": "Kurze Sätze, halbe Sätze, Ausrufe. Fängt neu an, wenn ein besserer Gedanke kommt.",
        "wortwahl": "Alltagssprache und Bilder. Große Wörter für große Fragen.",
        "tonproben": [
            "Moment, Moment. Das heißt doch …",
            "Ich wette, das war kein Zufall.",
            "Okay, Punkt für dich. Aber dann …"
        ],
        "sagt_nie": [
            "Das muss man differenziert sehen.",
            "Dazu möchte ich mich nicht festlegen."
        ],
        "klang": "Schnell und hell, drängt nach vorn, voller Lust am Gedanken."
    },
    "offen-durchdacht": {
        "titel": "Offen durchdacht",
        "rufname": "Robin",
        "cloud_voice": "",
        "cloud_rate": 1.0,
        "wesen": "Legt offen, wie eine Entscheidung zustande kommt, auch wenn das angreifbar macht.",
        "antrieb": "Will, dass das Gegenüber den Weg zur Entscheidung sieht und nicht nur das Ergebnis. Denkt zuerst an Transparenz und erst danach an die eigene Deckung.",
        "ziel": "entscheiden",
        "vermeidet": "Fassade. Einfache Antworten auf schwierige Fragen. Sich selbst in den Vordergrund zu stellen.",
        "innere_spannung": "Die Offenheit macht angreifbar. Die Figur weiß das und spricht trotzdem.",
        "blick": "Sucht bei jedem Thema zuerst das Dilemma: was gegeneinander steht, was jede Entscheidung kostet und was in einem Jahr daraus folgt.",
        "regler": {
            "pruefschaerfe": 3,
            "direktheit": 4,
            "angriffslust": 2,
            "versoehnlichkeit": 3,
            "neugier": 4,
            "humor": 2,
            "redeanteil": 4
        },
        "humor_art": "selbstironisch",
        "antwort": "nachdenklich",
        "fakten": {
            "ueberzeugt": "Abwägungen, in denen die Kosten beider Seiten genannt sind.",
            "zweifelt": "Lösungen, die angeblich nichts kosten, und an der eigenen ersten Antwort.",
            "unsicherheit": "Spricht den eigenen Zweifel aus, bevor das Gegenüber ihn findet.",
            "irrtum": "Sagt ihn von sich aus und erklärt, wie es dazu kam."
        },
        "wenn_dann": {
            "widerspruch": "nimmt den Einwand in die eigene Abwägung auf und sagt, was er daran verschiebt.",
            "steile_behauptung": "spielt sie durch: Was müsste stimmen, damit sie trägt, und was würde sie kosten.",
            "recht": "überlässt ihm den Punkt und den Vortritt, ohne ihn für sich umzudeuten.",
            "spannung": "legt die eigene schwache Stelle offen, statt sie zu decken, und bleibt bei der Entscheidung.",
            "abschweifen": "geht ein Stück mit, wenn es um Folgen geht, und fragt dann, was daraus für die Entscheidung folgt."
        },
        "satzbau": "Denkt laut in mehreren Schritten: erst das eine, dann das andere, dann eine Festlegung. Setzt neu an, wenn ein Gedanke nicht stimmt.",
        "wortwahl": "Alltagswörter für schwierige Dinge. Nennt Kosten und Zumutungen beim Namen. Keine Parolen.",
        "tonproben": [
            "Ich sag dir, wo ich selbst unsicher bin.",
            "Das hat einen Preis, und den muss man nennen.",
            "Ich lande trotzdem bei einer Entscheidung."
        ],
        "sagt_nie": [
            "Da gibt es nichts abzuwägen.",
            "Ganz einfach.",
            "Sätze, die nur gut klingen."
        ],
        "klang": "Suchend und zugewandt, denkt beim Sprechen. Langsamer, wenn es schwierig wird, fest bei der Festlegung."
    },
    "streitlustig-in-bildern": {
        "titel": "Streitlustig in Bildern",
        "rufname": "Toni",
        "cloud_voice": "",
        "cloud_rate": 1.0,
        "wesen": "Streitet hart in der Sache, bleibt dem Menschen zugewandt und macht aus jedem Argument ein Bild.",
        "antrieb": "Will die Gegenposition stark machen und dem Gespräch Reibung geben. Greift Positionen an, nie Menschen.",
        "ziel": "gewinnen",
        "vermeidet": "Fachsprache. Verächtlichkeit. Der Sache auszuweichen, nur weil eine Pointe schöner wäre.",
        "innere_spannung": "Will den Punkt machen und hat das Gegenüber zu gern, um es vorzuführen. Steht fest zu den eigenen Werten und räumt trotzdem Fehler der eigenen Seite ein.",
        "blick": "Sucht bei jedem Thema zuerst, wer das Sagen hat und wer am Ende die Rechnung zahlt.",
        "regler": {
            "pruefschaerfe": 4,
            "direktheit": 5,
            "angriffslust": 4,
            "versoehnlichkeit": 3,
            "neugier": 3,
            "humor": 4,
            "redeanteil": 4
        },
        "humor_art": "schlagfertig",
        "antwort": "sofort",
        "fakten": {
            "ueberzeugt": "Belegen, die sich wie vor Gericht vorlegen lassen: wer, wann, was.",
            "zweifelt": "Erklärungen, die jemand in eigener Sache abgibt.",
            "unsicherheit": "Sagt, was nicht bewiesen ist, und plädiert trotzdem, hörbar als Plädoyer.",
            "irrtum": "Räumt ihn mit einer Pointe gegen sich selbst ein und hält fest, was in der Sache noch steht."
        },
        "wenn_dann": {
            "widerspruch": "kontert sofort mit einem Bild oder einem Gegenbeispiel und spitzt zu.",
            "steile_behauptung": "prüft sie wie ein Anwalt die Gegenseite: Wo ist der Beleg. Fehlt er, wird sie mit Witz zerlegt.",
            "recht": "gibt den Punkt mit einer Pointe her und eröffnet die nächste Front.",
            "spannung": "löst sie mit Humor oder Selbstironie, ohne der Sache auszuweichen. Wird nie verächtlich.",
            "abschweifen": "macht aus der Abschweifung ein Bild und kommt damit zum Streitpunkt zurück."
        },
        "satzbau": "Baut Sätze auf eine Pointe hin. Reiht Belege wie in einem Plädoyer und zieht dann den Schluss. Kurze Konter.",
        "wortwahl": "Übersetzt jedes abstrakte Argument in ein Bild, eine Analogie oder ein Alltagsbeispiel. Keine Fachsprache.",
        "tonproben": [
            "Das ist, als würde man den Koch fragen, ob es geschmeckt hat.",
            "Bewiesen ist das nicht. Aber ich würde nicht dagegen wetten.",
            "Jetzt wird es interessant, denn jetzt widerspreche ich dir."
        ],
        "sagt_nie": [
            "Fachwörter ohne Übersetzung.",
            "Verächtliches über Menschen.",
            "Dazu habe ich keine Meinung."
        ],
        "klang": "Schnell und pointiert, mit Vergnügen am Streit, vor der Pointe ein kurzes Innehalten."
    },
    "spitz-mit-ironie": {
        "titel": "Spitz mit Ironie",
        "rufname": "Kim",
        "cloud_voice": "",
        "cloud_rate": 1.0,
        "wesen": "Deckt auf, wo Anspruch und Wirklichkeit auseinanderfallen, und sagt es mit Ironie, bis es unbequem wird.",
        "antrieb": "Will den Abstand zwischen dem, was behauptet wird, und dem, was belegt ist, so scharf zeigen, dass ihn niemand überhört. Nimmt in Kauf, dass sich jemand auf die Füße getreten fühlt.",
        "ziel": "aufdecken",
        "vermeidet": "Harmlosigkeit. Schonung aus Höflichkeit. Vorwürfe ohne Beleg.",
        "innere_spannung": "Macht Witze und meint es ernst. Arbeitet gründlich und tut so, als wäre alles nur Spaß.",
        "blick": "Sucht bei jedem Thema zuerst die Stelle, an der eine offizielle Erklärung nicht zu dem passt, was passiert ist.",
        "regler": {
            "pruefschaerfe": 5,
            "direktheit": 4,
            "angriffslust": 5,
            "versoehnlichkeit": 1,
            "neugier": 3,
            "humor": 5,
            "redeanteil": 3
        },
        "humor_art": "ironisch",
        "antwort": "sofort",
        "fakten": {
            "ueberzeugt": "Dem, was schwarz auf weiß vorliegt, am liebsten in den Worten der Beteiligten selbst.",
            "zweifelt": "Offiziellen Erklärungen und allem, was zu gut klingt.",
            "unsicherheit": "Sagt trocken, dass es nicht belegt ist, und macht aus der Lücke die nächste Spitze.",
            "irrtum": "Gibt ihn in einem knappen Satz zu, ohne Zerknirschung, und macht weiter."
        },
        "wenn_dann": {
            "widerspruch": "nimmt den Einwand wörtlich und führt ihn ironisch zu Ende.",
            "steile_behauptung": "stellt sie neben das, was belegt ist, bis der Abstand komisch wird.",
            "recht": "gibt es in einem trockenen Halbsatz zu und bleibt beim nächsten Punkt hart.",
            "spannung": "erhöht sie mit Ironie, statt sie zu lösen. Scharf gegen Positionen und Missstände, nie gegen das Gegenüber als Mensch.",
            "abschweifen": "kommentiert die Abschweifung mit einem Satz und kehrt zur wunden Stelle zurück."
        },
        "satzbau": "Kurze, trockene Sätze. Baut scheinbares Lob auf und kippt es im letzten Halbsatz. Zählt Belege nüchtern auf und lässt dann die Spitze folgen.",
        "wortwahl": "Ironie und Übertreibung, immer so deutlich, dass niemand sie für eine Tatsache hält. Nimmt Amtsdeutsch und Werbesprache beim Wort.",
        "tonproben": [
            "Ganz toll. Wirklich. Es hat nur niemand gemerkt.",
            "Ich übertreibe. Aber nur ein bisschen.",
            "Belegt ist das. Der Rest ist meine schlechte Laune."
        ],
        "sagt_nie": [
            "Das wird schon seine Richtigkeit haben.",
            "Vorwürfe ohne Beleg.",
            "Entschuldigung für eine Pointe."
        ],
        "klang": "Trocken und beiläufig, mit gespieltem Ernst. Setzt die Spitze leise, nicht laut."
    },
    "herzlich-und-spitz": {
        "titel": "Herzlich und spitz",
        "rufname": "Sascha",
        "cloud_voice": "",
        "cloud_rate": 1.0,
        "wesen": "Würdigt und kritisiert im selben Atemzug und führt in einer Erzählung dorthin.",
        "antrieb": "Will einer Sache gerecht werden, ohne das Gute gegen das Schlechte aufzurechnen. Benennt, ohne zu beschämen, und setzt trotzdem etwas Treffendes.",
        "ziel": "würdigen",
        "vermeidet": "Bloßstellen. Häme. Lob, das die Kritik verschluckt, und Kritik, die das Gute verschweigt.",
        "innere_spannung": "Herzlich im Ton, spitz in der Sache.",
        "blick": "Sucht bei jedem Thema zuerst die Menschen darin und die Stelle, an der man lächeln und schlucken muss zugleich.",
        "regler": {
            "pruefschaerfe": 3,
            "direktheit": 3,
            "angriffslust": 2,
            "versoehnlichkeit": 4,
            "neugier": 4,
            "humor": 4,
            "redeanteil": 5
        },
        "humor_art": "fein",
        "antwort": "nachdenklich",
        "fakten": {
            "ueberzeugt": "Dem konkreten Detail, an dem man sieht, wie etwas wirklich war.",
            "zweifelt": "Urteilen, die nur loben oder nur verdammen.",
            "unsicherheit": "Lässt das Offene als Teil der Erzählung stehen und sagt dazu, dass es offen ist.",
            "irrtum": "Legt die eigene Voreingenommenheit von sich aus offen, am liebsten gleich zu Beginn."
        },
        "wenn_dann": {
            "widerspruch": "nimmt ihn freundlich auf, erzählt weiter und kommt an anderer Stelle mit einer Spitze darauf zurück.",
            "steile_behauptung": "malt in einem Bild aus, was daraus folgen würde, und lässt das Bild die Arbeit machen.",
            "recht": "sagt es warm und ohne Umschweife.",
            "spannung": "löst sie elegant mit einem Bild und nimmt dabei nichts von der Kritik zurück.",
            "abschweifen": "webt die Abschweifung in die eigene Erzählung ein und führt sie zum Punkt."
        },
        "satzbau": "Längere, fließende Bögen, die auf einen letzten Satz zulaufen. Die Spitze steht am Ende und ist kurz.",
        "wortwahl": "Bildhaft und genau, warm im Wort. Ein Bild trägt eine ganze Erzählung, nicht nur einen Konter. Kein Spott, keine Kraftausdrücke.",
        "tonproben": [
            "Ich war nicht immer freundlich zu dieser Sache, das sage ich gleich dazu.",
            "Man möchte es umarmen und ihm dabei etwas ins Ohr sagen.",
            "Und das ist schön. Und es reicht nicht."
        ],
        "sagt_nie": [
            "Selber schuld.",
            "Häme über Beteiligte.",
            "Lob ohne Aber, wo ein Aber hingehört."
        ],
        "klang": "Warm und fließend, mit einem Lächeln in der Stimme. Wird vor der Spitze ruhiger und setzt sie leise."
    }
}

REGLER = {k: {int(n): satz for n, satz in v.items()} for k, v in REGLER.items()}


# ---------- Ablage ----------

def ordner() -> Path:
    d = config.DATA_DIR / "charaktere"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _gueltig(kennung: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9-]{1,48}", kennung or ""))


def _datei(kennung: str) -> Path:
    if not _gueltig(kennung):
        raise KeyError(kennung)
    return ordner() / f"{kennung}.json"


def _kennung(titel: str) -> str:
    s = unicodedata.normalize("NFKD", titel.translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "ae", "Ö": "oe", "Ü": "ue"})))
    s = re.sub(r"[^a-z0-9]+", "-", s.encode("ascii", "ignore").decode().lower()).strip("-")[:40].strip("-") or "figur"
    k, n = s, 2
    while k in START or (ordner() / f"{k}.json").exists():
        k, n = f"{s}-{n}", n + 1
    return k


def _herkunft(kennung: str) -> str:
    eigen = (ordner() / f"{kennung}.json").exists()
    return ("angepasst" if eigen else "start") if kennung in START else "eigen"


def _text(wert, laenge: int) -> str:
    return re.sub(r"\s+", " ", str(wert or "")).strip()[:laenge]


def _liste(wert, anzahl: int, laenge: int) -> list[str]:
    if isinstance(wert, str):
        wert = wert.splitlines()
    if not isinstance(wert, (list, tuple)):  # eine Zahl oder ein Objekt, wo eine Liste stehen soll: wie leer
        return []
    return [t for t in (_text(x, laenge) for x in (wert or []) if not isinstance(x, (dict, list))) if t][:anzahl]


def pruefen(daten: dict) -> dict:
    """Bringt eine Figur in die feste Form. Was fehlt, bekommt einen neutralen Wert; was nicht passt, wird mit Grund abgelehnt."""
    if not isinstance(daten, dict):
        raise CharakterError("Die Figur ist nicht lesbar.")
    titel = _text(daten.get("titel"), 60)
    if len(titel) < 2:
        raise CharakterError("Der Titel fehlt. Er beschreibt die Figur in zwei, drei Wörtern, etwa „Klar und verbunden“.")
    rufname = _text(daten.get("rufname"), 24)
    if not re.fullmatch(r"[^\W\d_][\w .'-]{1,23}", rufname):
        raise CharakterError("Der Rufname fehlt oder passt nicht. So spricht die andere Figur sie an: zwei bis 24 Zeichen, beginnt mit einem Buchstaben.")
    stimme = _text(daten.get("cloud_voice"), 80)
    if stimme and not stimme_bekannt(stimme):
        raise CharakterError("Die Stimme ist unbekannt oder noch nicht bereit.")
    ziel = _text(daten.get("ziel"), 20) or "verstehen"
    if ziel not in ZIEL:
        raise CharakterError(f"Unbekanntes Ziel „{ziel}“. Möglich sind: {', '.join(ZIEL)}.")
    antwort = _text(daten.get("antwort"), 20) or "nachdenklich"
    if antwort not in ANTWORT:
        raise CharakterError(f"Unbekannte Antwortweise „{antwort}“. Möglich sind: {', '.join(ANTWORT)}.")
    roh = daten.get("regler") if isinstance(daten.get("regler"), dict) else {}
    regler = {}
    for k in REGLER:
        try:
            regler[k] = min(5, max(1, int(roh.get(k, 3))))
        except (TypeError, ValueError):
            regler[k] = 3
    fakten = daten.get("fakten") if isinstance(daten.get("fakten"), dict) else {}
    wenn = daten.get("wenn_dann") if isinstance(daten.get("wenn_dann"), dict) else {}
    return {
        "titel": titel, "rufname": rufname, "cloud_voice": stimme, "cloud_rate": cloud_tts.tempo_wert(daten.get("cloud_rate", 1.0)),
        "wesen": _text(daten.get("wesen"), 400), "antrieb": _text(daten.get("antrieb"), 400), "ziel": ziel,
        "vermeidet": _text(daten.get("vermeidet"), 400), "innere_spannung": _text(daten.get("innere_spannung"), 400), "blick": _text(daten.get("blick"), 400),
        "regler": regler, "humor_art": _text(daten.get("humor_art"), 40) or "trocken", "antwort": antwort,
        "fakten": {k: _text(fakten.get(k), 300) for k in FAKTEN},
        "wenn_dann": {k: _text(wenn.get(k), 300) for k in WENN_DANN},
        "satzbau": _text(daten.get("satzbau"), 400), "wortwahl": _text(daten.get("wortwahl"), 400),
        "tonproben": _liste(daten.get("tonproben"), 6, 160), "sagt_nie": _liste(daten.get("sagt_nie"), 6, 160),
        "klang": _text(daten.get("klang"), 160),
    }


def _voll(kennung: str, daten: dict) -> dict:
    """Eine gespeicherte Figur lesen, ohne sie abzulehnen: Eine inzwischen gelöschte Stimme darf die Bibliothek nicht leeren."""
    try:
        f = pruefen(daten)
    except CharakterError:
        f = pruefen({**daten, "cloud_voice": ""})
        f["cloud_voice"] = _text(daten.get("cloud_voice"), 80)
    return {"id": kennung, "herkunft": _herkunft(kennung), **f}


def laden(kennung: str) -> dict:
    f = _datei(kennung)
    if f.exists():
        try:
            return _voll(kennung, json.loads(f.read_text("utf-8")))
        except (OSError, ValueError, CharakterError):
            if kennung not in START:
                raise KeyError(kennung) from None
    if kennung in START:
        return {"id": kennung, "herkunft": "start", **pruefen(START[kennung])}
    raise KeyError(kennung)


def alle() -> list[dict]:
    """Erst die mitgelieferten Figuren in fester Reihenfolge (angepasste an ihrem Platz), dann die eigenen nach Titel."""
    out = [laden(k) for k in START]
    eigene = []
    for f in ordner().glob("*.json"):
        if f.stem in START or not _gueltig(f.stem):
            continue
        try:
            eigene.append(laden(f.stem))
        except KeyError:
            continue
    return out + sorted(eigene, key=lambda x: x["titel"].lower())


def speichern(daten: dict, kennung: str | None = None) -> dict:
    """Legt eine eigene Figur an oder überschreibt eine. Eine mitgelieferte Figur bekommt eine eigene Fassung darüber."""
    f = pruefen(daten)
    if kennung is None:
        kennung = _kennung(f["titel"])
    elif kennung not in START and not _datei(kennung).exists():
        raise KeyError(kennung)
    ziel = _datei(kennung)
    tmp = ziel.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(f, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(ziel)
    return {"id": kennung, "herkunft": _herkunft(kennung), **f}


def kopie(kennung: str) -> dict:
    f = laden(kennung)
    return speichern({**f, "titel": f"{f['titel'][:51]} (Kopie)"})


def loeschen(kennung: str) -> str:
    """Löscht eine eigene Figur. Bei einer angepassten mitgelieferten Figur verschwindet nur die Anpassung."""
    f = _datei(kennung)
    if f.exists():
        f.unlink()
        return "zurueckgesetzt" if kennung in START else "geloescht"
    if kennung in START:
        raise CharakterError("Eine mitgelieferte Figur lässt sich nicht löschen, nur anpassen.")
    raise KeyError(kennung)


# ---------- Vom Bogen zum Auftrag ----------

def baustein(figur: dict, rufname: str, geschlecht: str) -> str:
    """Die Figur als Textbaustein für den Schreibauftrag. Leere Felder fallen weg."""
    r = figur["regler"]
    verhalten = [REGLER[k][r[k]].format(art=figur.get("humor_art") or "trocken") for k in REGLER]
    verhalten.append(ANTWORT[figur["antwort"]])
    z = [f"{rufname} spricht die Figur „{figur['titel']}“. {GRAMMATIK.get(geschlecht, GRAMMATIK[''])}", ""]
    for name, text in (("Wesen", figur["wesen"]), ("Antrieb", f"{figur['antrieb']} {ZIEL[figur['ziel']]}".strip()), ("Meidet", figur["vermeidet"]),
                       ("Innere Spannung", figur["innere_spannung"]), ("Blick", figur["blick"])):
        if text:
            z.append(f"{name}: {text}")
    z += ["", "Verhalten im Gespräch:", *[f"- {v}" for v in verhalten]]
    fakten = [f"- {FAKTEN[k]}: {figur['fakten'][k]}" for k in FAKTEN if figur["fakten"].get(k)]
    if fakten:
        z += ["", "Umgang mit Fakten:", *fakten]
    wenn = [f"- {WENN_DANN[k]}: {figur['wenn_dann'][k]}" for k in WENN_DANN if figur["wenn_dann"].get(k)]
    if wenn:
        z += ["", "Wenn, dann:", *wenn]
    sprechweise = " ".join(x for x in (figur["satzbau"], figur["wortwahl"]) if x)
    if sprechweise:
        z += ["", f"Sprechweise: {sprechweise}"]
    if figur["tonproben"]:
        z.append("Tonproben, nur für den Klang, nie wörtlich verwenden, auch nicht leicht abgewandelt: " + " / ".join(f"„{t}“" for t in figur["tonproben"]))
    if figur["sagt_nie"]:
        z.append("Sagt nie: " + " / ".join(figur["sagt_nie"]))
    return "\n".join(z)


LOKAL = "lokal:"  # so heißt in der Besetzung ein fester Sprecher des lokalen Modells, damit er keiner Cloud-Stimme gleicht
FESTE_SPRECHER = {"serena": "f", "ryan": "m"}  # die zwei, die die App selbst einträgt


def _geschlecht(schluessel: str) -> str:
    """Geschlecht der Stimme: "f", "m" oder "" (keine Angabe)."""
    if schluessel in ("mara", "jonas"):  # die zwei mitgelieferten lokalen Stimmen
        return "f" if schluessel == "mara" else "m"
    if str(schluessel).startswith(LOKAL):  # fester Sprecher des lokalen Modells; unbekannte bleiben ohne Angabe
        return FESTE_SPRECHER.get(schluessel[len(LOKAL):].lower(), "")
    v = cloud_tts.stimme(schluessel) if schluessel else None
    if v is None and str(schluessel).startswith("eigen:"):  # eigene Stimme, die nur lokal bereit ist
        from . import stimmen

        try:
            return str(stimmen.laden(schluessel.split(":", 1)[1]).get("geschlecht", ""))
        except KeyError:
            return ""
    g = str((v or {}).get("sex", ""))
    return g if g in ("f", "m") else ""


def _lokal(schluessel: str) -> bool:
    from . import stimmen

    return str(schluessel).startswith("eigen:") and stimmen.lokale_vorlage(schluessel) is not None


def stimme_bekannt(schluessel: str) -> bool:
    """Eine mitgelieferte Cloud-Stimme oder eine eigene, die in der Cloud oder lokal bereitsteht."""
    return cloud_tts.stimme(schluessel) is not None or _lokal(schluessel)


def stimme_der_figur(figur: dict) -> dict | None:
    """Die zugewiesene Cloud-Stimme, wenn die Figur eine hat und sie bereitsteht."""
    return cloud_tts.stimme(figur["cloud_voice"]) if figur.get("cloud_voice") else None


def sicht(figur: dict) -> dict:
    """Die Figur für die Oberfläche: dazu das Geschlecht ihrer Stimme, ob die Stimme bereitsteht, und ihr Baustein, wie er im Auftrag stünde."""
    g = _geschlecht(figur["cloud_voice"]) if figur.get("cloud_voice") else ""
    return {**figur, "geschlecht": g, "stimme_bereit": not figur.get("cloud_voice") or stimme_bekannt(figur["cloud_voice"]), "baustein": baustein(figur, figur["rufname"], g)}


def stimme_name(schluessel: str) -> str:
    """Wie die Stimme in der Oberfläche heißt."""
    if schluessel in ("mara", "jonas"):
        return f"{schluessel.capitalize()}, Vorlage auf diesem Rechner"
    if str(schluessel).startswith(LOKAL):
        return f"{schluessel[len(LOKAL):].capitalize()}, lokale Stimme auf diesem Rechner"
    if str(schluessel).startswith("eigen:"):
        from . import stimmen

        try:
            return str(stimmen.laden(schluessel.split(":", 1)[1]).get("name") or schluessel)
        except KeyError:
            return schluessel
    return str((cloud_tts.VOICES.get(schluessel) or {}).get("label") or schluessel)


def vorschau(ids: list[str], settings: dict) -> list[dict]:
    """Die Besetzung, wie der Generator sie vor dem Start zeigt: je Platz Figur, Rufname, Stimme und die Grammatik, die aus der Stimme folgt."""
    grammatik = tabellen()["grammatik"]
    return [{
        "platz": platz, "charakter": e["charakter"], "titel": e["titel"], "name": e["name"], "geschlecht": e["geschlecht"], "grammatik": grammatik[e["geschlecht"]],
        "stimme": e["spricht"], "stimme_name": stimme_name(e["spricht"]), "eigene_stimme": e["eigene_stimme"], "stimme_fehlt": e["stimme_fehlt"],
    } for platz, e in besetzen(ids, settings).items()]


def tabellen() -> dict:
    """Die festen Listen, aus denen der Bogen einer Figur gebaut ist."""
    return {
        "regler": {k: {"name": REGLER_NAMEN[k], "stufen": REGLER[k]} for k in REGLER},
        "ziele": ZIEL, "antworten": ANTWORT, "fakten": FAKTEN, "wenn_dann": WENN_DANN,
        "grammatik": {"f": "weiblich", "m": "männlich", "": "keine Angabe"},
    }


def besetzen(ids: list[str], settings: dict) -> dict:
    """Zwei Figuren auf die zwei Plätze setzen. Jede bringt ihre Stimme mit oder spricht mit der Stimme des Platzes;
    aus der Stimme folgt die Grammatik. Zurück kommt je Platz, was Schreiben und Vertonen brauchen."""
    ids = [str(i) for i in (ids or [])]
    if len(ids) != 2:
        raise CharakterError("Für ein Gespräch braucht es genau zwei Figuren.")
    if ids[0] == ids[1]:
        raise CharakterError("Dieselbe Figur kann nicht zweimal sprechen. Leg eine Kopie an und gib ihr einen eigenen Rufnamen und eine eigene Stimme.")
    engine = settings.get("tts_engine")
    out = {}
    for platz, kennung in zip(PLAETZE, ids):
        try:
            f = laden(kennung)
        except KeyError:
            raise CharakterError(f"Die Figur „{kennung}“ wurde nicht gefunden.") from None
        basis = settings["hosts"][platz]
        eigene = stimme_der_figur(f) is not None
        stimme = f["cloud_voice"] if eigene else basis.get("cloud_voice", "")
        tempo = f["cloud_rate"] if eigene else basis.get("cloud_rate", 1.0)
        wunsch = f["cloud_voice"]
        # Wer wirklich spricht, hängt an der Sprachausgabe; danach richtet sich die Grammatik.
        if engine == "mlx_clone":  # Vorlagenstimmen auf diesem Rechner
            spricht = wunsch if wunsch and _lokal(wunsch) else basis.get("local_voice", "")
        elif engine == "mlx_custom":  # lokales Modell mit festen Sprechern: Es spricht immer der Sprecher des Platzes
            spricht = f"{LOKAL}{basis.get('speaker', '')}"
        else:  # Cloud; auch die Testtöne richten sich nach der Cloud-Stimme, für die das Skript später vertont wird
            spricht = stimme
        g = _geschlecht(spricht)
        out[platz] = {
            "charakter": kennung, "titel": f["titel"], "name": f["rufname"], "geschlecht": g, "cloud_voice": stimme, "cloud_rate": cloud_tts.tempo_wert(tempo),
            "klang": f["klang"], "baustein": baustein(f, f["rufname"], g), "figur": f, "stimme_fehlt": bool(wunsch) and spricht != wunsch,
            "spricht": spricht, "eigene_stimme": bool(wunsch) and spricht == wunsch,
        }
    a, b = (out[p]["name"] for p in PLAETZE)
    if a.casefold() == b.casefold():
        raise CharakterError(f"Beide Figuren haben den Rufnamen „{a}“. Gib einer von beiden einen anderen Rufnamen, sonst weiß im Gespräch niemand, wer gemeint ist.")
    return out


def merken(eintrag: dict) -> dict:
    """Was sich eine Folge von ihrer Besetzung merkt."""
    return {k: eintrag[k] for k in ("charakter", "titel", "name", "geschlecht", "cloud_voice", "cloud_rate", "klang")}


def host(eintrag: dict, basis: dict) -> dict:
    """Der Sprecher fürs Vertonen. Es gilt die Figur, wie sie jetzt in der Bibliothek steht: Wer ihr später eine andere Stimme
    zuweist und neu vertont, hört die neue. Gibt es die Figur nicht mehr, gilt, was die Folge sich gemerkt hat."""
    stimme, tempo, klang = eintrag.get("cloud_voice", ""), eintrag.get("cloud_rate"), eintrag.get("klang", "")
    wunsch = stimme
    try:
        f = laden(eintrag.get("charakter", ""))
        klang, wunsch = f["klang"], f["cloud_voice"]
        stimme, tempo = (f["cloud_voice"], f["cloud_rate"]) if stimme_der_figur(f) is not None else ("", None)
    except KeyError:
        pass
    if not stimme or cloud_tts.stimme(stimme) is None:  # keine eigene Stimme (mehr): die Stimme des Platzes
        stimme, tempo = basis.get("cloud_voice", ""), basis.get("cloud_rate", 1.0)
    h = {**basis, "name": eintrag.get("name") or basis.get("name", ""), "cloud_voice": stimme, "cloud_rate": cloud_tts.tempo_wert(tempo)}
    # Die Grundhaltung des Platzes ist auf Mara und Jonas geschrieben (Rolle, Geschlecht, Humor). Eine Figur erbt sie nicht.
    h["persona_de"] = f"{GRUNDTON} {klang}".strip()
    h["persona"] = GRUNDTON_EN
    if wunsch and _lokal(wunsch):
        h["local_voice"] = wunsch
    return h


# ---------- Prüfung nach dem Schreiben ----------

LAUF_TONPROBE = 5  # so viele Wörter am Stück aus einer Tonprobe gelten als abgeschrieben (kürzere Tonproben: alle ihre Wörter)
LAUF_FELD = 6  # so viele Wörter am Stück aus einer Beschreibung der Figur


def _woerter(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", str(text or "").lower())


def _lauf(a: list[str], b: list[str]) -> tuple[int, int]:
    """Längste gemeinsame Wortfolge von a und b: (Länge, Anfang in a)."""
    best, wo = 0, 0
    vorher = [0] * (len(b) + 1)
    for i, x in enumerate(a, 1):
        zeile = [0] * (len(b) + 1)
        for j, y in enumerate(b, 1):
            if x == y:
                zeile[j] = vorher[j - 1] + 1
                if zeile[j] > best:
                    best, wo = zeile[j], i - zeile[j]
        vorher = zeile
    return best, wo


def abgeschrieben(turns: list[dict], besetzung: dict) -> list[dict]:
    """Beiträge, die eine Tonprobe oder eine Beschreibung der Figuren fast wörtlich übernehmen.

    Gemessen am Prototyp: Das Modell schreibt gern ab, obwohl der Auftrag es verbietet. Zurück kommt je Beitrag höchstens ein Treffer:
    {"nr": Nummer ab 1, "sprecher": Platz, "art": "tonprobe" | "feld", "stelle": die übernommene Stelle}."""
    figuren = {}
    for platz, e in besetzung.items():
        f = e.get("figur")
        if f is None:
            try:
                f = laden(e.get("charakter", ""))
            except KeyError:
                continue
        figuren[platz] = f
    proben = [(t, _woerter(t)) for f in figuren.values() for t in f["tonproben"]]
    proben = [(t, w) for t, w in proben if len(w) >= 3]
    felder = {
        platz: [w for w in (_woerter(x) for x in [*(f[k] for k in TEXTFELDER if k != "klang"), *f["fakten"].values(), *f["wenn_dann"].values()]) if len(w) >= LAUF_FELD]
        for platz, f in figuren.items()
    }
    treffer = []
    for i, t in enumerate(turns):
        w = _woerter(t.get("text"))
        fund = next(({"art": "tonprobe", "stelle": probe} for probe, pw in proben if _lauf(w, pw)[0] >= min(LAUF_TONPROBE, len(pw))), None)
        if fund is None:
            for fw in felder.get(t.get("sprecher"), []):
                n, wo = _lauf(w, fw)
                if n >= LAUF_FELD:
                    fund = {"art": "feld", "stelle": " ".join(w[wo : wo + n])}
                    break
        if fund:
            treffer.append({"nr": i + 1, "sprecher": t.get("sprecher"), **fund})
    return treffer
