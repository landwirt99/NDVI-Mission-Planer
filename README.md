# NDVI Mission Planner 🚁

Automatische Missionsgenerierung für NDVI-Mapping mit einem INAV-Multirotor und der Mapir Survey3W RGN.
KML/SHP-Felder rein, INAV-`.mission`-Dateien raus.

> **Für KI-Fortsetzung:** Siehe [`AGENT_README.md`](AGENT_README.md) für die technische Dokumentation.

## Features

- 🗺 **Browser-GUI** mit interaktiver Karte (Satellit, Satellit + Straßen, OpenStreetMap, OpenTopoMap, Höhenkarte Esri Topo)
- 📂 KML- & Shapefile-Import (mehrere Felder gleichzeitig) und Felder direkt auf der Karte zeichnen
- 🎛 **Parameter global und pro Feld**: jedes Feld kann alle Werte einzeln überschreiben (Drawer)
- 📍 **Startpunkt pro Feld** per Klick auf die Karte (Mission startet und endet dort)
- 🌾 Lawnmower-Muster mit Clipping an der Feldgrenze (auch konkave Polygone, Einbuchtungen)
- 🧭 Streifenrichtung: Nullspur aus KML / Längste Kante / Kürzeste Strecke / Manuell
- 🔁 Optimierte Streifenreihenfolge (WP1 = nächster Einstieg, Einbuchtungen als Block)
- ⛰ **Geländefolge**: WP-Höhe = Gelände + Flughöhe, mit Zwischenpunkten (siehe unten)
- 📈 **Höhenprofil** unter der Karte mit Wegpunkt-Nummern; Höhe pro Wegpunkt im Popup
- 🟩 Kameraabdeckung als grüne Flächen auf der Karte
- 💾 Session wird automatisch gespeichert (`output/session.json`)
- 📦 Export: INAV `.mission` (XML), KML-Vorschau, ZIP mit allen Missionen
- 📸 `geotag_photos.py`: Georeferenzierung von Fotos mit Blackbox-Log

## Screenshots

Beispielfeld `Feld_19` (62,8 ha).

| | |
|---|---|
| ![Übersicht](docs/screenshots/01_uebersicht_konstante_hoehe.jpg) | ![Geländefolge mit Höhenprofil](docs/screenshots/02_gelaendefolge_hoehenprofil.jpg) |
| Route, Kameraabdeckung und Ergebnis (konstante Höhe) | Geländefolge mit Höhenprofil und Wegpunkt-Nummern |
| ![Höhenkarte](docs/screenshots/04_hoehenkarte_esri_topo.jpg) | ![Streifenwinkel manuell](docs/screenshots/07_manuell_90grad.jpg) |
| Basemap „Höhenkarte (Esri Topo)“ | Streifenwinkel manuell (90° = O↔W) |

Weitere Ansichten: [Parameter-Tab](docs/screenshots/03_parameter_tab.jpg), [OpenTopoMap](docs/screenshots/05_opentopomap_uebersicht.jpg), [Kürzeste Strecke](docs/screenshots/06_kuerzeste_strecke.jpg).

## Kamera

Optimiert für **Mapir Survey3W RGN** (Red 660 nm / Green 550 nm / NIR 850 nm). Die lange Bildseite liegt parallel zur Flugrichtung.

| Parameter | Wert |
|---|---|
| Sensor | Sony Exmor R IMX117, 6.2496×4.6872 mm |
| Auflösung | 4032×3024 px (12 MP) |
| Brennweite | 3.37 mm, f/2.8 |
| GSD | 4.6 cm/px @ 100 m AGL |
| Bildabdeckung @ 100 m | 185.4 m längs × 139.1 m quer |
| Trigger | PWM via HDMI-Port (2000 µs) |

## Schnellstart

### Docker (empfohlen, z. B. für Unraid)

```bash
docker compose up -d
```

Browser öffnen: `http://<server-ip>:8742`

### Manuell

```bash
pip install numpy pillow   # nur für die DGM1-Höhendaten (M-V); sonst reicht die Standardbibliothek
python3 gui.py
```

Browser öffnen: `http://127.0.0.1:8742`

### Kommandozeile (ohne GUI)

