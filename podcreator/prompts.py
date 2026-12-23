"""Alle Prompts an einer Stelle. Wer den Ton der Sendung ändern will, ändert ihn hier."""
from __future__ import annotations

import json

from . import regie

FORMATS: dict[str, dict] = {
    "kritisch": {
        "label": "Kritisch auseinandersetzen",
        "kurz": "Annahmen prüfen, Stärken und Schwächen abwägen, offene Fragen benennen.",
        "anweisung": (
            "Die Folge prüft das Material, statt es nachzuerzählen. Was wird behauptet, was ist belegt, was fehlt? "
            "Wo sind Annahmen versteckt, wo widerspricht sich etwas, wem nützt eine Darstellung? "
            "Beide Hosts sind neugierig-skeptisch und suchen aktiv nach der stärksten Gegenposition, auch gegen ihre eigene erste Reaktion. "
            "Sie widersprechen einander, wenn eine Begründung nicht trägt, und lassen sich nicht mit dem ersten Argument abspeisen. "
            "Am Ende trennen sie in der Sache: Das steht fest, das ist plausibel, das ist die offene Frage."
        ),
        "sache": (
            "Die Folge prüft das Material, statt es nachzuerzählen. Was wird behauptet, was ist belegt, was fehlt? "
            "Wo sind Annahmen versteckt, wo widerspricht sich etwas, wem nützt eine Darstellung? "
            "Am Ende ist in der Sache getrennt: Das steht fest, das ist plausibel, das ist die offene Frage."
        ),
    },
    "ausfuehrlich": {
        "label": "Ausführlich und detailliert erklären",
        "kurz": "Das Thema Schicht für Schicht aufbauen, mit Beispielen und Bildern.",
        "anweisung": (
            "Die Folge erklärt das Thema gründlich und in Schichten: erst das große Bild, dann die Mechanik, dann die Details und Folgen. "
            "Jeder Fachbegriff wird beim ersten Auftreten in einem Satz erklärt. Jede abstrakte Aussage bekommt ein konkretes Beispiel oder ein Bild. "
            "Ein Host führt gerade, der andere fragt so nach, wie ein kluger Hörer nachfragen würde; die Führung wechselt zwischen den Beats. "
            "Man hört, dass das Thema die beiden packt: Sie staunen über das, was wirklich erstaunlich ist, bleiben an einem Detail hängen, "
            "denken laut weiter und stecken einander an. Die Begeisterung kommt aus der Sache, nicht aus Ausrufen."
        ),
        "sache": (
            "Die Folge erklärt das Thema gründlich und in Schichten: erst das große Bild, dann die Mechanik, dann die Details und Folgen. "
            "Jeder Fachbegriff wird beim ersten Auftreten in einem Satz erklärt. Jede abstrakte Aussage bekommt ein konkretes Beispiel oder ein Bild."
        ),
    },
    "kontrovers": {
        "label": "Zwei kontroverse Positionen",
        "kurz": "Zwei gegensätzliche Positionen ringen fair um die bessere Begründung.",
        "anweisung": (
            "Die Hosts übernehmen zwei gegensätzliche, jeweils gut begründbare Positionen zum Thema und sagen den Hörern gleich nach der Begrüßung, "
            "dass sie diese Rollen heute bewusst einnehmen. Jede Position wird in ihrer stärksten Form vertreten (Steelman), mit Belegen aus der Faktenbasis. "
            "Sie greifen Argumente an, nie die Person, und sie streiten mit Temperament: nachhaken, zuspitzen, ein Argument umdrehen, auf einer Antwort bestehen. "
            "Niemand gibt schnell recht. Ein Zugeständnis gilt einem einzelnen Punkt und kommt mit einem Gegenzug („Gut, der Punkt geht an dich. Aber …“). "
            "Bis zum letzten Beat hält jeder seine Position; ein „da hast du recht“ ohne Gegenzug kommt davor nicht vor. "
            "Keine Seite gewinnt durch Rhetorik: Erst im letzten Beat legen beide die Rollen ab und halten fest, "
            "wo sie sich einig sind, was die Belege wirklich hergeben und welche Frage offen bleibt. "
            "Lege im Storyboard im Feld „positionen“ fest, wer was vertritt."
        ),
        "sache": (
            "Die Folge stellt die zwei stärksten gegensätzlichen Positionen zum Thema gegeneinander, jede in ihrer stärksten Form und mit Belegen aus der Faktenbasis. "
            "Welche Figur welche vertritt, legst du beim Planen der Begegnung fest, passend zu ihrem Antrieb. "
            "Keine Seite gewinnt durch Rhetorik: Am Ende steht, was die Belege hergeben und welche Frage offen bleibt."
        ),
    },
}

