# FreeCAD-PLM Connector

FreeCAD Workbench für das Django-basierte FreeCAD-PLM.

Die nutzerorientierte Darstellung für den Addon Manager steht in
[`Resources/Documents/Overview.md`](Resources/Documents/Overview.md).

## Status

Aktuelle Paketversion: **0.1.17** (2026-12-16). Änderungen stehen im
[Changelog](CHANGELOG.md).

Arbeitsfähige FreeCAD-Workbench für den aktuellen PLM-Addon-Workflow. Die
HTTP- und Workspace-Schicht ist so angelegt, dass sie ohne FreeCAD getestet
werden kann.

Aktuell umgesetzt:

- Server verbinden und Projekte, Teile/Baugruppen, Revisionen und aktive
  Checkouts laden.
- Der vollständige Projekt-Refresh lädt benötigte Serverdaten im Hintergrund;
  ein fest platzierter Punkt im Projektbaum blinkt bei Netzwerkabfragen alle
  300 ms. Währenddessen ist die Projektübersicht nicht bedienbar.
- Projekte, Teile/Baugruppen und Revisionen platzsparend in einem lazy
  geladenen Baum mit Kontextmenüs durchsuchen. Aktive Checkouts werden direkt
  an ihrer Revision markiert und automatisch aufgeklappt.
- Eine einzige kontextabhängige Arbeitsleiste zeigt zur aktuellen Auswahl die
  wichtigste Aktion; seltenere Aktionen liegen unter `Mehr`.
- Revisionen read-only über ein Server-Manifest öffnen.
- Revisionen auschecken, Manifest-Dateien mit SHA-256 prüfen und Root-Datei in
  FreeCAD öffnen.
- Check-in für Root- und referenzierte Dateien; unveränderte Dateien und
  technische FreeCAD-Speicherartefakte werden nicht als neue Revision
  eingecheckt.
- Projektdateien (Schriften, SVGs, sonstige Dateien) werden beim Checkout
  versionsfest mitgeladen und beim Check-in einzeln und standardmäßig nicht
  ausgewählt zum Upload angeboten.
- Checkout abbrechen.
- Projektmetadaten im Addon bearbeiten: Code, Name, Status, Datum und
  Beschreibung.
- Neue Teile/Baugruppen samt leerer FCStd-Revision `R0001` anlegen und direkt öffnen, ohne vorheriges lokales Speichern.
- Geometrische Varianten einschließlich verknüpfter Parameterdateien als
  eigene Teile mit R0001 speichern und zwischen Familienmitgliedern wechseln.
- Revisionsnotizen bearbeiten.
- Anmerkungen lesen, anlegen, bearbeiten, erledigen/wieder öffnen und
  löschen.
- Streng validierte `freecad-plm://revision/...`-Links aus dem Web unter Linux
  und Windows öffnen; Checkout-Links werden vor Ausführung nochmals bestätigt.
- Lokale CAD-Ordner mit FCStd-, STEP- und STL-Dateien als Projektstand oder neues Projekt importieren.
- Für Linux Mint ist ein zusätzlicher Nemo-Import für lokale Ordner
  dokumentiert; die Actions liegen unter [`nemo-actions/`](nemo-actions/) und
  Details stehen in [`docs/NEMO_IMPORT.md`](docs/NEMO_IMPORT.md).
- Aus FCStd-, STEP- und STL-Revisionen projektbezogene Druckprojekte anlegen,
  zusätzliche PLM-Revisionen oder externe STL-Dateien als Quellen zuordnen und
  den gemeinsamen 3MF-Arbeitsstand aus Bambu Studio oder OrcaSlicer
  synchronisieren.

## Geometrische Varianten erstellen

Ab 0.1.10 kannst Du beispielsweise Chipboxen für 10, 20 und 25 Chips als
unabhängige Ausführungen speichern:

1. Die bestehende Hauptrevision aus dem PLM öffnen oder auschecken.
2. Die gewünschten Parameter in FreeCAD ändern, auch in einer verknüpften
   Parameterdatei wie `Chip.FCStd`.
3. Im PLM-Browser die Hauptrevision auswählen, beispielsweise `Druck.FCStd`.
4. **Mehr → Als neue Variante speichern** wählen, einen Namen und optional
   eine Teilenummer eingeben.
