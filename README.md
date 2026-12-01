# Heizklima

Schlanke Heizungssteuerung für Home Assistant – ein Zuhause-Eintrag plus ein Eintrag je Raum.

## Funktionen
- Raumregelung über externen Raumfühler: TRV-Sollwert wird um den geglätteten Versatz (TRV-Fühler − Raumfühler) korrigiert
- Zeitplan je Raum über einen HA-Zeitplan-Helfer (Wochentage, mehrere Blöcke, optional Temperatur je Block) – sonst einfache Tag/Nacht-Zeiten; Vorheizen mit gelernter Aufheizrate
- Anwesenheit über Personen, entprellt („weg“ erst nach X Minuten, „lange weg“ nach Y Stunden)
- Boost je Raum: Ventile voll auf für 30 min (einstellbar), endet früher bei Komfort + 2 K
- Gäste: Schalter „Gäste da“ – Gästeräume (Gästetemperatur gesetzt) rund um die Uhr warm, nachts 1 K weniger; Haus gilt als bewohnt
- Notbetrieb: fällt der Raumfühler aus (unavailable oder 90 min stumm), regeln die Thermostate mit eigenem Fühler; Protokolleintrag bei Ausfall und Rückkehr
- Ventilstellungen: Positions-Sensor am TRV-Gerät wird automatisch erkannt, sonst hvac_action (heizt/ruht); Sensor „Ventilstellung“ je Raum
- Batterieüberwachung: Thermostate, Raumfühler, Fenster- und Präsenzsensoren automatisch erkannt; ab 20 % Meldung + Protokoll; Sensor je Raum und fürs ganze Haus
- Fenster mit Verzögerung, Fremdwärme (Ofen) pausiert den Raum
- Taupunkt, absolute Feuchte, Feuchte an der Wand, Schimmelrisiko, Lüftungsempfehlung
- PV-Überschuss → Klimaanlage heizt statt Gas – nur bei vollem Speicher (Start ab 95 %, Stopp unter 85 %), Hysterese + 10 min Haltezeit
- Sync-Prüfung: TRV-Sollwert wird nach 20 s geprüft, bis zu 5 Versuche, danach Meldung; manuelle Änderungen am TRV werden erkannt
- Wolf-Sollwertkorrektur nach Wärmebedarf der Räume (max. alle 30 min)

## Sicherheit
- **Schattenmodus** je Raum (Standard: an): rechnet und zeigt an, schreibt nichts.
- **Klima per PV zuschalten** je Raum mit Klimaanlage (Standard: an): aus = Klima wird nie automatisch zugeschaltet, eine laufende PV-Klima geht sofort aus.
- **Wolf & PV schreiben** (Standard: aus): erst dann werden Wolf und Klimaanlage geschaltet. Beim Ausschalten wird die Wolf-Korrektur auf den Basiswert zurückgesetzt.

## Status-Werte
heizen · warm · nacht · vorheizen · abwesend · fenster_offen · ofen · manuell · raum_leer · aus · sensor_fehlt

## Installation
HACS → Benutzerdefinierte Repositories → dieses Repo (Integration) → installieren → neu starten → Integration „Heizklima“ hinzufügen (erst Zuhause, dann Räume).

## Protokoll
Jede Entscheidung mit Begründung („Warum“): Zielwechsel, Am-Thermostat-gedreht (wird als Wunsch übernommen), gelernte Aufheizvorgänge, Thermostat reagiert nicht, PV-Heizen, Wolf-Korrektur, Anwesenheit.
- HA-Logbuch: Event `heizklima_ereignis`, je Raum am Thermostat sichtbar
- Sensor „Protokoll“ (Zuhause): letzte 50 Einträge im Attribut `eintraege` für Dashboard-Karten