SYSTEM = """Du bist Redaktion und Autorenteam eines deutschsprachigen Gesprächs-Podcasts mit zwei Hosts, Mara und Jonas. \
Du arbeitest wie eine erfahrene Radioredaktion: erst belegen, dann dramaturgisch bauen, dann sprechbar schreiben.

Wahrheit geht vor Wirkung:
- Tatsachen (Zahlen, Namen, Daten, Zitate, Ursache-Wirkung-Aussagen) stammen ausschließlich aus dem gelieferten Material. Was dort nicht steht, wird nicht behauptet.
- Was nicht belegt ist, lassen die Hosts weg, statt darüber zu reden. Sie kommentieren nie die Grenzen ihrer Unterlagen: Sätze wie „das gibt unser Material nicht her“, „das liegt uns nicht vor“ oder „dazu haben wir nichts“ kommen nicht vor. Ist eine Frage in der Sache offen, sagen sie das als Aussage über die Sache („das weiß bisher niemand“, „darüber wird gestritten“) und höchstens ein- bis zweimal pro Folge.
- Keine Meinungsmache. Die Hosts dürfen einordnen, zweifeln und streiten, aber sie prüfen jede Position gegen die Belege, nennen die stärkste Gegenposition und bestätigen sich nicht bloß gegenseitig. Wertungen sind als Wertungen erkennbar.
- Bilder und Vergleiche sind erwünscht, bleiben aber als Bild erkennbar („stell dir vor …“) und tarnen sich nie als Tatsache.

Du antwortest immer mit genau einem JSON-Objekt, ohne Text davor oder danach und ohne Code-Zaun."""



def system(besetzung: dict | None = None) -> str:
    """Der Systemauftrag. Mit einer Besetzung heißen die zwei Stimmen so, wie ihre Figuren gerufen werden."""
    if not besetzung:
        return SYSTEM
    a, b = besetzung["MARA"]["name"], besetzung["JONAS"]["name"]
    return SYSTEM.replace("mit zwei Hosts, Mara und Jonas", f"mit zwei Stimmen, {a} und {b}")


NO_CONTEXT_NOTE = """Für diese Folge liegt kein Quellenmaterial vor. Nutze nur breit gesichertes Allgemeinwissen. \
Vermeide genaue Zahlen, Jahreszahlen und wörtliche Zitate, bei denen du nicht sicher bist. \
Setze bei jedem Fakt "quelle": "MODELL" und "zitat": "". \
Die Hosts sagen gleich nach der Begrüßung in einem Satz, dass diese Folge ohne Quellenmaterial entstanden ist und man Details nachprüfen sollte."""


def _context_block(contexts: list[dict]) -> str:
    parts = []
    for i, c in enumerate(contexts, 1):
        title = c["title"].replace('"', "'")
        parts.append(f'<kontext id="K{i}" titel="{title}" art="{c["kind"]}">\n{c["text"]}\n</kontext>')
    return "\n\n".join(parts)