```bash
python3 mission_planner.py feld1.kml feld2.kml
python3 mission_planner.py meinfeld.kml --altitude 100 --speed 10
```

| Parameter | Standard | Beschreibung |
|---|---|---|
| `--altitude N` | 100 | Flughöhe in Metern (AGL) |
| `--speed N` | 9 | Fluggeschwindigkeit (m/s); in der GUI ist der Standard 10 |
| `--overlap-side N` | 0.70 | Seitenüberlappung (0.0–1.0) |
| `--overshoot N` | 15 | Overshoot über den Feldrand (m) |
| `--angle N` | auto | Streifenwinkel in Grad |
| `--output-dir DIR` | output | Ausgabeverzeichnis |

Die Geländefolge ist nur in der GUI einstellbar. Die Kommandozeile erzeugt Missionen mit konstanter Höhe und schreibt zusätzlich `*_coverage.kml` und `zusammenfassung.csv`.

## Workflow

```
1. KML/SHP hochladen (oder Feld zeichnen) → Feld erscheint auf der Karte
2. Parameter global einstellen; pro Feld im Drawer bei Bedarf überschreiben
3. Startpunkt pro Feld auf die Karte klicken
4. "Mission berechnen" → Route, Kameraabdeckung, Höhenprofil
5. .mission herunterladen (einzeln im Drawer oder alle als ZIP)
6. In den INAV Configurator laden → auf den FC übertragen → EEPROM speichern → fliegen
```

## Parameter

| Parameter | Standard | Bereich | Hinweis |
|---|---|---|---|
| Flughöhe | 100 m | 30–150 m | AGL |
| Geschwindigkeit | 10 m/s | 2–15 m/s | |
| Kamera-Intervall | 2 s | 1–5 s | unter 1,5 s Warnung (⚠), prüfen ob die Kamera so schnell auslöst |
| Seitenüberlappung | 70 % | 50–90 % | |
| Overshoot | 15 m | 0–40 m | Wegpunkte über den Feldrand hinaus |
| Streifenwinkel | Nullspur | – | Nullspur / Längste Kante / Kürzeste Strecke / Manuell (0° = N↔S, 90° = O↔W) |
| Geländefolge | aus | – | siehe unten |
| Geländetoleranz | 5 % | 2–15 % | Anteil der Flughöhe, ab dem ein Zwischenpunkt gesetzt wird |

Beispiel @ 100 m, 70 % Seitenüberlappung, 10 m/s, 2 s: Streifenabstand 41.7 m, Längsüberlappung ca. 89 %.
Der erste und letzte Streifen liegen eine halbe Bildbreite (69.55 m) vom Feldrand entfernt.

## Geländefolge (Terrain Following)

- Höhenquelle in **Mecklenburg-Vorpommern**: DGM1 (1 m) vom LAiV M-V per WCS, © GeoBasis-DE/M-V (CC BY 4.0). Gelände wird alle 5 m abgetastet.
- **Außerhalb von M-V** oder wenn der Dienst nicht erreichbar ist: Rückfall auf EUDEM 25 m (OpenTopoData), Abtastung alle 20 m.
- WP-Höhe = Gelände + Flughöhe als **absolute Höhe** (`parameter3 = 1`, MSL).
- Zwischenpunkte per Douglas-Peucker: ein Punkt kommt dazu, wo das Gelände um mehr als die Toleranz (% der Flughöhe) von der Geraden zwischen zwei Wegpunkten abweicht.
- Geländefolge und Toleranz sind global und pro Feld einstellbar. Kleinere Toleranz = mehr Wegpunkte.
- INAV erlaubt **maximal 120 Wegpunkte** pro Mission.
- Das Modell zeigt nur das Gelände, keine Bäume, Gebäude oder Leitungen. Hindernisse bleiben Sache des Piloten.

## Mission-Format (INAV XML)

```xml
<missionitem no="1" action="WAYPOINT" lat="50.xxx" lon="10.xxx"
  alt="100" parameter1="1000" parameter2="0" parameter3="0" flag="0"/>
...
<missionitem no="N"   action="WAYPOINT" ... />  <!-- Rückkehr zum Startpunkt auf Arbeitshöhe -->
<missionitem no="N+1" action="RTH" alt="25" flag="165"/>
```

