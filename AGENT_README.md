# AGENT README – NDVI Mission Planner
## Technisches Übergabe-Dokument für KI-Fortsetzung

**Repo:** https://github.com/landwirt99/NDVI-Mission-Planer  
**Stand:** 2026-12-29  
**Sprache:** Python 3.12+ (Standardbibliothek; `numpy` + `Pillow` optional für DGM1), HTML/JS ohne Framework, Leaflet lokal  
**Ziel:** INAV-Missionsplanung für NDVI-Kartierung mit Mapir Survey3W RGN (Multirotor)

---

## Projektstruktur

```
Mapping/
├── mission_planner.py          # Kern: Lawnmower, Clipping, Geländefolge, INAV-Export, CLI
├── gui.py                      # Browser-GUI (HTML/JS als Python-String) + HTTP-Server Port 8742
├── geotag_photos.py            # Fotos mit Blackbox-Log georeferenzieren
├── cameras_mapir_survey3w_rgn.json  # ODM-Kameraparameter
├── Dockerfile, docker-compose.yml   # Port 8742, Volume ./output:/app/output
├── static/                     # Leaflet + Leaflet.draw lokal (kein CDN)
├── fields/                     # eigene KML-Feldgrenzen (lokal, NICHT im Repo)
└── output/                     # Ergebnisse (lokal, NICHT im Repo)
    ├── <Feld>.mission          # INAV XML-Mission
    ├── <Feld>_preview.kml      # Vorschau
    ├── UEBERSICHT_alle_felder.kml
    └── session.json            # gespeicherter GUI-Zustand (Felder, Parameter, Ergebnisse)
```

Nur per CLI zusätzlich: `<Feld>_coverage.kml`, `zusammenfassung.csv`.

**Datenschutz:** Keine eigenen Felder, Missionen, Logs, Tokens oder Pfade ins Repo. `fields/`, `output/`, `*.kml`, `*.mission` stehen in `.gitignore`. Keine Zugangsdaten in Dateien oder Remote-URLs (SSH-Key verwenden).

---

## Hardware & Kamera

| Komponente | Spezifikation |
|---|---|
| Flight Controller | SpeedyBee F405 V4, INAV 9.x |
| Kamera | Mapir Survey3W RGN (Sony IMX117, 6.2496×4.6872 mm, 1.55 µm Pixel) |
| Brennweite | 3.37 mm, f/2.8 |
| Auflösung | 4032×3024 px (12 MP) |
| Filter | RGN: Rot 660 nm / Grün 550 nm / NIR 850 nm |
| GSD | 4.6 cm/px @ 100 m AGL |
| Trigger | PWM via HDMI-Port (2000 µs), Mode „CAMERA CONTROL 1“ |

**Bildabdeckung @ 100 m:** Die lange Sensorseite (4032 px) liegt **parallel zur Flugrichtung**:
längs **185.4 m**, quer **139.1 m**. Das ist in `gui.py` (`SENSOR_*_MM`, `IMG_W_M`) und im Planer so umgesetzt.

INAV CLI für die Kamera:
```
set camera_control_mode = HARDWARE_PWM
set camera_control_key_delay = 2000
save
```

---

## Flugparameter (GUI-Defaults)

| Parameter | Wert | Bereich |
|---|---|---|
| Flughöhe | 100 m | 30–150 m |
| Geschwindigkeit | 10 m/s | 2–15 m/s |
| Kamera-Intervall | 2 s | 1–5 s, unter 1,5 s Warnung ⚠ (JPG-Limit der Kamera prüfen) |
| Seitenüberlappung | 70 % | 50–90 % |
| Overshoot | 15 m | 0–40 m |
| Geländefolge | aus | an/aus |
| Geländetoleranz | 5 % der Flughöhe | 2–15 % |

Abgeleitet (100 m, 70 %, 10 m/s, 2 s): Streifenabstand `139.1 × 0.30 = 41.7 m`, Längsüberlappung `1 − 20/185.4 ≈ 89 %`.
Die CLI hat eigene Defaults in `CONFIG` (u. a. `speed_ms = 9`).

---

## mission_planner.py

### Ablauf (`process_files` → `generate_lawnmower` → `build_inav_mission`)
1. KML (`parse_kml`) oder SHP (`parse_shp`) lesen; Nullspur-Winkel aus KML wenn vorhanden
2. Streifenwinkel: Nullspur / `"longest"` (längste Kante der **konvexen Hülle**) / `None` = kürzeste Strecke (`best_strip_angle`) / manuell
3. Polygon in rotiertes lokales System drehen, Streifen mit `strip_spacing = img_w × (1 − overlap_side)`;
   erster/letzter Streifen eine halbe Bildbreite (`img_w/2`) vom Rand, gleichmäßig verteilt (`n = ceil(span / spacing)`)
