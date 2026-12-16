# Changelog

## 0.1.17 – 2026-12-16

- Bugfix: **Projektdateien** ist wieder erreichbar über **Mehr →
  Projektdateien** und das Rechtsklick-Kontextmenü eines Projekts. Der Dialog
  listet Projektdateien, lädt sie hoch (optional mit Zielordner) und öffnet
  sie lokal.

## 0.1.16 – 2026-12-16

- Checkout lädt gepinnte Projektdateien (Schriften, SVGs, sonstige Dateien)
  versionsfest nach `checkout-<id>/files/<pfad>` und prüft SHA-256 sowie
  Dateigröße. Kollisionen mit Revisionspfaden, Präfixe, Symlinks und
  vorhandene unbekannte Dateien werden abgelehnt beziehungsweise nicht
  überschrieben; Grenzen 10.000 Dateien und 2 GiB.
- `checkout.json` speichert die unveränderliche Server-Baseline
  (`documents`, `documents_pinned`) und ein optionales Upload-Journal
  (`uploads`), ohne die bestehende v6-Struktur zu brechen.
- Check-in-Dialog bietet eine getrennte, standardmäßig leere Auswahl neuer und
  geänderter Projektdateien. Uploads laufen vor dem CAD-Check-in, sind sofort
  sichtbar und werden bei Teilfehlern mit Erfolgen/Ausstehendem gemeldet; der
  Checkout bleibt aktiv und der CAD-Check-in wird nicht gesendet.
- Lokal gelöschte Projektdateien werden nur angezeigt und nicht auf dem Server
  gelöscht. Ältere Server und Alt-Checkouts ohne Baseline bleiben im
  CAD-Ablauf nutzbar; das Addon meldet den eingeschränkten Modus.
- README dokumentiert Projektdateien im Checkout, relative Fontpfade für
  Draft ShapeString, Grenzen und die Mindest-Addon-Version.

## 0.1.15 – 2026-12-03

- Nach einem Check-in lädt der Projektbaum gezielt die betroffenen Teile und
  Revisionen neu. Die neue Root-Revision wird ausgewählt und aufgeklappt;
  vorhandene Aufklapp-Indikatoren und Tooltips bleiben erhalten.
- Neu erzeugte Druckprojekt-3MF werden als Slicer-Projekt gekennzeichnet.
  Bambu Studio und OrcaSlicer verwenden dadurch den von FreeCAD-PLM
  überwachten Pfad als Projektpfad; `Strg+S` speichert direkt dorthin, statt
  einen anderen Speicherort zu verlangen.
- FCStd-Revisionen werden per Doppelklick und Hauptaktion wieder ausgecheckt
  und bearbeitbar im Arbeitsordner geöffnet. `Schreibgeschützt öffnen` bleibt
  als eigene Aktion im Menü; STEP-/STL-Revisionen öffnen weiterhin nur
  schreibgeschützt.
- Druckprojekt-Dialog: Die Checkbox **Externe STL-Dateien nach dem Anlegen
  hinzufügen** steuert vor dem Erstellen, ob danach der STL-Dateidialog
  erscheint. Standardmäßig bleibt der bisherige Ablauf mit Dateidialog aktiv.
- Der Standard-Arbeitsordner bleibt `~/FreeCAD-PLM`; eine konfigurierte
  Einstellung wie `~/.freecad-plm` wird unverändert verwendet. Zusätzlich darf
  ein anderer versteckter Ordner wie `~/.freecad` gewählt werden; der
  Ordnerdialog zeigt versteckte Verzeichnisse an. Checkouts schreiben dorthin
  unter `<server>/<projekt>/checkout-<id>/`.
- Nemo-Actions für den Import lokaler Ordner in FreeCAD-PLM. Der Import kann
  ein neues Projekt oder einen Projektstand in einem bestehenden Projekt
  anlegen, alle Dateien oder nur CAD-Dateien übertragen und STEP-/STL-Dateien
  einer ausgewählten FCStd-Wurzel zuordnen. Server-URL und Token werden aus
  der FreeCAD-Konfiguration gelesen. Die installationsfertigen Actions liegen
  unter `nemo-actions/`; Details in
  [`docs/NEMO_IMPORT.md`](docs/NEMO_IMPORT.md).

## 0.1.14 – 2026-11-14

- Das Add-on heißt jetzt **FreeCAD-PLM Connector** (Paket-, Workbench-, Menü-
  und Dock-Name). Der Server bleibt **FreeCAD-PLM**. Git-Installationen
  behalten die Add-on-ID `freecad-plm-addon`; falls der Add-on Manager nach
  dem Update zwei Einträge zeigt, die alte Installation entfernen.
- UX-Überarbeitung: sichtbare Statuszeile mit Folgeaktionen, Revisionen im
  Baum, Öffnen als Primäraktion, Check-in-Review, bedienbares Panel während
  Netzwerkaktionen, kontextabhängige Kommandos, gruppierte Einstellungen,
  sichere Bestätigungen und Theme-Palette (Details im UX-Audit).
- Teile-Tags sind mit Servern mit abgeschlossenem AP-E2 kompatibel (Migrationen `0036`–`0038`): Beim Bearbeiten sendet das Addon `tags` als Namensliste, der Server liefert weiterhin den kommagetrennten String `tags` und zusätzlich `tag_items`. Ältere Server bleiben lesend nutzbar; das Bearbeiten von Teile-Tags setzt den neuen Server-Vertrag voraus.
- Der Netzwerkpunkt behält seinen Platz und ist im Ruhezustand vollständig transparent. Bei Übertragungen einschließlich Druckprojekt-Vorschauen blinkt er alle 300 ms; Projektbaum und Aktionen sind währenddessen gesperrt.
- Auch ältere PLM-Dialogaktionen führen ihre Serveranfragen auf einem Worker aus, während Qt weiter Ereignisse verarbeitet.
- Projekt-Refresh über Symbolleiste und Verbindungseinstellungen läuft im Hintergrund. Ein blinkender Kreis im Projektbaum zeigt laufende Netzwerkabfragen und Datenübertragungen an.

