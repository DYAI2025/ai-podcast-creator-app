# Messprotokoll: Qwen3-TTS auf einem MacBook Air M1

Gemessen in der Nacht zum 9. Dezember 2026 auf einem MacBook Air M1 von 2020 mit 16 Gigabyte Arbeitsspeicher.

## Aufbau

Das Sprachmodell ist Qwen3-TTS in der Variante CustomVoice mit 1,7 Milliarden Parametern, quantisiert auf 8 Bit. Es läuft lokal über die Bibliothek mlx-audio in Version 0.6.9, die Apples MLX-Framework nutzt. Es wird nichts in die Cloud geschickt. Gesprochen wurde Deutsch, obwohl die mitgelieferten Stimmen aus dem Chinesischen und Englischen stammen. Jede Zeile bekam zusätzlich eine kurze Regieanweisung, zum Beispiel warm und freundlich oder neugierig und leicht amüsiert.

## Ergebnisse

Das Laden des Modells dauerte 87,1 Sekunden. Danach wurden einzelne Sätze gesprochen:

- Stimme Serena: 6,96 Sekunden Audio in 55,1 Sekunden Rechenzeit. Das war die erste Zeile nach dem Laden und enthält das Warmlaufen.
- Stimme Ryan: 9,76 Sekunden Audio in 45,9 Sekunden Rechenzeit.
- Stimme Aiden: 6,8 Sekunden Audio in 35,2 Sekunden Rechenzeit.
- Stimme Vivian: 7,44 Sekunden Audio in 38,3 Sekunden Rechenzeit.

Nach dem Warmlaufen braucht der Rechner also rund fünfmal so lange zum Rechnen, wie das Audio am Ende dauert. Der Speicherbedarf lag in der Spitze bei etwa 6,5 Gigabyte.

Ein zweiter Versuch sprach vier Zeilen gleichzeitig in einem Durchlauf. Ergebnis: 25,04 Sekunden Audio in 107,3 Sekunden. Das ist nur wenig schneller als einzeln. Die Dokumentation der Bibliothek stellt für diesen Weg eine fast lineare Beschleunigung in Aussicht; auf diesem Rechner hat sich das nicht gezeigt.

## Einschränkungen der Messung

Während der Messung stand der Rechner unter hoher Last, weil viele andere Programme liefen. Die Zahlen sind deshalb eher zu pessimistisch als zu optimistisch. Gemessen wurde außerdem nur mit kurzen Sätzen. Wie die Stimmen klingen und ob das Deutsch natürlich wirkt, hat niemand bewertet: Das Protokoll enthält nur Zeiten, kein Hörurteil.

## Einordnung

Für einen Podcast von fünf Minuten Länge ergibt sich daraus eine Rechenzeit von ungefähr 25 Minuten. Zehn Minuten Podcast brauchen entsprechend knapp eine Stunde. Das ist zu langsam, um darauf zu warten, aber gut machbar als Auftrag, der im Hintergrund läuft.

Eine ältere Notiz auf demselben Rechner hatte für den Weg über PyTorch deutlich Schlimmeres erwartet: Sie schätzte 12 bis 18 Minuten Rechenzeit für 30 Sekunden Audio. Der gemessene MLX-Weg kommt für 30 Sekunden Audio auf etwa zweieinhalb Minuten. Die Schätzung lag also um das Fünf- bis Siebenfache daneben, weil sie einen anderen technischen Weg beschrieb.

Offen bleibt, ob eine kleinere Quantisierung oder ein kleineres Modell die Rechenzeit spürbar senkt und was das für die Sprachqualität bedeutet. Das wurde nicht gemessen.