5. Die Variante wird mit eigenem Dateisatz und eigenem Checkout geöffnet.
   Weitere Änderungen dieser Ausführung wie gewohnt einchecken.

Die Ausgangsdateien bleiben erhalten. Ungespeicherte Änderungen der geöffneten
Referenzdateien werden über Kopien übernommen. Jede Variante erhält eine eigene
Revisionshistorie; **Varianten anzeigen** wechselt zwischen den Ausführungen.
Für jede Variante ein eigenes Druckprojekt anlegen und dessen 3MF speichern.
Beim nächsten Druck dieses bestehende Projekt öffnen oder den zugehörigen
bewährten Druckstand über Bambuddy wiederholen.

Wenn ein Projekt Ausführungen mit Zusammenbau und Druckmodell konfiguriert hat,
zeigt der Projektbaum jede Ausführung als direkte Zeile. Über der Liste lässt
sich zwischen **Zusammenbau** und **Druckmodell** wechseln. Alle anderen Teile
und Dateien bleiben unter **Weitere Dateien und Teile** erreichbar. Für RODELN
werden Normal, 12 Chips und 20 Chips durch die Servermigration zugeordnet.

Erforderlich sind Editor-/Adminrechte, die Token-Scopes `read`, `write` und
`checkout` sowie ein Server mit Migration 0027. Bei älteren Servern wird die
Aktion nicht angeboten. Nach einem Add-on-Update FreeCAD neu starten.

## Code-Struktur

`freecad_plm_addon/panel.py` erstellt das Dock-Widget und stellt die
Einstiegspunkte für die FreeCAD-Befehle bereit. Die Panel-Methoden sind
nach Aufgaben aufgeteilt:

- `panel_state.py` und `panel_browser.py`: Verbindungsstatus, Aktionen und Projektbaum.
- `panel_projects.py` und `panel_parts.py`: Projekte, Teile und Revisionen.
- `panel_annotations.py`: Revisionsdetails, Notizen und Anmerkungen.
- `panel_slicer.py`: Druckprojekte und 3MF-Synchronisation.
- `panel_checkout.py`: Checkout, Check-in und Workspace-Dateien.
- `panel_helpers.py`: gemeinsam genutzte Beschriftungen und Ablaufentscheidungen.

## Konfiguration

Server-URL:

```text
https://plm.lan.schumbi.de
```

Der Server erwartet Bearer Token:

```http
Authorization: Bearer plm_pat_...
```

Für normale CAD-Arbeit einschließlich Teilanlage werden diese Scopes benötigt:

```text
read write checkout
```

`admin` ist zusätzlich nötig für Projektanlage, Projektmetadaten und den
Kombiflow "neues Projekt plus Import". Ohne `admin` funktionieren Lesen,
Checkout/Check-in, Teilanlage, Notizen, Anmerkungen und Import in ein
vorhandenes Projekt.

`Projekt importieren` packt alle `.FCStd`-, `.step`-, `.stp`- und `.stl`-Dateien unterhalb eines gewählten
lokalen Ordners in ein ZIP mit relativen Pfaden. Das Addon kann damit entweder
einen Projektstand in ein vorhandenes Projekt importieren oder ein neues
Projekt mit Code, Name, Status, Datum und Beschreibung anlegen und direkt
befüllen. Nach erfolgreichem Import kann ein importiertes Teil/Baugruppe als
Root ausgewählt und sofort über den normalen Checkout-Workflow geöffnet
werden. Der ursprüngliche Importordner wird auf Wunsch erst danach nach
`~/FreeCAD-PLM/imported/...` verschoben.

Nur FCStd-Revisionen können als Checkout-Root bearbeitet und eingecheckt
werden. Ein Doppelklick auf eine FCStd-Revision oder die Hauptaktion
`Auschecken` reserviert die Revision und lädt die Dateien bearbeitbar in den
Arbeitsordner (standardmäßig `~/FreeCAD-PLM/<server>/<projekt>/checkout-<id>/`).
Dort lassen sie sich in FreeCAD ändern, speichern und anschließend wieder
einchecken. `Schreibgeschützt öffnen` bleibt als eigene Aktion für reine
Ansichten verfügbar. STEP/STP werden beim schreibgeschützten Öffnen über
FreeCADs `Import`-Modul und STL über das `Mesh`-Modul in ein neues, nicht
gespeichertes Arbeitsdokument geladen. Sie können außerdem als unveränderte
Begleitdateien in einem FCStd-Checkout liegen.