## 0.1.13 – 2026-10-27

- Beim Projektimport werden STEP- und STL-Dateien einem gewählten FreeCAD-Teil zugeordnet; bei nur einer FCStd-Datei erfolgt die Zuordnung automatisch. Ohne FCStd-Datei kann ein vorhandenes Projekt und FreeCAD-Teil gewählt werden. Benötigt einen Server mit Unterstützung für diese Zuordnung.

## 0.1.12 – 2026-10-12

- Check-in prüft Dateien und überträgt sie im Hintergrund mit Fortschrittsanzeige; FreeCAD-/Qt-Aufrufe bleiben im Hauptthread.
- Die Änderungserkennung liest keine BREP-Caches mehr und läuft nur einmal. Revisionsnummern werden erst nach dem Kommentar in temporären Upload-Kopien angepasst; die Arbeitsdateien bleiben erhalten. Parallele Dateiänderungen werden vor dem Upload abgewiesen.
- Der Server validiert jede Upload-Datei einmal und verwendet das Ergebnis für Vergleich und Revisionserzeugung weiter.

## 0.1.11 – 2026-10-12

- Reine Farb- und Materialänderungen lassen sich einchecken. Der Vergleich berücksichtigt gespeicherte Darstellungseigenschaften und Materialdateien; Kamerabewegungen bleiben ohne Einfluss.
- Bestehende Checkouts ohne Darstellungshash bleiben verwendbar: Dateiänderungen werden vom Server gegen die ursprüngliche Revision geprüft. Erfordert den Server mit Signaturregeln Version 4.

## 0.1.10 – 2026-10-09

- „Als neue Variante speichern“ übernimmt aktuelle FreeCAD-Parameter und
  verknüpfte Dateien als unabhängiges Teil mit eigenem Checkout.
- Ungespeicherte Parameteränderungen werden über Dokumentkopien übernommen;
  die Ausgangsdateien und vorhandenen Checkouts bleiben erhalten.
- Teilefamilien werden im Browser angezeigt; „Varianten anzeigen“ erlaubt
  den Wechsel zwischen Ausführungen. Die Anlage berücksichtigt Serverrechte
  und Token-Scopes und benötigt einen Server mit Variantenunterstützung.

## 0.1.9 – 2026-09-24

- Projekte über Text und mehrere Tags filtern: UND, ODER und Ohne Tags.
- Tags in den Projekteigenschaften bearbeiten, mit Vorschlägen vorhandener Namen.
- Ein Klick auf „Alle“ setzt Filter zurück; Direktnavigation kann ausgeblendete
  Projekte wieder sichtbar machen. Ältere Server ohne Tags bleiben nutzbar.

## 0.1.8 – 2026-09-23

- Die Druckprojekt-Auswahl zeigt alle Druckprojekte des gewählten PLM-Projekts über sämtliche Revisionen hinweg.
- Eigene Tabellenspalten zeigen Teil/FCStd-Datei, zugeordnete Revision und Vorschau.
- Beim Öffnen wird die Revision des gewählten Druckprojekts für Workspace und Quellen verwendet, unabhängig von der Baum-Auswahl.

## 0.1.7 – 2026-09-23

- Druckprojekte werden immer explizit ausgewählt: vorhandenen Slicerstand öffnen oder ein neues Projekt mit eigenem Code erstellen.
- Der Dialog zeigt verfügbare Plattenvorschaubilder neben den Projekten; Bilder werden im Hintergrund geladen.
- Normales Öffnen behält vorhandene Slicer-Geometrie bei. Neuaufbau erfolgt über die separate, bestätigte Aktion.

## 0.1.6 – 2026-09-23

- Der globale Deep-Link-Event-Filter lässt fremde Ereignisse direkt passieren. Das verhindert den PySide6-TypeError beim Weiterreichen von `QStandardItem` an `QObject.eventFilter`.
- Ein Regressionstest sichert ab, dass normale Ereignisse und FCStd-Dateiöffnungen weder abgefangen noch an die QObject-Basismethode übergeben werden.

## 0.1.5 – 2026-09-23

Änderungen seit 0.1.4:

- Bei unverändertem Checkout zeigt die Hauptaktion „Abbrechen“ statt „Einchecken“.
- Mehrere Druckprojekte derselben Revision lassen sich gezielt auswählen. Lokale Arbeitsordner und Synchronisationszustände sind je Druckprojekt getrennt.
- Die 3MF-Synchronisation übermittelt den bekannten Server-Hash, damit parallele Änderungen als Konflikt erkannt werden.
- Workspace-Pfade werden nach Windows- und Linux-Regeln geprüft; symbolische Links dürfen nicht aus dem Workspace führen.
- Authentifizierte Downloads sind auf den PLM-Ursprung begrenzt. Fehlgeschlagene Downloads erhalten vorhandene Dateien.
- Das große Panel-Modul ist in kleinere Module für Projektbrowser, Projekte, Teile, Anmerkungen, Druckprojekte und Checkouts aufgeteilt.
- Dokumentation und Regressionstests wurden erweitert.