4. Clipping an der Polygongrenze (`clip_line_to_polygon`); mehrere Segmente pro Streifen bei Einbuchtungen
5. Reihenfolge: WP1 = nächster Einstiegspunkt am Startpunkt, kleine Seite zuerst, Streifen gleicher y (Einbuchtung) bleiben als Gruppe zusammen (`sequential_route_with_entry`)
6. Overshoot an den Streifenenden; bei Wegen außerhalb des Polygons Übergangspunkte (`insert_transition_waypoints`)
7. `generate_lawnmower` schreibt den verwendeten Winkel in `cfg["_angle_used"]` (die GUI braucht ihn zur Streifenerkennung für die Kameraabdeckung)

### Geländefolge (in `build_inav_mission`)
- Quelle: `make_mv_sampler()` holt pro Feld **ein** DGM1-Raster (1 m) vom WCS `https://www.geodaten-mv.de/dienste/dgm_wcs` (Coverage `mv_dgm`, `FORMAT=GTiff`, EPSG:4326, bilinear), nur innerhalb der M-V-Bounding-Box. Abtastung alle **5 m**.
- Rückfall: `fetch_elevations()` = OpenTopoData EUDEM 25 m, Batches à 100 Punkte, 1.1 s Pause, bis 4 Versuche bei Fehlern (HTTP 429). Abtastung alle **20 m**.
- Die verwendete Quelle landet in `cfg["_elev_source"]` und im Ergebnis als `elev_source`.
- WP-Höhe = Gelände + AGL, `parameter3 = 1` (absolute Höhe). Ohne Geländefolge: konstante Höhe, `parameter3 = 0`.
- Zwischenpunkte per **Douglas-Peucker** mit Toleranz `terrain_tol_pct × AGL / 100`.
- INAV-Limit: max. 120 Wegpunkte pro Mission (noch keine Warnung in der GUI).
- `numpy` + `Pillow` sind für DGM1 nötig; ohne sie wird still EUDEM genutzt.

### Mission-Export
```
WP1 … WPn   → WAYPOINT, alt, p1 = Geschwindigkeit in cm/s, p3 = 0 oder 1
WP n+1      → WAYPOINT am Startpunkt auf Arbeitshöhe (in INAV sichtbar)
WP n+2      → RTH, alt 25, flag = 0xA5 (165, Listenende)
```
RTH-Koordinaten = Startpunkt des Feldes (sonst WP1).

---

## gui.py

**Start:** `python3 gui.py` → http://127.0.0.1:8742 (Docker: `0.0.0.0`)

Das HTML/JS steckt als `r"""…"""`-String in `gui.py` (`HTML`), danach folgt `class Handler`. Nach Änderungen mindestens `python3 -c "import gui"` ausführen; JS-Syntaxfehler zeigen sich erst im Browser (Seite lädt dann ohne Felder).

### Funktionen
- KML/SHP-Upload, Felder zeichnen (Leaflet.draw), Felder bearbeiten
- Tab-Navigation, **Drawer pro Feld** mit allen Parametern
- Startpunkt pro Feld, Kameraabdeckung (grüne Rechtecke), Wayline, nummerierte Wegpunkte (Popup mit Höhe: MSL, Gelände, AGL)
- **Höhenprofil-Panel** unten mittig über der Karte (SVG, Wegpunkt-Nummern, Quelle + Attribution)
- Basemaps: Esri Satellit, Satellit + Straßen, OpenStreetMap, OpenTopoMap, Höhenkarte (Esri Topo)
- Layer-Overlays: Kameraabdeckung, Wayline, Wegpunkte, Felder
- Downloads: einzelne `.mission`, **ZIP mit allen Missionen**, Übersichts-KML
- Session wird nach jeder Änderung in `output/session.json` gespeichert und beim Laden wiederhergestellt

### Parameter-Auflösung (global ↔ pro Feld)
Jeder globale Parameter muss auch im Feld-Drawer existieren. Wird ein neuer Parameter ergänzt, sind **diese Stellen** anzufassen:
1. Globales Eingabeelement in der Sidebar
2. `getParams()` (Payload) und `getParamsRaw()` / `applyParamsRaw()` (Session)
3. `getFieldParam()` → `globalMap` (Defaultwert für den Drawer)
4. `openDrawer()` (Drawer-UI, Default aus dem globalen Wert)
5. `calculate()` → `_resolved` (feldspezifisch vor global)
6. Handler `/calculate` → `cfg_field[...]` (liest `_resolved`, dann `params`)

### API
```
GET  /                         → GUI
GET  /static/<datei>           → Leaflet etc.
GET  /download?file=<name>     → Datei aus output/ (nur Dateiname, keine Pfade)
GET  /download_zip?file=a&file=b → ZIP (.mission/.kml/.csv aus output/)
POST /upload                   → KML/SHP → fields[]
POST /calculate                → fields[] + params → results[]
POST /session/load, /session/save
```