## Projektdateien im Checkout

Ein neuer Checkout lädt neben den Revisionsdateien alle beim Anlegen aktiven
Projektdateien (Schriften, SVGs, PDFs usw.) versionsfest nach
`checkout-<id>/files/<pfad>`. Das Addon prüft SHA-256 und Dateigröße jeder
Datei, speichert die Server-Baseline in `checkout.json` und überschreibt keine
vorhandenen lokalen Dateien. Projektdateipfade und Revisionspfade teilen sich
denselben Namensraum; gleiche Pfade sowie Datei-/Ordner-Präfixe lehnt der
Checkout ab.

Projektdateien außerhalb eines Checkouts erreichst Du im Projektbaum über
**Mehr → Projektdateien** oder per Rechtsklick auf das Projekt →
**Projektdateien**. Der Dialog listet die Dateien des Projekts, öffnet sie
lokal und bietet **Hochladen** mit optionalem Zielordner an.

Beim Check-in zeigt der Dialog eine getrennte Liste **Projektdateien
auswählen**. Neue und geänderte Dateien sind dort standardmäßig **nicht**
angehakt. Ausgewählte Dateien werden in Pfadreihenfolge vor dem CAD-Check-in
hochgeladen. Uploads sind sofort projektweit sichtbar und werden durch einen
späteren CAD-Fehler nicht zurückgenommen; zwischenzeitliche Serverversionen
können abgelöst werden. Teilfehler stoppen den Ablauf, der Checkout bleibt
aktiv und die Erfolge sowie ausstehenden Dateien werden angezeigt. Lokal
gelöschte Projektdateien werden nur angezeigt, nicht auf dem Server gelöscht.
Bereits übertragene, seitdem unveränderte Dateien bietet das Addon nicht
erneut an; erst eine weitere Inhaltsänderung macht sie wieder zum Kandidaten.
Nur-Dokument-Änderungen senden keinen künstlichen CAD-Check-in; der Checkout
bleibt aktiv.

Grenzen: maximal 10.000 gepinnte Projektdateien und 2 GiB Gesamtgröße pro
Checkout; der Server begrenzt eine einzelne Projektdatei standardmäßig auf
200 MiB (`PLM_MAX_PROJECT_DOCUMENT_BYTES`). Neue Kandidaten werden auf 10.000
begrenzt. Versteckte Dateien/Ordner sowie `*~`, `*.lck`, `*.lock`, `*.tmp`,
`*.swp`, `*.swo`, `*.FCStd1`, `*.FCStd2` und `*.FCBak` werden bei der Suche nach neuen
Dateien ignoriert. Neue lokale `.fcstd`, `.step`, `.stp` und `.stl` werden
nicht als Projektdatei angeboten, sondern über den bestehenden
CAD-Workflow behandelt; bereits gepinnte Dateien dieser Endungen werden
weiterhin auf Änderungen geprüft. Symlinks und spezielle Dateien werden nie
hochgeladen. Ein beim CAD-Check-in erzeugter Projektstand übernimmt
gegebenenfalls die Dokumentversionen des Ausgangsstands, nicht die gerade
hochgeladenen Projektdateien.

Draft-ShapeString-Schriften trägt der Nutzer als relativen Pfad in der
FreeCAD-Eigenschaft `FontFile` ein, bezogen auf das Verzeichnis der jeweiligen
FCStd: für `files/Modell.FCStd` und `files/fonts/Logo.ttf` also
`./fonts/Logo.ttf`; liegt die FCStd unter `files/baugruppe/`, lautet der Pfad
`../fonts/Logo.ttf`. Der FreeCAD-Dateidialog schreibt absolute Pfade, deshalb
muss die Eigenschaft anschließend manuell angepasst werden. Schriften werden
weder installiert noch automatisch konvertiert.

