# AGENT README – NDVI Mission Planner
## Maschinelles Übergabe-Dokument für KI-Fortsetzung

**Repo:** https://github.com/landwirt99/NDVI-Mission-Planer  
**Stand:** 2026-12-25  
**Sprache:** Python 3.14, HTML/JS (kein Framework), Leaflet.js lokal  
**Ziel:** INAV-Missionsplanung für NDVI-Kartierung mit Mapir Survey3W RGN  

---

## Projektstruktur

```
Mapping/
├── mission_planner.py          # Kern-Algorithmus (Lawnmower, Clipping, INAV-Export)
├── gui.py                      # Browser-GUI, HTTP-Server Port 8742
├── geotag_photos.py            # Georeferenzierung Fotos mit Blackbox-Log
├── cameras_mapir_survey3w_rgn.json  # ODM Kameraparameter
├── fields/                     # eigene KML-Feldgrenzen (lokal, nicht im Repo)
├── static/
│   ├── leaflet.js              # Leaflet lokal (kein CDN)
│   └── leaflet.css
└── output/                     # Generierte Missionen (wird neu erstellt)
    ├── Field_*.mission         # INAV XML-Mission
    ├── Field_*_preview.kml     # Vorschau-KML
    ├── Field_*_coverage.kml    # Kameraabdeckungs-KML (Debug)
    └── zusammenfassung.csv
```

---

## Hardware

| Komponente | Spezifikation |
|---|---|
| Flight Controller | SpeedyBee F405 V4 |
| Firmware | INAV 9.0.0 |
| Kamera | Mapir Survey3W RGN |
| Sensor | Sony Exmor R IMX117, 6.2496×4.6872mm, 1.55µm Pixel |
| Brennweite | 3.37mm, f/2.8 |
| Auflösung | 4032×3024px (12MP) |
| Filter | RGN: Rot 660nm / Grün 550nm / NIR 850nm |
| GSD | 4.6 cm/px @ 100m AGL |
| Trigger | PWM via HDMI-Port (2000µs) |

---

## Kamera-Konfiguration

```
# INAV CLI:
set camera_control_mode = HARDWARE_PWM
set camera_control_key_delay = 2000   # 2s Intervall
save
```

- Trigger nur wenn **Schalter an Fernbedienung** aktiv (Mode: CAMERA CONTROL 1)
- Exposure Strobe (3V3) für PPK-Logging verfügbar

---

## Flugparameter (Defaults)

| Parameter | Wert | Begründung |
|---|---|---|
| Flughöhe | 100m | GSD 4.6 cm/px |
| Geschwindigkeit | 10 m/s | Pitch ~16°, GSD-Fehler +4% akzeptabel |
| Kamera-Intervall | 2s | JPG-Modus max 1.5s/Foto |
| Längsüberlappung | ~86% | Berechnet aus 10 m/s × 2s = 20m Abstand |
| Querüberlappung | 70% | Streifenabstand = 185.4m × 0.30 = 55.6m |
| Overshoot | 15m | Nicht erhöhen wegen Nachbarfeldern |

**Wichtig:** Bei 10 m/s ohne IMU-Korrektur ist GSD-Fehler +4% – für NDVI akzeptabel.
Maximale sinnvolle Geschwindigkeit ohne IMU-Korrektur: **11 m/s** (5% GSD-Fehler).

---

## mission_planner.py – Algorithmus

### Lawnmower-Algorithmus
1. KML/SHP Polygon einlesen
2. Streifenwinkel bestimmen (Nullspur aus KML / längste Kante / auto / manuell)
3. Polygon in rotiertes Koordinatensystem drehen
4. Streifen von min_y bis max_y mit `strip_spacing = img_w × (1 - overlap_side)`
5. Clipping: `clip_line_to_polygon()` → Segmente pro Streifen
6. Bei Mehrfach-Segmenten (Einbuchtungen): Zickzack-Vermeidung durch Lücken-Prüfung
7. **Nearest-Neighbor-Optimierung**: Kürzeste Reihenfolge der Streifen-Gruppen
   - Gruppen = Streifen mit gleicher y (Einbuchtungs-Segmente bleiben zusammen)
   - Ohne Startpunkt: alle Einstiegspunkte testen, kürzeste wählen
   - Mit Startpunkt: Nearest-Neighbor ab Startpunkt
8. Letzter Streifen: `y = max_y - strip_spacing/2` (beide Seiten abgedeckt)

### INAV Mission Export
```
WP1 ... WPN    → WAYPOINT, Arbeitshöhe 100m, speed=1000 (10 m/s in cm/s)
WP(N+1)        → WAYPOINT, Arbeitshöhe 100m, RTH-Koordinaten (sichtbar in INAV)
WP(N+2)        → RTH, 25m, flag=0xa5 (letzter WP)
```

### Bekannte Einschränkungen / Bugs / TODO
- **Schräge Feldgrenzen**: Ein Randstreifen kann eine Feldecke nicht vollständig abdecken
  → Problem liegt in der Geometrie der schrägen Feldgrenze