### fields[] Format (JS → Python)
```json
{
  "name": "Feldname",
  "coords": [[lon, lat], ...],
  "nullspur_angle": 105.1,
  "color": "#ff4455",
  "start_point": {"lat": 50.000, "lon": 10.000},
  "params": { "altitude": "100", "terrain_follow": true, "terrain_tol": "5" },
  "_resolved": { "altitude_m": 100, "speed_ms": 10, "terrain_follow": true, "terrain_tol_pct": 5 }
}
```

### results[] (Auszug)
`name, waypoints[{lat,lon,alt,action,p3}], strips[], mission_file, area_ha, num_strips, num_waypoints, total_dist_m, flight_time_min, estimated_photos, gsd_cm, overlap_front_eff_pct, overlap_side_pct, elevation_profile[{d,alt,no}], terrain_follow, altitude_m, elev_source`

---

## geotag_photos.py

Fotos mit GPS aus dem INAV-Blackbox-Log versehen.
1. `blackbox_decode --merge-gps LOG.TXT` → `LOG.01.csv` + `LOG.01.event`
2. `python3 geotag_photos.py --log LOG.01.csv --photos /fotos/ --output /ausgabe/`
3. `--use-events`: Fotos der Reihe nach den Camera-Trigger-Events zuordnen (genauer, kein Zeitversatz)
4. ODM: `--cameras cameras_mapir_survey3w_rgn.json --band-combinations RGN`

---

## Blackbox-Analyse / Fehlersuche

Decoder: `blackbox_decode` aus iNavFlight/blackbox-tools (selbst bauen, `make obj/blackbox_decode`).

`navState` im Log entspricht den **Persistent-IDs** von INAV (nicht der internen Enum-Reihenfolge):

| navState | Bedeutung |
|---|---|
| 1 | IDLE |
| 7 | POSHOLD_3D_IN_PROGRESS |
| 10 / 11 / 12 | RTH_HEAD_HOME / RTH_LOITER_PRIOR_TO_LANDING / RTH_LANDING |
| 15 / 16 / 17 | WAYPOINT_INITIALIZE / PRE_ACTION / IN_PROGRESS |
| 36 | RTH_LOITER_ABOVE_HOME |

**Typischer Fehler:** Mission-Modus (`NAVWP`) aktiv, aber `navState` 10–12 und im Header `waypoints:0,0`. Es war keine gültige Mission im FC, INAV fällt dann auf RTH zurück („Fall-back to RTH if no mission loaded“). Lösung: im Configurator „Save Mission to FC“ **und** „Save Mission to EEPROM“, danach „Load Mission from FC“ zur Kontrolle.

Weitere INAV-Einstellungen mit Einfluss: `nav_wp_max_safe_distance` (100 m, Drohne am Missionsstart armieren), `nav_max_auto_speed` ≥ Missionsgeschwindigkeit, `nav_rth_allow_landing`, `nav_min_rth_distance` (unter 5 m landet RTH sofort).

---

## GitHub

```bash
# Nur funktionierende Zustände pushen (kein WIP)
git add -A
git commit -m "Beschreibung"
git push
```
Authentifizierung per SSH-Key. Der Remote ist `git@github.com:landwirt99/NDVI-Mission-Planer.git`. **Keine Zugangsdaten in Dateien, Remote-URLs oder Doku ablegen.**

---

## Offene Punkte

1. **Warnung bei mehr als 120 Wegpunkten** (INAV-Limit) in der GUI
2. **PWM-Trigger verkabeln**: Mapir HDMI-Port → Servo-Ausgang (Kabel „Survey3 HDMI PWM Trigger Exposure Strobe Cable“)
3. **ODM-Pipeline testen**: Fotos mit `geotag_photos.py` taggen, ODM mit `cameras_mapir_survey3w_rgn.json`, NDVI aus RGN rechnen
4. **Docker-Image neu bauen** nach größeren Änderungen (numpy/Pillow im Dockerfile)
5. Geländefolge außerhalb von M-V nutzt nur EUDEM 25 m (grob, wenige Meter Fehler)

---

## CONFIG-Defaults (mission_planner.py, CLI)

```python
CONFIG = {
    "altitude_m": 100,
    "speed_ms": 9,
    "capture_interval_s": 2.0,
    "strip_angle": None,        # None = kürzeste Strecke, Zahl = manuell, "longest" = längste Kante
    "hfov_deg": 87.0,
    "aspect_ratio": 4/3,
    "overlap_side": 0.70,
    "overlap_front": 0.70,
    "overshoot_m": 15,
    "wp_radius_cm": 500,
    "output_dir": "output",
}
```
Zusätzlich ohne Eintrag in `CONFIG`: `terrain_follow`, `terrain_tol_pct`, `start_lonlat`. Interne Rückgabewerte: `_angle_used`, `_elev_source`.