Das Feature benötigt einen Server mit Projektdatei-Checkout (Migration 0043)
und die Token-Scopes `read`, `write` und `checkout`. Ältere Addons ignorieren
die neuen Manifestfelder und erhalten keine Projektdateien; mindestens Addon
**0.1.17** verwenden (bei älteren Ständen Addon aktualisieren und FreeCAD neu
starten). Gegenüber älteren Servern ohne die Manifestfelder bleibt der
CAD-Ablauf unverändert nutzbar; das Addon zeigt dann den Hinweis „Server
unterstützt Projektdateien im Checkout nicht“. Alt-Checkouts mit
`documents_pinned: false` erhalten keine nachträgliche Baseline und bieten
weder Scan noch Upload an.

Der Befehl `PLM-Link öffnen` akzeptiert Revisionslinks aus dem Web-UI. Beim
FreeCAD-Start richtet das Addon das Schema `freecad-plm://` automatisch für den
aktuellen Benutzer ein: unter Linux als XDG-MIME-Handler (auch aus dem
FreeCAD-Flatpak heraus), unter Windows unter `HKCU\Software\Classes`, also ohne
Administratorrechte. Der Menüpunkt `FreeCAD-PLM Connector -> Web-Link-Handler
einrichten` repariert die Zuordnung bei Bedarf.

Der Handler funktioniert sowohl bei geschlossenem als auch bei bereits
laufendem FreeCAD. Dazu übergibt er nicht die URL selbst an FreeCADs
Ein-Instanz-Mechanismus, sondern eine kurzlebige `.FCPLMLink`-Datei. Das Addon
prüft und entfernt diese Datei nach der Übergabe. Links dürfen nur
`project_id`, `part_id` und eine der Aktionen `checkout`, `readonly` oder
`slicer` enthalten; Zugangsdaten werden nie in den Link geschrieben. Je nach
Browser muss die externe Anwendung beim ersten Aufruf bestätigt werden.

`Neues Teil` fragt nur Name, optionale Teilenummer und Typ ab. Das Addon erzeugt
die leere FCStd-Datei intern und übergibt sie direkt an das PLM. Bei einem
geöffneten Projekt-Checkout wird die neue Revision `R0001` dort als zusätzliche
Datei aufgenommen; andernfalls öffnet das Addon einen eigenen Checkout für das
neue Teil. Ein auf dem Server bereits aktiver Projekt-Checkout muss dafür zuerst
im Addon lokal geöffnet werden. Die Aktion benötigt `write` und `checkout`.

### Druckprojekte und Slicer

Unter `Verbindungseinstellungen` wird der Slicer auf `Automatisch erkennen`,
`Bambu Studio`, `OrcaSlicer` oder `Benutzerdefiniert` gestellt. Der
Programmpfad kann leer bleiben; unter Linux erkennt das Addon auch die
Flatpaks `com.bambulab.BambuStudio` und `io.github.softfever.OrcaSlicer`.
Zusätzliche Argumente werden als JSON-Liste, zum Beispiel
`["--single-instance"]`, gespeichert und ohne Shell an den Prozess übergeben.

Nach Auswahl einer FCStd-, STEP- oder STL-Revision zeigt `Druckprojekt
öffnen/erstellen` immer einen Dialog: **Neues Druckprojekt erstellen** oder
**Ausgewähltes öffnen**. Alle Druckprojekte des ausgewählten PLM-Projekts erscheinen in einer Tabelle
mit Code/Name, Teil und FCStd-Datei, zugeordneter Revision und – sofern verfügbar –
dem Vorschaubild einer Druckplatte. Beim Öffnen verwendet das Addon die
zugeordnete Revision des gewählten Druckprojekts; ein neues Druckprojekt bezieht
sich auf die im Baum ausgewählte Revision.
Die Bilder werden im Hintergrund geladen. Bei Neuerstellung wird ein freier
Code vorgeschlagen; belegte Codes werden abgewiesen. **Abbrechen** öffnet und
erstellt kein Projekt.
Die Checkbox **Externe STL-Dateien nach dem Anlegen hinzufügen** steuert bereits
im Auswahldialog, ob nach dem Anlegen der STL-Dateidialog erscheint. Sie ist
standardmäßig aktiviert, damit der bisherige Ablauf erhalten bleibt; ohne Haken
wird das neue Druckprojekt direkt geöffnet. Optional ausgewählte externe
STL-Dateien werden als weitere Quellen im PLM gespeichert. Weitere
PLM-Revisionen lassen sich später mit `Zum Druckprojekt hinzufügen` zuordnen.

