# FreeCAD-PLM Connector

FreeCAD-PLM Connector bringt Projekte, Teile, Revisionen und kontrollierte Dateiabläufe
direkt in die CAD-Oberfläche. (Workbench und Paket heißen **FreeCAD-PLM Connector**; der Server
bleibt **FreeCAD-PLM**.)

![FreeCAD-PLM Connector mit Projektbrowser und Revisionsdetails](https://git.home.schumbi.de/ralf/freecad-plm-addon/raw/branch/main/Resources/Media/plm-workbench-overview.png)

## Alles Wichtige an einem Ort

- Projekte und Teile durchsuchen und ihre Metadaten pflegen.
- Revisionen schreibgeschützt öffnen oder für Änderungen auschecken.
- Root-Dateien und referenzierte Modelle gemeinsam einchecken.
- Aktive Checkouts wieder öffnen oder kontrolliert abbrechen.
- Neue FreeCAD-Teile mit `R0001` anlegen und direkt öffnen, ohne zuvor eine lokale Datei speichern zu müssen.
- Geometrische Varianten mit eigenen Revisionen und Druckprojekten aus den
  aktuellen FreeCAD-Parametern erstellen, einschließlich verknüpfter Dateien.
- Revisionsnotizen und Anmerkungen lesen und bearbeiten.
- Lokale Modellordner mit FCStd-, STEP- und STL-Dateien als Projektstand oder neues Projekt importieren.
- Aus Revisionen Druckprojekte anlegen, weitere PLM-Revisionen oder externe
  STL-Dateien als Quellen hinzufügen und den gemeinsamen 3MF-Arbeitsstand mit
  Bambu Studio oder OrcaSlicer synchronisieren.
- Revisionsaktionen aus der Web-Oberfläche über `freecad-plm://` direkt in
  FreeCAD öffnen, unter Linux und Windows sowie auch bei schon laufendem
  FreeCAD.

Dateien werden anhand des Server-Manifests und ihrer SHA-256-Prüfsummen
übertragen. Unveränderte Modelle und rein technische Speicherartefakte erzeugen
keine unnötigen Revisionen.

## Schnellstart

1. Die Workbench **FreeCAD-PLM Connector** auswählen.
2. **PLM-Verbindung aktivieren** öffnen.
3. Unter **Verbindungseinstellungen** Server-URL, API-Token und lokalen
   Workspace eintragen.
4. Ein Projekt, ein Teil und eine Revision auswählen.
5. Die Revision schreibgeschützt öffnen oder einen Checkout starten.

Beim FreeCAD-Start registriert das Addon den Web-Link-Handler automatisch für
den aktuellen Linux- oder Windows-Benutzer. Falls ein Browserlink nicht mehr
reagiert, kann die Zuordnung über `FreeCAD-PLM Connector -> Web-Link-Handler einrichten`
erneuert werden.

Für ein neues FreeCAD-Modell genügt **Neues Teil**: Name, optionale
Teilenummer und Typ eingeben und **Anlegen und öffnen** wählen. Das Addon
erzeugt die FCStd-Datei intern. Bei geöffnetem Projekt-Checkout wird sie dort
als `R0001` ergänzt, andernfalls in einem eigenen Checkout geöffnet.

Der lokale Workspace enthält Checkouts und zwischengespeicherte Revisionen. Der
Server bleibt die verbindliche Quelle für Revisionen und Checkout-Sperren.

STEP- und STL-Revisionen können schreibgeschützt geöffnet werden. Bearbeitbare Checkouts und Check-ins bleiben FCStd-Modellen vorbehalten.

Mit **Druckprojekt öffnen/erstellen** wird die ausgewählte Revision zur ersten
Quelle eines Druckprojekts. Weitere Quellen werden demselben Druckprojekt
zugeordnet; dessen 3MF-Datei ist der gemeinsame, veränderliche Arbeitsstand für
den Slicer. Der Slicer öffnet diese Datei als Projekt, sodass **Speichern**
beziehungsweise `Strg+S` direkt in den überwachten Arbeitsstand schreibt; die
Änderung wird anschließend automatisch synchronisiert.

## Varianten direkt in FreeCAD

Ab Version **0.1.10**: Ausgangsrevision öffnen, Parameter in FreeCAD ändern,
im PLM-Browser die Hauptrevision auswählen und unter **Mehr → Als neue Variante
speichern** einen Namen vergeben. Beispielsweise wird aus der Chipbox für
25 Chips eine eigene Ausführung für 20 Chips.

Geöffnete Parameter- und Referenzdateien werden mit ihren aktuellen Änderungen
kopiert. Die Variante erhält R0001 und einen eigenen Checkout. Quelle und
vorhandene Druckprojekte bleiben erhalten. **Varianten anzeigen** erlaubt den
Wechsel innerhalb der Teilefamilie.

Für die Variante ein eigenes Druckprojekt mit passender 3MF vorbereiten.
Danach diesen Slicerstand erneut öffnen oder den zugehörigen Druck über
Bambuddy wiederholen. Erforderlich sind ein Server mit Migration 0027,
Editor-/Adminrechte sowie `read`, `write` und `checkout`. Nach dem Update
FreeCAD neu starten.

## Berechtigungen

| Scope | Ermöglicht |
| --- | --- |
| `read` | Projekte, Teile, Revisionen, Druckprojekte, Notizen und Anmerkungen lesen |
| `write` | Teile und Druckprojekte anlegen/bearbeiten, Quellen zuordnen, importieren sowie Notizen und Anmerkungen bearbeiten |
| `checkout` | Modelle auschecken, einchecken, abbrechen und neue FCStd-Teile direkt öffnen |
| `admin` | Projekte und Projektmetadaten anlegen oder bearbeiten |

Für normale CAD-Arbeit einschließlich Teilanlage sind `read`, `write` und
`checkout` ausreichend. `admin` wird nur für Projektanlage und administrative
Projektabläufe benötigt.

## Dokumentation

Das ausführliche
[Addon-Handbuch](https://git.home.schumbi.de/ralf/freecad-plm/wiki/FreeCAD-Addon-Handbuch)
beschreibt Konfiguration und Arbeitsabläufe im Detail.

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
