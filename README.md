# NDVI Mission Planner 🚁

Automatische Missionsgenerierung für NDVI-Mapping mit INAV Multirotor.

> **Für KI-Fortsetzung:** Siehe [`AGENT_README.md`](AGENT_README.md) für vollständige technische Dokumentation.

## Features

- 🗺 **Browser-GUI** mit interaktiver Karte (Satellitenbild / OSM / Topo)
- 📂 KML & Shapefile Import (mehrere Felder gleichzeitig)
- 📍 **Startpunkt pro Feld** per Klick auf der Karte
- 🌾 Lawnmower-Muster mit Clipping an Feldgrenze (inkl. konkave Polygone)
- 🧭 Streifenrichtung: Nullspur aus KML / Längste Kante / Manuell / Automatisch
- 🔁 **Nearest-Neighbor-Optimierung** der Streifen-Reihenfolge (~10% kürzere Strecke)
- 🟩 Kameraabdeckung als grüne Flächen auf der Karte
- ⚙️ Alle Parameter per Slider einstellbar
- 💾 Export: INAV `.mission` (XML) + KML Vorschau + CSV
- 📸 `geotag_photos.py`: Georeferenzierung von Fotos mit Blackbox-Log

## Kamera

Optimiert für **Mapir Survey3W RGN** (Red 660nm / Green 550nm / NIR 850nm):

| Parameter | Wert |
|---|---|
| Sensor | Sony Exmor R IMX117, 6.2496×4.6872mm |
| Auflösung | 4032×3024px (12MP) |
| Brennweite | 3.37mm, f/2.8 |
| GSD | 4.6 cm/px @ 100m AGL |
| Trigger | PWM via HDMI-Port (2000µs) |

## Schnellstart

### Docker (empfohlen für Unraid)

```bash
docker compose up -d
```

Browser öffnen: `http://<server-ip>:8742`

### Manuell

```bash
pip install numpy pillow   # nur für die DGM1-Höhendaten (M-V); sonst reicht die Standardbibliothek
python3 gui.py
```

### Kommandozeile (ohne GUI)

```bash
python3 mission_planner.py feld1.kml feld2.kml
python3 mission_planner.py meinfeld.kml --altitude 100 --speed 10
```

**Optionen:**

| Parameter | Standard | Beschreibung |
|---|---|---|
| `--altitude N` | 100 | Flughöhe in Metern (AGL) |
| `--speed N` | 10 | Fluggeschwindigkeit (m/s) |
| `--overlap-side N` | 0.70 | Seitenüberlappung (0.0–1.0) |
| `--overshoot N` | 15 | Overshoot über Feldrand (m) |
| `--angle N` | auto | Streifenwinkel in Grad |
| `--output-dir DIR` | output | Ausgabeverzeichnis |

## Workflow

```
1. KML/SHP hochladen → Feld erscheint auf Satellitenbild
2. Streifenwinkel wählen (Nullspur / Längste Kante / Manuell)
3. Startpunkt pro Feld auf Karte klicken (optional)
4. "Mission berechnen" → Route + Kameraabdeckung auf Karte
5. .mission Datei herunterladen
6. In INAV Configurator laden → auf FC übertragen → fliegen
```

## Flugparameter (Mapir Survey3W @ 100m)

| Parameter | Wert | Hinweis |
|---|---|---|
| GSD | 4.6 cm/px | |
| Bildabdeckung | 185 × 139 m | |
| Streifenabstand (70%) | 55.6 m | |
| Geschwindigkeit | **10 m/s** | Max ohne IMU-Korrektur: 11 m/s |
| Kamera-Intervall | 2s (JPG) | |
| Längsüberlappung | ~86% | |
| Querüberlappung | 70% | |

## Mission-Format (INAV XML)

```xml
<missionitem no="1" action="WAYPOINT" lat="50.xxx" lon="10.xxx"
  alt="100" parameter1="1000" parameter2="0" parameter3="0" flag="0"/>
...
<missionitem no="N"   action="WAYPOINT" ... />  <!-- Rückkehr auf Arbeitshöhe -->
<missionitem no="N+1" action="RTH" alt="25" flag="165"/>
```

- `parameter1` = Geschwindigkeit in cm/s (1000 = 10 m/s)
- Letzter WP = WAYPOINT auf Arbeitshöhe (in INAV sichtbar)
- RTH mit `flag=0xa5` = Missionende

## Ausgabe

Pro Feld:
- `Feldname.mission` → direkt in INAV Configurator ladbar
- `Feldname_preview.kml` → Vorschau in Google Earth
- `Feldname_coverage.kml` → Kameraabdeckungs-Debug
- `UEBERSICHT_alle_felder.kml` → alle Felder
- `zusammenfassung.csv` → Statistik aller Felder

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

## Unraid Setup

| Einstellung | Wert |
|---|---|
| Repository | `ghcr.io/landwirt99/ndvi-mission-planer:latest` |
| Port | `8742:8742` |
| Volume | `/mnt/user/appdata/ndvi-planner/output:/app/output` |

## Geländefolge (Terrain Following)

- Höhenquelle in Mecklenburg-Vorpommern: **DGM1 (1 m)** vom LAiV M-V per WCS, © GeoBasis-DE/M-V (CC BY 4.0).
- Außerhalb von M-V oder bei Ausfall des Dienstes: Rückfall auf **EUDEM 25 m** (OpenTopoData).
- WP-Höhe = Gelände + AGL als absolute Höhe (`parameter3=1`). Zwischenpunkte per Douglas-Peucker, wenn das Gelände um mehr als die eingestellte Toleranz (% der Flughöhe, Standard 5 %) von der Geraden abweicht.
- Geländefolge und Toleranz sind global und pro Feld einstellbar. INAV erlaubt max. 120 Wegpunkte pro Mission.
- Für DGM1 werden `numpy` und `Pillow` benötigt (im Dockerfile enthalten).

## Lizenz

MIT