Das Druckprojekt besitzt genau einen veränderlichen 3MF-Arbeitsstand. Beim
ersten Öffnen erzeugt das Addon aus der primären Revision und ihren
Manifest-Abhängigkeiten eine generische 3MF; einen vorhandenen Arbeitsstand
lädt es vom Server. Jedes Druckprojekt erhält unter der primären Revision
einen eigenen lokalen Ordner:

```text
~/FreeCAD-PLM/<server>/<projekt>/slicer-projects/revision-<id>/print-project-<id>/
```

Beim FCStd-Export wählt das Addon sichtbare Geometrie auf der höchsten
sinnvollen Ebene aus. Enthält ein sichtbarer `PartDesign::Body` ein ebenfalls
sichtbares Tip-Feature, wird nur der Body exportiert; dadurch erscheint das
Modell im Slicer nicht doppelt. Unabhängige Körper und Meshes bleiben erhalten.

Neu erzeugte 3MF erhalten einen leeren Projektmarker
`Metadata/project_settings.config`. Bambu Studio 02.09 und OrcaSlicer erkennen
daran eine Projektdatei statt eines reinen Geometrieimports. Der Slicer
übernimmt deshalb den geöffneten Pfad als Projektpfad; **Speichern** beziehungsweise
`Strg+S` schreibt direkt in den vom Addon überwachten Arbeitsstand, ohne dass
im Dateidialog zum FreeCAD-PLM-Ordner navigiert werden muss. Beim ersten
Speichern ersetzt der Slicer den leeren Marker durch seine vollständigen
Einstellungen. Ältere generische Stände ohne Marker ergänzt das Addon beim
Öffnen; diese Ergänzung wird mit dem nächsten Speichern synchronisiert. Ein
**Speichern unter** in einen anderen Ordner verlässt die Überwachung: Das Addon
synchronisiert weiterhin ausschließlich den registrierten Pfad. Die
Slicer-Kommandozeile bietet keine Option, den Speicherort des Projekt-Dialogs
vorzugeben; die Projektkennzeichnung ist der verlässliche Weg, den geöffneten
Pfad beizubehalten.

### Quellen prüfen und 3MF neu erzeugen

Neu erzeugte 3MF enthalten unter `Metadata/freecad_plm_sources.json` den
CAD-Quellenstand: Server ohne Zugangsdaten, Projekt-ID, Hauptrevision und alle
tatsächlich für den Export geladenen CAD-Dateien mit relativem Pfad,
Teil-/Revisions-ID, Revisionscode und SHA-256. Beim Öffnen vergleicht das Addon
diese Angaben mit dem aktuellen Revisionsmanifest. Damit wird auch ein neuer
Deckel erkannt, wenn die Revision der übergeordneten Druckbaugruppe gleich bleibt.

Beim normalen Öffnen bleibt der gespeicherte Slicerstand auch bei abweichenden
oder unbekannten CAD-Quellen erhalten. **Mehr → 3MF neu erzeugen** prüft die
Quellen und verlangt eine Bestätigung für den Neuaufbau. Eine geometrisch
leere 3MF muss vor dem Öffnen repariert oder der Vorgang abgebrochen werden.
Fehlende Quellenangaben werden nicht nachträglich als aktuelle Herkunft ausgegeben.
Die Metadaten dokumentieren den CAD-Export der primären Revision, nicht spätere
manuelle Änderungen der Geometrie oder weitere Druckprojektquellen.

`Mehr → 3MF neu erzeugen` ist auch bei unveränderten Quellen verfügbar.
Vor dem Bestätigen das bisherige Projekt im Slicer schließen. Exportiert wird
die ausgewählte **gespeicherte** Revision mit ihren serverseitig aufgelösten
Abhängigkeiten; lokale Checkout-Änderungen müssen vorher eingecheckt werden.
Die Neuerzeugung übernimmt keine Druckeinstellungen, Plattenanordnung,
Farbzuweisungen oder weitere Druckprojektquellen. Sie sichert die bisherige 3MF
und ihre `<datei>.3mf.sync.json` lokal unter `backups/<UTC-Zeitstempel>-<Kennung>/` neben dem
Arbeitsstand. Zum Wiederherstellen die gesicherte 3MF im Slicer öffnen und als
Arbeitsdatei speichern. Erst nach erfolgreichem Export, Prüfung und Sicherung
wird die Arbeitsdatei ersetzt und synchronisiert. Ein fehlgeschlagener Export
oder eine fehlgeschlagene Sicherung lässt die bisherige 3MF unangetastet.