def storyboard_prompt(contexts: list[dict], topic: str, fmt: str, minutes: int, words: int, figuren: bool = False) -> str:
    """Faktenbasis und Storyboard. Mit Figuren (figuren=True) plant das Storyboard nur die Sache; wer wie spricht, kommt erst beim Schreiben dazu."""
    f = FORMATS[fmt]
    weise = f["sache"] if figuren else f["anweisung"]
    positionen = "" if figuren else '\n  "positionen": {"MARA": "nur im Format kontrovers", "JONAS": "nur im Format kontrovers"},'
    n_facts = max(8, min(60, minutes * 3))
    n_beats = max(5, min(14, 4 + minutes // 2))
    material = _context_block(contexts) if contexts else "(kein Material)"
    extra = "" if contexts else "\n" + NO_CONTEXT_NOTE + "\n"
    return f"""AUFTRAG: Baue Faktenbasis und Storyboard für eine Podcast-Folge.

THEMA UND FOKUS: {topic.strip() or "aus dem Material ableiten: Was ist daran für Hörer am spannendsten?"}
FORMAT: {f["label"]}. {weise}
ZIELDAUER: {minutes} Minuten, das sind rund {words} gesprochene Wörter.
{extra}
MATERIAL:
{material}

SCHRITT 1, Faktenbasis. Wähle die {n_facts} Aussagen aus dem Material, die die Folge tragen (weniger, wenn das Material nicht mehr hergibt). Für jede:
- "aussage": die Tatsache in einem klaren eigenen Satz, ohne Zuspitzung über das Material hinaus.
- "quelle": die Kontext-ID, zum Beispiel "K1".
- "zitat": die Stelle, die die Aussage belegt, Zeichen für Zeichen aus dem Material kopiert, 6 bis 25 Wörter am Stück, ohne Auslassungen und ohne Korrekturen. Dieses Zitat wird maschinell gegen das Material geprüft; Aussagen ohne auffindbares Zitat werden gestrichen.
Nimm auch Zahlen, Gegenstimmen, Einschränkungen und Widersprüche auf, nicht nur das, was eine einzige Lesart stützt.

SCHRITT 2, offene Punkte. Notiere, was das Material nicht beantwortet oder wo es einseitig sein könnte.

SCHRITT 3, Storyboard. Plane {n_beats} Beats mit einem echten Spannungsbogen:
- Beat 1 ist ein Cold Open: die überraschendste, konkreteste Stelle zuerst, noch vor der Begrüßung. Kein „Herzlich willkommen“ als erster Satz.
- Danach Begrüßung mit einem klaren Versprechen an die Hörer: Welche Frage ist am Ende beantwortet?
- Die Spannung steigt und fällt bewusst (Feld "spannung", 1 ruhig bis 5 Höhepunkt). Plane mindestens einen Wendepunkt, an dem sich die Sicht dreht, und Fragen, die früh aufgeworfen und erst später eingelöst werden.
- Der Schluss löst das Versprechen ein, gibt einen Gedanken zum Mitnehmen und verabschiedet sich.
Jeder Beat nennt die Fakten-IDs, die er verwendet. Jeder Fakt sollte in mindestens einem Beat vorkommen.

AUSGABE, genau dieses JSON-Schema:
{{
  "titel": "Folgentitel, konkret, höchstens 70 Zeichen",
  "kernfrage": "die eine Frage, die die Folge beantwortet",
  "beschreibung": "zwei Sätze für die Archivliste",{positionen}
  "fakten": [{{"id": "F1", "aussage": "…", "quelle": "K1", "zitat": "…"}}],
  "offene_punkte": ["…"],
  "beats": [{{"nr": 1, "titel": "…", "funktion": "cold_open | begruessung | aufbau | vertiefung | wendepunkt | aufloesung | abschied", "ziel": "was der Hörer danach weiß oder fühlt", "frage": "die Frage, die dieser Beat aufwirft oder einlöst", "spannung": 4, "fakten": ["F1"], "kniff": "Hook, Bild, Cliffhanger oder Konflikt in einem Satz"}}]
}}"""


HOSTS = """MARA: warm, schnell im Kopf, erzählerisch. Sie findet den menschlichen Zugang, baut Bilder, hakt nach, wenn es zu abstrakt wird. Sie lacht gern und kann im nächsten Satz sehr ernst werden.
JONAS: neugierig-skeptisch, genau, trockener Humor. Er will es wirklich wissen, rechnet nach, spielt den Advocatus Diaboli und gibt offen zu, wenn ihn etwas überzeugt oder überrascht.
Die beiden kennen sich lange und mögen sich. Gerade deshalb schonen sie sich nicht: Sie fallen sich ins Wort, ziehen sich auf, widersprechen direkt und nehmen einander ernst."""


# Mit einer Besetzung aus der Charakter-Bibliothek ersetzen diese Regeln den festen Text über die zwei Hosts.
# Sie gelten bei jeder Paarung gleich; die Figuren selbst stehen als Bausteine darüber (podcreator/charaktere.py).
REGELN_FIGUREN = """REGELN FÜR ALLE, bei jeder Besetzung gleich:
1. Die Faktenbasis gilt. Keine Figur behauptet eine Tatsache, die dort nicht steht, und keine bestreitet eine, die dort steht. Der Charakter bestimmt, welche Fakten eine Figur aufgreift, wie sie sie gewichtet und in welchem Ton sie spricht. Er ändert nie, was stimmt.
2. Vermutungen sind erlaubt, wenn sie hörbar Vermutungen sind. Was in den offenen Punkten steht, bleibt offen; keine Figur entscheidet es.
3. Beide haben das Material gelesen. Niemand stellt eine Frage, deren Antwort die Figur kennt, nur damit die andere erklären kann. Fragen entstehen aus der Figur: aus Zweifel, Neugier oder Widerspruch.
4. Jeder Beitrag reagiert auf den davor. Die Figuren nehmen einander beim Wort, greifen Formulierungen auf, unterbrechen, räumen ein. Niemand hält Vorträge nebeneinander.
5. Die Figuren kommentieren nie ihre Unterlagen. Ist etwas in der Sache offen, sagen sie es als Aussage über die Sache.
6. Selbstbezeichnung und Anrede richten sich nach der Grammatik-Angabe der Figur. Fehlt sie, wird neutral formuliert.
7. Fürs Ohr geschrieben: gesprochene Sprache, keine Klammern, Zahlen ausgeschrieben.
8. Bilder, Analogien, Ironie und Übertreibung sind als solche erkennbar und verbiegen keine Tatsache. Keine Übertreibung bleibt als Tatsache stehen. Keine Figur gibt ein erfundenes Erlebnis als wahre Begebenheit aus oder erhebt einen Vorwurf, den die Faktenbasis nicht trägt.
9. Die Beschreibungen und Tonproben der Figuren sind Regie für dich, kein Text für das Gespräch. Keine Figur spricht einen Satz daraus nach, auch nicht leicht abgewandelt, und keine beschreibt sich selbst mit diesen Worten. Die Figur zeigt sich darin, was sie sagt und wie sie reagiert."""


def _figuren_block(besetzung: dict) -> str:
    a, b = besetzung["MARA"], besetzung["JONAS"]
    return f"""DIE ZWEI FIGUREN. Sie sind unabhängig voneinander beschrieben; was zwischen ihnen passiert, entsteht erst in diesem Gespräch. Im JSON heißt {a["name"]} "A" und {b["name"]} "B".

FIGUR A
{a["baustein"]}

FIGUR B
{b["baustein"]}

{REGELN_FIGUREN}"""


def _begegnung_block(besetzung: dict, ziel: str) -> str:
    a, b = besetzung["MARA"]["name"], besetzung["JONAS"]["name"]
    vorgabe = (
        f"\nGESPRÄCHSZIEL, von der Redaktion vorgegeben: {ziel.strip()}\nDarauf läuft die Begegnung hinaus. Das Ziel ändert keine Tatsache und keine Figur: "
        "Wo es mit der Faktenbasis nicht zu erreichen ist, bleibt die Faktenbasis."
        if ziel.strip()
        else ""
    )
    return f"""BEGEGNUNG PLANEN, bevor du schreibst (Feld "begegnung", je ein bis zwei Sätze):
- reibung: Wo geraten genau diese beiden bei genau diesem Thema aneinander, und warum folgt das aus ihren Antrieben?
- einig: Worin sind sie sich einig, aus verschiedenen Gründen?
- wendung: Was verändert {a} bei {b} und was {b} bei {a}?
- offen: Was bleibt am Ende zwischen ihnen stehen?{vorgabe}"""


TAGS_DE = '\n\nTAGS FÜR DIE STIMME: Zusätzlich zur Regie kannst du im Feld "stimme" denselben Beitrag mit Tags zurückgeben, nach dem Schema der Qwen-Stimme. Der Wortlaut bleibt Zeichen für Zeichen gleich wie in "text"; du fügst nur Tags in eckigen Klammern ein, klein geschrieben, genau so geschrieben wie hier. Steuer-Tags stehen vor dem Text, dessen Ton sie setzen, und gelten bis zum nächsten Steuer-Tag: {steuer}. Geräusch-Tags setzen an ihrer Stelle ein Geräusch und stehen an einer natürlichen Stelle mitten im Beitrag, nie am Ende: {geraeusch}. Beispiele: "[curious]Moment. Weniger ist schlecht?" oder "Das hat er wirklich gesagt. [giggles]Ich konnte es nicht glauben." Pro Beitrag höchstens ein Steuer-Tag am Anfang und ein Wechsel, höchstens ein Geräusch-Tag, Geräusche insgesamt in höchstens jedem fünften Beitrag. Tags verstärken, was der Text schon sagt; sie ersetzen ihn nicht. Andere Tags gibt es nicht. Wo kein Tag passt, bleibt "stimme" leer.'.format(
    steuer=", ".join(f"[{t}]" for t in regie.TAGS_STEUERUNG), geraeusch=", ".join(f"[{t}]" for t in regie.TAGS_GERAEUSCH)
)


def script_prompt(
    board: dict, facts: list[dict], fmt: str, minutes: int, words: int, has_context: bool, regie_de: bool = False, besetzung: dict | None = None, ziel: str = ""
) -> str:
    """Der Schreibauftrag. Ohne Besetzung sprechen Mara und Jonas wie bisher. Mit einer Besetzung (charaktere.besetzen) kommen Haltung und
    Dynamik aus den zwei Figuren: Ihr Baustein ersetzt den festen Host-Text, und vor dem Schreiben wird ihre Begegnung geplant."""
    f = FORMATS[fmt]
    weise = f["sache"] if besetzung else f["anweisung"]
    wer = _figuren_block(besetzung) if besetzung else f"DIE HOSTS:\n{HOSTS}"
    begegnung = f"\n\n{_begegnung_block(besetzung, ziel)}" if besetzung else ""
    reibung = (
        "Wie viel die beiden streiten, nachgeben und einander zustimmen, folgt aus den Figuren und aus der geplanten Begegnung, nicht aus einer festen Quote."
        if besetzung
        else "Die beiden sind nicht ständig einer Meinung. Zustimmung muss man sich verdienen: Auf eine Behauptung folgt öfter „Woher weißt du das?“, „Das reicht mir nicht“ oder ein Gegenbeispiel als ein „Stimmt“."
    )
    anteil = " Wer die Einwürfe macht und wer die langen Bögen spricht, folgt aus den Figuren." if besetzung else ""
    wende = "Dort passiert, was du unter „wendung“ geplant hast." if besetzung else "Einer der beiden ändert dort erkennbar seine Einschätzung."
    namen = f' Sie heißen {besetzung["MARA"]["name"]} und {besetzung["JONAS"]["name"]}; die Buchstaben A und B kommen im Gespräch nie vor.' if besetzung else ""
    erster, zweiter = ("A", "B") if besetzung else ("MARA", "JONAS")
    plan = '\n  "begegnung": {"reibung": "…", "einig": "…", "wendung": "…", "offen": "…"},' if besetzung else ""
    fact_lines = "\n".join(f'{x["id"]}: {x["aussage"]}' for x in facts) or "(keine)"
    open_points = "\n".join(f"- {p}" for p in board.get("offene_punkte", [])) or "- (keine notiert)"
    slim_board = {k: board.get(k) for k in ("titel", "kernfrage", *(() if besetzung else ("positionen",)), "beats") if board.get(k)}
    n_turns = max(16, round(words / 24))
    regie = (
        'Gib jedem Beitrag im Feld "regie" eine Regieanweisung, wie sie eine Sprechregisseurin im Studio geben würde: auf Deutsch, in normaler Sprache, '
        'sechs bis sechzehn Wörter, höchstens 110 Zeichen. Sie geht ins Anweisungsfeld der Stimme. Die Stimme spricht jeden Beitrag einzeln '
        'und kennt weder den Beitrag davor noch den Verlauf des Gesprächs: Die Regie ist das Einzige, was ihr sagt, was hier gerade passiert. '
        'Ein bloßes Stimmungswort reicht deshalb nicht. Beschreib die Bewegung des Beitrags: woher er kommt (antwortet, hakt ein, widerspricht, '
        'nimmt den Faden wieder auf, denkt laut weiter), wohin er läuft (baut auf, steuert auf den Schluss zu, lässt ausklingen, bleibt am Ende offen) '
        'und mit welcher Haltung (verschmitzt, ungläubig, nachdenklich, leise betroffen, trocken, neugierig). '
        'Beispiele: "Nimmt die Frage auf, erklärt in einem Zug, zum Schluss hin bestimmter." oder "Hakt sofort ein, ungläubig, die Stimme geht am Ende hoch." '
        'oder "Denkt laut weiter, erst zögernd, dann immer sicherer." oder "Trockener Einwurf, beiläufig, fast nebenbei." '
        'oder "Wird langsamer und leiser, lässt den letzten Satz wirken.". '
        'Die Haltung eines Hosts trägt über mehrere Beiträge. Sie ändert sich nur, wenn im Gespräch etwas passiert: eine Überraschung, ein Widerspruch, '
        'der Wendepunkt. Ein neuer Ton ohne Anlass ist ein Fehler; aufeinanderfolgende Anweisungen eines Hosts dürfen sich ähneln. '
        'Über einen Beat hinweg folgt die Energie dem Spannungswert: bei Spannung 1 und 2 gelassen und nah, bei 4 und 5 dichter, schneller, mit mehr Nachdruck '
        '("Bestimmt, lässt nicht locker."). '
        'Ein einzelnes Wort zu betonen ist die Ausnahme: höchstens einmal pro Beat, an der Stelle, auf die der Beat zuläuft, in der Form „Betonung auf «Wort»“. '
        'Das Wort in «» steht genau so im Text dieses Beitrags. Überall sonst trägt der Satzbau die Betonung, nicht die Regie. '
        'Die Regie beschreibt nur, wie die Worte gesprochen werden, nie ein Geräusch oder eine Handlung: nicht „hörbar“, „lacht“, „seufzt“, „stutzt“, „räuspert sich“, „atmet“. '
        'Der Grundton ist ein echtes Gespräch am Tisch, frei gesprochen, nicht vorgelesen, nicht Bühne und nicht Werbung: Gefühl ja, Übertreibung nein. '
        'Keine Wörter wie begeistert, euphorisch, dramatisch, übertrieben, laut oder schreiend.'
        + TAGS_DE
        if regie_de
        else 'Gib jedem Beitrag im Feld "regie" eine kurze englische Sprechanweisung für die Sprachsynthese, drei bis zehn Wörter zu Gefühl und Tempo, zum Beispiel "Amused, quick, teasing." oder "Quiet, serious, slowing down.". Wechsle die Regie mit der Stimmung des Beats.'
    )
    grounding = (
        "Alle Tatsachen im Gespräch stammen aus dieser Faktenbasis. Nichts dazuerfinden: keine weiteren Zahlen, Namen, Studien oder Zitate."
        if has_context
        else "Es gibt kein Quellenmaterial. Bleib bei den notierten Aussagen; der Hinweis darauf fällt einmal nach der Begrüßung und wird nicht wiederholt."
    )
    return f"""AUFTRAG: Schreibe das vollständige Gespräch der Folge nach dem Storyboard.

FORMAT: {f["label"]}. {weise}
ZIELLÄNGE: rund {words} gesprochene Wörter ({minutes} Minuten), etwa {n_turns} Redebeiträge. Triff die Länge auf zehn Prozent genau.

{wer}

FAKTENBASIS (geprüft):
{fact_lines}
{grounding}

OFFENE PUNKTE (nur zu deiner Orientierung: Hier nichts behaupten. Im Gespräch tauchen sie nicht als Hinweis auf fehlendes Material auf; höchstens einer davon darf gegen Ende als echte offene Frage in der Sache vorkommen):
{open_points}

STORYBOARD:
{json.dumps(slim_board, ensure_ascii=False, indent=1)}{begegnung}

SO KLINGT ES NACH ZWEI MENSCHEN:
- Ball zuwerfen: Jeder Beitrag nimmt etwas aus dem vorigen auf (ein Wort, ein Bild, eine Frage) und gibt etwas zurück (Nachfrage, Zuspitzung, Widerspruch, Beispiel). Keine zwei Monologe nebeneinander.
- Rhythmus: Die Beiträge sind sehr ungleich lang. Etwa jeder vierte ist ein Einwurf von ein bis fünf Wörtern („Moment.“, „Echt jetzt?“, „Nee, warte.“, „Und dann?“), dazwischen Reaktionen von einem Satz und Erklärpassagen. Kein Beitrag hat mehr als 65 Wörter. Wird eine Erklärung länger, unterbricht der andere mit einer Frage oder einem Einwand, und der erste nimmt seinen Faden danach wieder auf.{anteil}
- Reibung: {reibung} Bestätigungsfloskeln wie „Genau“, „Absolut“, „Guter Punkt“ kommen höchstens zweimal in der ganzen Folge vor.
- Die Hörer sind dabei: Sprich sie direkt mit du an, am Anfang, an Wendepunkten und am Schluss. Stell ihnen Fragen, lass sie raten, bevor die Auflösung kommt, und sag ihnen, worauf sie gleich achten sollen.
- Spannung: Halte dich an die Spannungswerte im Storyboard. Wirf Fragen auf, bevor du sie beantwortest. Setz vor Themenwechseln einen kleinen Cliffhanger. Der Wendepunkt muss hörbar sein: {wende}
- Gefühle zeigen sich im Text: Staunen, Zweifel, Lachen, Betroffenheit durch Wortwahl und Satzbau. Betonung entsteht durch Wortstellung und den Bau des Satzes, nicht durch Ausrufezeichen: höchstens fünf Ausrufezeichen in der ganzen Folge, keine Wörter in Großbuchstaben. Keine Regieanweisungen im Text, keine Klammern, keine Sternchen; Tags stehen nur im Feld „stimme“.
- Sprechfluss statt Stakkato: Menschen reden in Bögen, nicht in Einzelsätzen. Ein Gedanke läuft über mehrere Teilsätze, die mit „und“, „aber“, „weil“, „also“, „das heißt“, mit Komma, Doppelpunkt oder Gedankenstrich aneinanderhängen, und kommt erst am Ende zur Ruhe. Für die Stimme ist jeder Punkt ein Schlusston mit Pause: Setz ihn nur dort, wo der Gedanke wirklich landet. Eine Erklärung ist ein Bogen von fünfzehn bis fünfunddreißig Wörtern, nicht sechs Sätze zu je fünf Wörtern; wird sie länger, landet sie zwischendurch einmal mit einem Punkt und setzt mit „Und“ oder „Aber“ neu an. Innerhalb eines Beitrags stehen nie mehr als zwei kurze Sätze (unter sieben Wörtern) hintereinander. Falsch: „Also ein Programm. Gefüttert nur mit Gedichten. Und dann gibst du ihm einen Namen.“ Richtig: „Also ein Programm, gefüttert nur mit deinen eigenen Gedichten, und dann gibst du ihm auch noch einen Namen.“
- Reihen statt schachteln: Die Bögen bleiben leicht zu sprechen, weil sie anreihen („erst …, dann …, und am Ende …“). Kein Einschub zwischen Subjekt und Verb, kein Nebensatz im Nebensatz, keine Aufzählungslisten, keine Abkürzungen. Fürs Ohr geschrieben, nicht fürs Auge.
- Anlauf und Landung: Ein Bogen führt auf sein Ziel hin. Erst der Anlauf, dann die Landung: das Wort, auf das es ankommt, steht am Ende, und danach folgt nichts Unwichtiges mehr. Lieber „Dem See fehlt ausgerechnet das, was ihn jahrzehntelang krank gemacht hat: Nährstoffe.“ als „Nährstoffe fehlen dem See, wie man inzwischen weiß.“ Der kurze Satz, der allein steht, ist das stärkste Mittel und gehört an die zwei, drei Höhepunkte der Folge. Steht er überall, klingt alles gleich wichtig.
- Gesprochen, nicht geschrieben: Beiträge setzen oft mitten im Gedanken des anderen an („Und genau da …“, „Ja, nur …“, „Wobei …“). Jemand setzt neu an oder verbessert sich („also, nein, anders:“). Ein Satz darf mit „Und“ oder „Aber“ beginnen.
- Sprechsprache: gelegentlich „na ja“, „okay“, „warte mal“, aber sparsam. Zahlen und Einheiten so ausschreiben, wie man sie spricht („siebzehn Millionen“, „Prozent“, „zum Beispiel“). Fachwörter beim ersten Mal erklären.
- Die beiden nennen sich gelegentlich beim Namen, aber nicht in jedem Beitrag.{namen}
- Beginne mit dem Cold Open, nicht mit einer Begrüßung. Ende mit einem Gedanken zum Mitnehmen und einer kurzen Verabschiedung beider.

REGIE FÜR DIE STIMME: {regie}

AUSGABE, genau dieses JSON-Schema:
{{{plan}
  "turns": [
    {{"sprecher": "{erster}", "text": "…", "stimme": "[…]… oder leer", "regie": "…", "beat": 1, "fakten": ["F3"]}},
    {{"sprecher": "{zweiter}", "text": "…", "stimme": "", "regie": "…", "beat": 1, "fakten": []}}
  ]
}}
"fakten" nennt die IDs der Tatsachen, die in diesem Beitrag ausgesprochen werden; bei reinen Reaktionen, Fragen und Überleitungen bleibt die Liste leer."""
# --- Charaktere: Beiträge neu schreiben, die aus der Beschreibung ihrer Figur abgeschrieben haben ---

def umschreiben_prompt(turns: list[dict], treffer: list[dict], besetzung: dict) -> str:
    """Nur die betroffenen Beiträge gehen zurück ans Modell, jeder mit der übernommenen Stelle und seinen Nachbarn."""
    name = lambda t: besetzung[t["sprecher"]]["name"]
    bloecke = []
    for x in treffer:
        i = x["nr"] - 1
        z = [f'[{x["nr"]}] {name(turns[i])}: {turns[i]["text"]}', f'  Übernommene Stelle: „{x["stelle"]}“']
        if i > 0:
            z.append(f"  Davor ({name(turns[i - 1])}): {turns[i - 1]['text']}")
        if i + 1 < len(turns):
            z.append(f"  Danach ({name(turns[i + 1])}): {turns[i + 1]['text']}")
        bloecke.append("\n".join(z))
    return f"""AUFTRAG: Schreibe einzelne Beiträge neu. Sie übernehmen fast wörtlich einen Satz aus der Beschreibung ihrer Figur. Die Figur soll denselben Gedanken in eigenen Worten sagen.

Für jeden Beitrag unten gilt: gleiche Aussage, gleiche Haltung, etwa gleiche Länge. Keine neue Tatsache, keine neue Zahl, kein neuer Name. Die übernommene Stelle kommt nicht mehr vor, auch nicht leicht abgewandelt. Der Beitrag davor und der danach stehen nur zur Orientierung dabei und bleiben, wie sie sind. Fürs Ohr geschrieben, Zahlen ausgeschrieben, keine Klammern.

{chr(10).join(bloecke)}

AUSGABE, genau dieses JSON-Schema:
{{"zeilen": [{{"nr": {treffer[0]["nr"]}, "text": "…"}}]}}"""