- `parameter1` = Geschwindigkeit in cm/s (1000 = 10 m/s)
- `parameter3` = 0: Höhe relativ zum Startpunkt, 1: absolute Höhe (Geländefolge)
- RTH mit `flag=165` (0xA5) markiert das Missionsende

## INAV vorbereiten

- Mission im Configurator laden, **„Save Mission to FC“** und **„Save Mission to EEPROM“**, dann mit **„Load Mission from FC“** kontrollieren. Ohne gültige Mission fliegt INAV im Missionsmodus (`NAV WP`) stattdessen **RTH**.
- Die Drohne am **Startpunkt der Mission** armieren. `nav_wp_max_safe_distance` (Standard 100 m) blockiert das Armieren, wenn WP1 weiter weg ist.
- `nav_max_auto_speed` muss mindestens der Missionsgeschwindigkeit entsprechen (10 m/s = 1000 cm/s), sonst wird gekappt.
- Empfohlen: `nav_mc_wp_slowdown` = ON, `nav_wp_enforce_altitude` = 0. Die Einstellungen `nav_fw_*` gelten nur für Flächenflugzeuge.
- Kamera-Auslösung per PWM: `camera_control_mode = HARDWARE_PWM`, Schalter auf den Mode „CAMERA CONTROL 1“.

## Ausgabe

GUI (Ordner `output/`):
- `<Feldname>.mission` – direkt im INAV Configurator ladbar
- `<Feldname>_preview.kml` – Vorschau in Google Earth
- `UEBERSICHT_alle_felder.kml` – alle Felder
- `session.json` – gespeicherter GUI-Zustand

Zusätzlich über die Kommandozeile: `<Feldname>_coverage.kml` und `zusammenfassung.csv`.
Der Button „Alle .mission Dateien (ZIP)“ lädt alle Missionen als eine ZIP-Datei.

## Eigene Felder

Eigene KML/SHP-Dateien gehören nicht ins Repository. Der Ordner `fields/` und alle `*.kml` stehen in der `.gitignore`.

## Georeferenzierung (geotag_photos.py)

```bash
# 1. Blackbox dekodieren
blackbox_decode --merge-gps LOG00005.TXT

# 2. Fotos mit GPS taggen (EXIF-Modus)
python3 geotag_photos.py \
  --log LOG00005.01.csv \
  --photos /fotos/ \
  --output /ausgabe/

# 3. Mit Camera-Trigger-Events (PWM-Trigger, genauer)
python3 geotag_photos.py \
  --log LOG00005.01.csv \
  --event LOG00005.01.event \
  --photos /fotos/ \
  --output /ausgabe/ \
  --use-events

# 4. ODM mit Kameraprofil
docker run opendronemap/odm \
  --cameras cameras_mapir_survey3w_rgn.json ...
```

Abhängigkeiten: `pip install piexif Pillow numpy` (optional GDAL für GeoTIFF).

## Unraid Setup

| Einstellung | Wert |
|---|---|
| Repository | `ghcr.io/landwirt99/ndvi-mission-planer:latest` (oder lokal per `docker compose build` bauen) |
| Port | `8742:8742` |
| Volume | `/mnt/user/appdata/ndvi-planner/output:/app/output` |

Das Dockerfile installiert `numpy` und `Pillow` für die DGM1-Höhendaten. Ohne beide fällt die Geländefolge still auf EUDEM zurück.

## Lizenz

Dieses Programm ist freie Software: Du kannst es unter den Bedingungen der **GNU General Public License Version 3** (oder, nach deiner Wahl, einer späteren Version) weitergeben und/oder ändern, siehe [`LICENSE`](LICENSE). Es wird ohne jede Gewährleistung verbreitet.

Mitgelieferte Bibliotheken in `static/`: [Leaflet](https://leafletjs.com) (BSD-2-Clause) und [Leaflet.draw](https://github.com/Leaflet/Leaflet.draw) (MIT). Beide sind mit der GPL kompatibel und behalten ihre eigenen Lizenzen.
Höhendaten Mecklenburg-Vorpommern: © GeoBasis-DE/M-V (CC BY 4.0). Kartenkacheln: Esri, OpenStreetMap, OpenTopoMap – jeweils mit eigenen Nutzungsbedingungen.