### Slicer-Synchronisation

Eine Dateiüberwachung erkennt anschließend das Speichern im Slicer und lädt
die geänderte Druckprojekt-3MF automatisch hoch. Die zugehörige
`<datei>.3mf.sync.json` enthält nur IDs
und Hashes, keine Zugangsdaten. Beim Öffnen gleicht das Addon lokalen Stand,
zuletzt bekannten Server-Hash und aktuellen Server-Hash ab; bei bereits
auseinandergelaufenen Ständen bleibt die lokale Datei unangetastet.

Beim Hochladen übermittelt das Addon den zuletzt bekannten Server-Hash. Hat
ein anderer Rechner das Druckprojekt inzwischen geändert, weist der Server
den Upload mit HTTP 409 ab und die lokale Datei bleibt zur Konfliktlösung
erhalten. Der
Workflow benötigt die Token-Scopes `read` und `write`, aber keinen Checkout
und keinen zusätzlichen Hintergrunddienst.

Download-URLs und Weiterleitungen müssen dieselbe Origin wie der konfigurierte
PLM-Server besitzen. Das Addon sendet den API-Token weder an andere Hosts oder
Ports noch bei einem Wechsel von HTTPS auf HTTP.

## Tests

`tests/test_review_regressions.py` prüft zusätzlich die Sicherheits- und
Synchronisationsgrenzen aus dem Review vom 2026-09-16. Die behobenen Befunde
bleiben dort als normale Regressionstests erhalten.
Die Netzwerkprüfungen verwenden nur temporäre Loopback-Server und Dummy-Tokens.

Bei Schnittstellenänderungen außerdem im Server-Repository
`python scripts/run_contract_tests.py` ausführen (Linux: `python3`). Dieser
separate Lauf prüft den echten Addon-Client gegen einen Django-Testserver,
einschließlich JSON, Multipart, Downloads und Fehlerzuordnung. Das Addon wird
standardmäßig im Nachbarverzeichnis gesucht; alternativ `--addon PFAD` angeben.

Der plattformunabhängige Teststarter prüft zuerst die Python-Quellen und führt
danach die vollständige Unit-Test-Suite aus:

Windows 11:

```powershell
python scripts/run_tests.py
```

Linux Mint:

```bash
python3 scripts/run_tests.py
```

Python 3.10 oder neuer genügt; FreeCAD muss für die Unit-Tests nicht
installiert sein.

## Installation über den FreeCAD Addon Manager

Das Repo enthält ein `package.xml` für den FreeCAD Addon Manager. In FreeCAD
kann das Addon als benutzerdefiniertes Repository installiert werden.

Repository-URL:

```text
https://git.home.schumbi.de/ralf/freecad-plm-addon
```

Branch:

```text
main
```

Danach FreeCAD neu starten und die Workbench `FreeCAD-PLM Connector` aktivieren. Beim
Start wird zugleich der Web-Link-Handler für Linux oder Windows eingerichtet.
Für die Nutzung muss anschließend im Addon unter `Verbindungseinstellungen`
die Server-URL, ein API-Token und der lokale Workspace gesetzt werden. Der
Standard bleibt `~/FreeCAD-PLM`; eine bereits gespeicherte Einstellung wie
`~/.freecad-plm` wird unverändert verwendet. Der Arbeitsordner darf auch ein
anderer versteckter Ordner wie `~/.freecad` sein; der Ordnerdialog blendet
versteckte Verzeichnisse ein. Checkouts werden dort unter
`<server>/<projekt>/checkout-<id>/` angelegt.

Die serverseitige Forgejo- und Reverse-Proxy-Konfiguration für eine Installation
mit einem unveränderten FreeCAD ist in
[`docs/ADDON_MANAGER_HOSTING.md`](docs/ADDON_MANAGER_HOSTING.md) dokumentiert.

## FreeCAD-Installation für die Entwicklung

FreeCAD lädt externe Workbenches aus seinem Benutzer-`Mod`-Verzeichnis.
Der robusteste Weg ist, den Pfad in der jeweiligen FreeCAD-Installation direkt
abzufragen:

```python
import FreeCAD as App
App.getUserAppDataDir()
```