- **Einbuchtungs-Streifen**: Je 2 Segmente → 4 WPs
  → Nearest-Neighbor behandelt sie als Gruppe ✅
- **Letzter Streifen**: Früher mit threshold-Suche, jetzt einfach `max_y - spacing/2`
  → Bei sehr unregelmäßigen Feldern prüfen

---

## gui.py – Browser-GUI

**Start:** `python3 gui.py` → http://127.0.0.1:8742  
**Docker:** Port 8742, `0.0.0.0`

### Wichtige Funktionen
- KML/SHP Upload per Drag&Drop oder Button
- Satellitenkarte (Esri) + Leaflet lokal
- **Startpunkt pro Feld**: Jedes Feld hat eigenen Startpunkt-Button
- **Kameraabdeckung**: Grüne Rechtecke (verlängert um halbe Bildlänge)
- **Layer-Toggle**: Coverage, Wayline, WPs, Felder einzeln ein/ausblendbar
- Streifenwinkel: Automatisch (Nullspur) / Längste Kante / Manuell
- Geschwindigkeit → Längsüberlappung wird berechnet (Farbwarnung bei <70%)

### API Endpoints
```
POST /upload    → KML/SHP → gibt fields[] zurück
POST /calculate → fields[] + params → gibt results[] mit waypoints, strips zurück
GET  /download/<dateiname> → Datei aus output/
```

### fields[] Format (JS → Python)
```json
{
  "name": "Feldname",
  "coords": [[lon, lat], ...],
  "nullspur_angle": 105.1,
  "color": "#ff4455",
  "start_point": {"lat": 50.000, "lon": 10.000}  // null wenn nicht gesetzt
}
```

---

## geotag_photos.py – Georeferenzierung

**Zweck:** Fotos mit GPS-Koordinaten aus INAV Blackbox-Log versehen  
**Workflow:**
1. `blackbox_decode --merge-gps LOG.TXT` → `LOG.01.csv` + `LOG.01.event`
2. `python3 geotag_photos.py --log LOG.01.csv --photos /fotos/ --output /ausgabe/`
3. Optionen: `--use-events` (Camera-Trigger-Events statt EXIF), `--geotiff`

**Event-Modus** (empfohlen mit PWM-Trigger):
- INAV schreibt `{"name":"Camera control", "time":...}` in `.event`-Datei
- Fotos werden der Reihe nach den Events zugeordnet (1. Foto → 1. Event)
- Kein Zeitversatz nötig

**ODM-Integration:**
```bash
# cameras.json mitgeben für bessere Rekonstruktion:
docker run opendronemap/odm \
  --cameras /datasets/cameras_mapir_survey3w_rgn.json \
  --band-combinations RGN \
  ...
```

---

## Blackbox-Log Analyse (Referenz)

Logs auf SD-Karte: `<SD-Karte>/LOGS/`  
Decoder: `blackbox_decode` (iNavFlight/blackbox-tools)

```bash
blackbox_decode --merge-gps --output /tmp/csv/ LOG00005.TXT
# Erzeugt: LOG00005.01.csv, LOG00005.01.event, LOG00005.01.gps.gpx
```

---

## GitHub

```bash
# Nur funktionierende Zustände pushen (kein WIP)
git add -A
git commit -m "Beschreibung"
git push
```

Authentifizierung per SSH-Key oder Token über den Credential-Helper – **keine Zugangsdaten in Dateien oder Remote-URLs ablegen.**

---

## Offene Punkte / Nächste Schritte

1. **PWM-Trigger verkabeln**: Mapir HDMI-Port → SpeedyBee Servo-Ausgang
   - Kabel: "Survey3 HDMI PWM Trigger Exposure Strobe Cable" (Mapir Shop)
   - INAV: `camera_control_mode = HARDWARE_PWM`, Servo-Pin zuweisen
   - Schalter: Mode "CAMERA CONTROL 1" auf Fernbedienungs-Schalter legen

2. **ODM-Pipeline testen**: 
   - Fotos von echtem Flug mit `geotag_photos.py` taggen
   - ODM mit `cameras_mapir_survey3w_rgn.json` laufen lassen
   - NDVI-Raster aus RGN-Kanälen berechnen

3. **Docker-Image aktualisieren** (docker-compose.yml vorhanden):
   - Nach größeren Änderungen neu bauen und auf Unraid deployen

---

## CONFIG-Defaults (mission_planner.py)

```python
CONFIG = {
    "altitude_m":         100.0,
    "speed_ms":           10.0,       # 10 m/s Standard
    "overlap_side":       0.30,       # 70% Querüberlappung → 30% Abstand
    "overlap_front":      0.87,       # wird aus speed berechnet
    "capture_interval_s": 2.0,
    "overshoot_m":        15.0,
    "strip_angle":        None,       # None=auto, float=manuell, "longest"=längste Kante
    "hfov_deg":           87.0,       # real berechnet aus Sensor-Daten
    "aspect_ratio":       4/3,
    "wp_radius_cm":       500,        # nicht mehr in P3 verwendet
}
```