Das Addon muss dann als Ordner `Mod/freecad-plm-addon` unter diesem Pfad
liegen.

### Linux: Flatpak

Auf diesem Rechner wird FreeCAD per Flatpak gestartet:

```bash
/usr/bin/flatpak run --branch=stable --arch=x86_64 --command=FreeCAD --file-forwarding org.freecad.FreeCAD - --single-instance @@ %F @@
```

Der lokale FreeCAD-1.1-User-AppData-Pfad ist:

```text
~/.var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/
```

Für die Entwicklung kann das Repo dorthin verlinkt werden:

```bash
mkdir -p ~/.var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod
ln -s /home/ralf/devel/freecad-plm/freecad-plm-addon \
  ~/.var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod/freecad-plm-addon
```

Falls der Link schon existiert:

```bash
ls -l ~/.var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod/freecad-plm-addon
```

### Linux: klassische Installation

Bei einer nicht-Flatpak-Installation ist der Pfad typischerweise:

```bash
mkdir -p ~/.local/share/FreeCAD/Mod
ln -s /home/ralf/devel/freecad-plm/freecad-plm-addon \
  ~/.local/share/FreeCAD/Mod/freecad-plm-addon
```

### Windows: FreeCAD `.exe`

In FreeCADs Python-Konsole zuerst den Benutzerpfad abfragen:

```python
import FreeCAD as App
App.getUserAppDataDir()
```

Dann das Addon als Ordner in dessen `Mod`-Unterordner kopieren, zum Beispiel:

```text
%APPDATA%\FreeCAD\Mod\freecad-plm-addon
```

oder bei versionierten FreeCAD-Profilen:

```text
%APPDATA%\FreeCAD\v1-1\Mod\freecad-plm-addon
```

Im Web-UI kann ein Editor/Admin ein Druckprojekt über **Revision zuordnen**
an eine andere FCStd-Revision desselben PLM-Projekts hängen. Diese Zuordnung
ändert den gespeicherten 3MF-Stand nicht; ursprüngliche Quellen und
Druck-Snapshots bleiben erhalten.

## Projekte nach Tags filtern

Ab 0.1.9 stehen über dem Projektbaum eine Textsuche und eine Tag-Auswahl bereit.
Mehrere Tags lassen sich mit **UND** oder **ODER** kombinieren; **Ohne Tags**
zeigt noch nicht einsortierte Projekte. **Alle** setzt sämtliche Filter zurück.
Die Textsuche berücksichtigt Code, Name, Beschreibung und Tag-Namen.
Im Projekteigenschaftendialog lassen sich Tags durch Kommas getrennt bearbeiten;
vorhandene Namen werden beim Tippen vorgeschlagen. Zentrales Umbenennen,
Zusammenführen und Entfernen erfolgt im Web unter **Tags verwalten**.
Erforderlich ist ein Server mit Projekt-Tags (Migration 0026); ältere Server
liefern weiterhin Projekte, jedoch ohne Tag-Funktionen.

## Teile-Tags

Teile und Baugruppen haben eigene, projektübergreifende Tags. Sie sind von den
Projekt-Tags getrennt. Im Teileigenschaftendialog bearbeitest du sie durch
Kommas getrennt.

Beim Speichern sendet das Addon `tags` als Liste von Namen. Der Server antwortet
weiterhin mit dem kommagetrennten String `tags`, den das Addon für die Anzeige
liest; das zusätzliche Feld `tag_items` wird derzeit nicht ausgewertet. Ein
fehlendes Feld lässt Zuordnungen unverändert, eine leere Liste entfernt alle
Tags. Ältere Server bleiben lesend nutzbar; das Bearbeiten von Teile-Tags setzt
einen Server mit dem neuen Tag-Vertrag voraus. Voraussetzung für die relationalen
Tags ist Server-Migration `0036` bis `0038`.

Beim Projektimport werden STEP- und STL-Dateien einer FCStd-Datei als
abhängige Dateien zugeordnet. Bei mehreren FCStd-Dateien wird die gewünschte
Datei ausgewählt; bei genau einer erfolgt die Zuordnung automatisch. Ohne
FCStd-Datei werden ein vorhandenes Projekt und ein FreeCAD-Teil ausgewählt.
Andere Dateitypen werden nicht importiert.
