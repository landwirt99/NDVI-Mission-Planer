#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 landwirt99
"""
geotag_photos.py
================
Georeferenzierung von Mapir Survey3W Fotos mit INAV Blackbox-Log-Daten.

Die Kamera wird per PWM-Trigger vom Flight Controller (FC) ausgelöst,
sodass der FC-Zeitstempel des Auslösemoments exakt bekannt ist.

Ablauf:
  1. INAV Blackbox-CSV einlesen (dekodiert mit blackbox_decode --merge-gps)
  2. Fotos einlesen, EXIF-Zeit auslesen
  3. GPS-Position per linearer Interpolation zuweisen
  4. Nickwinkel- und Rollwinkel-Korrektur der Bildmitte
  5. Korrigierte GPS-Koordinaten in EXIF der Kopie schreiben
  6. CSV-Export mit allen Metadaten
  7. Optional: GeoTIFF erstellen (benötigt GDAL)

Verwendung:
  python3 geotag_photos.py --log LOG00005.01.csv --photos /pfad/fotos/ \
      --output /pfad/ausgabe/ [--time-offset 0.0] [--altitude 100] [--geotiff]

Abhängigkeiten:
  pip install piexif Pillow numpy
  (optional) pip install gdal / apt install python3-gdal
"""

import argparse
import csv
import math
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

try:
    from PIL import Image
    import piexif
except ImportError:
    print("Fehler: Bitte 'Pillow' und 'piexif' installieren:  pip install Pillow piexif")
    sys.exit(1)

try:
    from osgeo import gdal, osr
    GDAL_AVAILABLE = True
except ImportError:
    GDAL_AVAILABLE = False

# ---------------------------------------------------------------------------
# Kamera-Konstanten (Mapir Survey3W)
# ---------------------------------------------------------------------------
SENSOR_WIDTH_MM   = 6.2496   # Sensor-Breite in mm
SENSOR_HEIGHT_MM  = 4.6872   # Sensor-Höhe in mm
FOCAL_LENGTH_MM   = 3.37     # Brennweite in mm
IMAGE_WIDTH_PX    = 4032     # Bildbreite in Pixel
IMAGE_HEIGHT_PX   = 3024     # Bildhöhe in Pixel


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def parse_log_start_datetime(csv_path: str) -> datetime:
    """
    Liest den Blackbox-Header und extrahiert die Log-Startzeit.
    Erwartet eine Zeile der Form:
        H Log start datetime:2026-05-30T10:00:09.128+01:00
    Gibt einen timezone-aware datetime in UTC zurück.
    """
    with open(csv_path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("H Log start datetime:"):
                raw = line.strip().split(":", 1)[1]
                # ISO-8601 mit Offset parsen (Python ≥3.7)
                dt = datetime.fromisoformat(raw)
                # In UTC umrechnen
                return dt.astimezone(timezone.utc)
    # Fallback: Epoch – Warnung ausgeben
    print("  WARNUNG: 'H Log start datetime' nicht im Log gefunden. Verwende Unix-Epoch als Startzeit.")
    return datetime(1970, 1, 1, tzinfo=timezone.utc)


def load_blackbox_log(csv_path: str):
    """
    Liest das dekodierte Blackbox-CSV ein.

    Rückgabe: Liste von Dicts mit den Schlüsseln:
        time_us, abs_utc, lat, lon, alt, roll, pitch, yaw, speed, course
    Nur Zeilen mit gültigem GPS-Fix (lat != 0, lon != 0) werden übernommen.
    """
    log_start = parse_log_start_datetime(csv_path)
    print(f"  Log-Startzeit (UTC): {log_start.isoformat()}")

    rows = []
    with open(csv_path, "r", encoding="utf-8", errors="replace") as fh:
        # Header-Kommentarzeilen (beginnen mit 'H ') überspringen
        filtered_lines = (ln for ln in fh if not ln.startswith("H "))
        reader = csv.DictReader(filtered_lines)

        # Spaltennamen normalisieren (Leerzeichen entfernen)
        for raw_row in reader:
            row = {k.strip(): v.strip() for k, v in raw_row.items() if k}
            try:
                time_us = int(row["time (us)"])
                lat     = float(row["GPS_coord[0]"])
                lon     = float(row["GPS_coord[1]"])
                alt     = float(row.get("GPS_altitude", 0))
                # Lagewinkel werden mit Faktor 0.1° gespeichert
                roll    = float(row.get("attitude[0]", 0)) * 0.1
                pitch   = float(row.get("attitude[1]", 0)) * 0.1
                yaw     = float(row.get("attitude[2]", 0)) * 0.1
                speed   = float(row.get("GPS_speed (m/s)", 0))
                course  = float(row.get("GPS_ground_course", 0))
            except (KeyError, ValueError):
                continue  # Unvollständige Zeile überspringen

            # Nur Zeilen mit GPS-Fix übernehmen
            if lat == 0.0 and lon == 0.0:
                continue

            abs_utc = log_start + timedelta(microseconds=time_us)
            rows.append(dict(
                time_us=time_us,
                abs_utc=abs_utc,
                lat=lat,
                lon=lon,
                alt=alt,
                roll=roll,
                pitch=pitch,
                yaw=yaw,
                speed=speed,
                course=course,
            ))

    print(f"  {len(rows)} gültige GPS-Zeilen eingelesen.")
    return rows, log_start


def load_trigger_events(event_path: str, log_start: datetime) -> list:
    """
    Liest Camera-Control-Events aus der .event-Datei des Blackbox-Decoders.

    INAV schreibt bei jedem Kamera-Trigger einen Event:
        {"name":"Camera control", "time":<microseconds>}

    Die Events werden nach Zeit sortiert zurückgegeben als Liste von datetime-Objekten (UTC).
    Fotos werden der Reihe nach den Events zugeordnet (1. Foto → 1. Event usw.)
    """
    import json

    event_path = Path(event_path)
    if not event_path.exists():
        return []

    trigger_times = []
    with open(event_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                evt = json.loads(line)
                if "camera" in evt.get("name", "").lower():
                    t_us = int(evt["time"])
                    utc  = log_start + timedelta(microseconds=t_us)
                    trigger_times.append(utc)
            except (json.JSONDecodeError, KeyError, ValueError):
                pass

    trigger_times.sort()
    print(f"  {len(trigger_times)} Camera-Trigger-Events gefunden.")
    return trigger_times


    """
    Liest DateTimeOriginal aus den EXIF-Daten eines Fotos.
    Rückgabe: datetime-Objekt (naive, Kamera-Lokalzeit) oder None.
    """
    try:
        exif_dict = piexif.load(image_path)
        exif_tag  = exif_dict.get("Exif", {})
        raw = exif_tag.get(piexif.ExifIFD.DateTimeOriginal, None)
        if raw:
            if isinstance(raw, bytes):
                raw = raw.decode("ascii", errors="replace")
            return datetime.strptime(raw, "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return None


def estimate_time_offset(log_rows: list, photo_times: list) -> float:
    """
    Schätzt den Zeitversatz zwischen Kamera-Uhr (naive) und FC-Uhr (UTC) in Sekunden.
    Methode: Median der Differenzen zwischen dem jeweils nächsten Log-Eintrag
             und dem Foto-Zeitstempel.
    Gibt Offset in Sekunden zurück: photo_time_utc = photo_time_naive + offset
    """
    if not log_rows or not photo_times:
        return 0.0

    log_ts = np.array([r["abs_utc"].timestamp() for r in log_rows])
    offsets = []
    for pt in photo_times:
        if pt is None:
            continue
        pt_ts = pt.timestamp()  # naive → assume UTC for estimation
        idx = np.argmin(np.abs(log_ts - pt_ts))
        offsets.append(log_ts[idx] - pt_ts)

    if not offsets:
        return 0.0
    median_offset = float(np.median(offsets))
    print(f"  Geschätzter Zeitversatz Kamera→FC: {median_offset:.2f} s")
    return median_offset


def interpolate_gps(log_rows: list, target_utc: datetime) -> dict | None:
    """
    Interpoliert GPS-Daten linear für einen gegebenen UTC-Zeitstempel.
    Gibt None zurück, wenn der Zeitstempel außerhalb des Log-Bereichs liegt.
    """
    target_ts = target_utc.timestamp()
    log_ts    = [r["abs_utc"].timestamp() for r in log_rows]

    if target_ts < log_ts[0] or target_ts > log_ts[-1]:
        return None  # Außerhalb des Log-Bereichs

    # Binärsuche nach dem nächsten Eintrag
    idx = np.searchsorted(log_ts, target_ts)
    idx = min(max(idx, 1), len(log_rows) - 1)

    r0 = log_rows[idx - 1]
    r1 = log_rows[idx]
    dt = log_ts[idx] - log_ts[idx - 1]
    if dt == 0:
        t = 0.0
    else:
        t = (target_ts - log_ts[idx - 1]) / dt

    def lerp(a, b):
        return a + t * (b - a)

    # Yaw-Winkel zirkulär interpolieren (0–360°)
    yaw0, yaw1 = r0["yaw"], r1["yaw"]
    diff = ((yaw1 - yaw0 + 180) % 360) - 180
    yaw_interp = (yaw0 + t * diff) % 360

    return dict(
        lat    = lerp(r0["lat"],    r1["lat"]),
        lon    = lerp(r0["lon"],    r1["lon"]),
        alt    = lerp(r0["alt"],    r1["alt"]),
        roll   = lerp(r0["roll"],   r1["roll"]),
        pitch  = lerp(r0["pitch"],  r1["pitch"]),
        yaw    = yaw_interp,
        speed  = lerp(r0["speed"],  r1["speed"]),
        course = lerp(r0["course"], r1["course"]),
    )


def apply_attitude_correction(lat: float, lon: float, alt_m: float,
                               pitch_deg: float, roll_deg: float,
                               course_deg: float) -> tuple[float, float, float]:
    """
    Korrigiert die GPS-Position der Bildmitte anhand von Pitch und Roll.

    Koordinatensystem:
      - Pitch negativ = Nase nach unten (Vorwärtsflug) → Bildmitte verschiebt
        sich nach HINTEN relativ zur FC-Position.
      - Roll positiv  = rechte Seite runter           → Bildmitte nach LINKS.
      - Flugrichtung  = GPS_ground_course (Grad von Nord, im Uhrzeigersinn).

    Rückgabe: (lat_korr, lon_korr, versatz_m)
    """
    pitch_rad   = math.radians(pitch_deg)
    roll_rad    = math.radians(roll_deg)
    course_rad  = math.radians(course_deg)

    # Versatz in der Flugrichtungsebene (Vorwärts/Rückwärts)
    # tan(pitch) × altitude ergibt den Versatz in Metern entlang der Flugrichtung.
    # Nase runter (pitch < 0) → Bildmitte liegt hinter dem FC → positives Offset
    # entgegen der Flugrichtung.
    forward_m = -alt_m * math.tan(pitch_rad)   # Vorzeichen: vorwärts positiv
    side_m    = -alt_m * math.tan(roll_rad)    # Vorzeichen: links positiv

    # Vektoren in NED-Koordinaten (North-East)
    north_m = forward_m * math.cos(course_rad) - side_m * math.sin(course_rad)
    east_m  = forward_m * math.sin(course_rad) + side_m * math.cos(course_rad)

    # Meter → Grad (Näherung für kleine Abstände)
    # 1° Breitengrad ≈ 111 320 m
    # 1° Längengrad  ≈ 111 320 m × cos(lat)
    lat_korr = lat + north_m / 111_320.0
    lon_korr = lon + east_m  / (111_320.0 * math.cos(math.radians(lat)))

    versatz_m = math.sqrt(forward_m**2 + side_m**2)
    return lat_korr, lon_korr, versatz_m


# ---------------------------------------------------------------------------
# EXIF-Schreibe-Hilfsfunktionen
# ---------------------------------------------------------------------------

def _decimal_to_dms_rational(deg: float) -> list:
    """Konvertiert Dezimalgrad → (Grad, Minuten, Sekunden) als Rational-Tupel."""
    deg  = abs(deg)
    d    = int(deg)
    m    = int((deg - d) * 60)
    s    = (deg - d - m / 60) * 3600
    # Rational: (Zähler, Nenner)
    return [(d, 1), (m, 1), (int(s * 10000), 10000)]


def write_gps_exif(src_path: str, dst_path: str,
                   lat: float, lon: float, alt: float) -> None:
    """
    Schreibt GPS-Koordinaten in die EXIF-Daten einer Bilddatei.
    Liest EXIF aus src_path, fügt GPS hinzu und speichert nach dst_path.
    """
    img = Image.open(src_path)

    try:
        exif_dict = piexif.load(src_path)
    except Exception:
        exif_dict = {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}}

    lat_ref = "N" if lat >= 0 else "S"
    lon_ref = "E" if lon >= 0 else "W"

    gps_ifd = {
        piexif.GPSIFD.GPSLatitudeRef:  lat_ref.encode(),
        piexif.GPSIFD.GPSLatitude:     _decimal_to_dms_rational(lat),
        piexif.GPSIFD.GPSLongitudeRef: lon_ref.encode(),
        piexif.GPSIFD.GPSLongitude:    _decimal_to_dms_rational(lon),
        piexif.GPSIFD.GPSAltitudeRef:  0,  # 0 = über Meeresspiegel
        piexif.GPSIFD.GPSAltitude:     (int(alt * 100), 100),
    }
    exif_dict["GPS"] = gps_ifd

    exif_bytes = piexif.dump(exif_dict)
    img.save(dst_path, exif=exif_bytes, quality=95)


# ---------------------------------------------------------------------------
# GeoTIFF-Erstellung
# ---------------------------------------------------------------------------

def create_geotiff(src_path: str, dst_path: str,
                   lat_korr: float, lon_korr: float, alt_m: float) -> None:
    """
    Erstellt ein georeferenziertes GeoTIFF aus einem JPG-Foto.

    GSD-Berechnung (Mapir Survey3W @ angegebener Höhe):
      GSD = (Sensorgröße_mm / Brennweite_mm) × Höhe_m / Bildpixel
    """
    if not GDAL_AVAILABLE:
        print("    WARNUNG: GDAL nicht verfügbar – GeoTIFF übersprungen.")
        return

    # Bodenauflösung in m/px
    gsd_x = (SENSOR_WIDTH_MM  / FOCAL_LENGTH_MM) * alt_m / IMAGE_WIDTH_PX
    gsd_y = (SENSOR_HEIGHT_MM / FOCAL_LENGTH_MM) * alt_m / IMAGE_HEIGHT_PX

    # Bildmitte → obere linke Ecke
    # 1° Längengrad ≈ 111 320 m × cos(lat)
    px_per_deg_lon = 111_320.0 * math.cos(math.radians(lat_korr))
    px_per_deg_lat = 111_320.0

    lon_per_px =  gsd_x / px_per_deg_lon
    lat_per_px = -gsd_y / px_per_deg_lat   # Negativ: Bild wächst nach unten

    lon_ul = lon_korr - (IMAGE_WIDTH_PX  / 2) * lon_per_px
    lat_ul = lat_korr - (IMAGE_HEIGHT_PX / 2) * lat_per_px

    # GeoTransform: (lon_oben_links, Pixel_Breite_in_Grad, Rotation,
    #                lat_oben_links, Rotation,  Pixel_Höhe_in_Grad)
    geo_transform = (lon_ul, lon_per_px, 0.0, lat_ul, 0.0, lat_per_px)

    # Quellbild mit GDAL öffnen
    src_ds = gdal.Open(src_path)
    if src_ds is None:
        print(f"    FEHLER: GDAL kann {src_path} nicht öffnen.")
        return

    driver  = gdal.GetDriverByName("GTiff")
    bands   = src_ds.RasterCount
    dst_ds  = driver.Create(dst_path, IMAGE_WIDTH_PX, IMAGE_HEIGHT_PX,
                            bands, gdal.GDT_Byte,
                            options=["COMPRESS=LZW", "TILED=YES"])

    dst_ds.SetGeoTransform(geo_transform)

    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)  # WGS84
    dst_ds.SetProjection(srs.ExportToWkt())

    for b in range(1, bands + 1):
        band_data = src_ds.GetRasterBand(b).ReadAsArray()
        dst_ds.GetRasterBand(b).WriteArray(band_data)

    dst_ds.FlushCache()
    src_ds = None
    dst_ds = None


# ---------------------------------------------------------------------------
# Hauptprogramm
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Georeferenzierung von Mapir Survey3W Fotos mit INAV Blackbox-Log"
    )
    parser.add_argument("--log",         required=True,  help="Pfad zur dekodierten Blackbox-CSV")
    parser.add_argument("--event",       default=None,   help="Pfad zur .event-Datei (blackbox_decode Output)")
    parser.add_argument("--photos",      required=True,  help="Ordner mit JPG-Fotos")
    parser.add_argument("--output",      required=True,  help="Ausgabeordner")
    parser.add_argument("--use-events",  action="store_true",
                        help="Camera-Trigger-Events aus .event-Datei nutzen statt EXIF-Zeit")
    parser.add_argument("--time-offset", type=float, default=None,
                        help="Manueller Zeitversatz Kamera→FC in Sekunden (Standard: automatisch)")
    parser.add_argument("--altitude",    type=float, default=100.0,
                        help="Flughöhe in Metern (Standard: 100)")
    parser.add_argument("--geotiff",     action="store_true",
                        help="GeoTIFF für jedes Foto erstellen (benötigt GDAL)")
    args = parser.parse_args()

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    print("\n=== Schritt 1: Blackbox-Log einlesen ===")
    log_rows, log_start = load_blackbox_log(args.log)
    if not log_rows:
        print("FEHLER: Keine gültigen GPS-Daten im Log. Abbruch.")
        sys.exit(1)

    print("\n=== Schritt 2: Fotos einlesen ===")
    photo_dir = Path(args.photos)
    photo_files = sorted(photo_dir.glob("*.jpg")) + sorted(photo_dir.glob("*.JPG"))
    if not photo_files:
        print(f"FEHLER: Keine JPG-Fotos in {args.photos} gefunden. Abbruch.")
        sys.exit(1)
    print(f"  {len(photo_files)} Fotos gefunden.")

    # Event-Modus: Camera-Trigger-Events aus .event-Datei nutzen
    if args.use_events:
        print("\n=== Schritt 2b: Camera-Trigger-Events einlesen ===")
        event_path = args.event or args.log.replace(".csv", ".event")
        trigger_events = load_trigger_events(event_path, log_start)
        if not trigger_events:
            print("WARNUNG: Keine Camera-Trigger-Events gefunden. Fallback auf EXIF-Zeit.")
            args.use_events = False
        elif len(trigger_events) != len(photo_files):
            print(f"  WARNUNG: {len(trigger_events)} Events ≠ {len(photo_files)} Fotos!")
            print("  Fotos werden der Reihe nach den Events zugeordnet (kürzere Liste bestimmt).")
        else:
            print(f"  ✅ {len(trigger_events)} Events = {len(photo_files)} Fotos – perfekte Zuordnung.")

    # EXIF-Zeiten auslesen (wird auch als Fallback genutzt)
    photo_times_naive = [read_exif_datetime(str(p)) for p in photo_files]
    missing = sum(1 for t in photo_times_naive if t is None)
    if missing and not args.use_events:
        print(f"  WARNUNG: {missing} Fotos ohne EXIF-DateTimeOriginal.")

    print("\n=== Schritt 3: Zeitstempel zuweisen ===")
    if args.use_events and trigger_events:
        # Event-Modus: Fotos direkt nach Reihenfolge den Trigger-Events zuordnen
        n_pairs = min(len(photo_files), len(trigger_events))
        photo_times_utc = trigger_events[:n_pairs] + [None] * (len(photo_files) - n_pairs)
        print(f"  Event-Modus: {n_pairs} Foto-Event-Paare.")
        time_offset_s = 0.0
    elif args.time_offset is not None:
        time_offset_s = args.time_offset
        print(f"  Manueller Zeitversatz: {time_offset_s:.2f} s")
        photo_times_utc = []
        for t in photo_times_naive:
            if t is None:
                photo_times_utc.append(None)
            else:
                utc_ts = t.replace(tzinfo=timezone.utc).timestamp() + time_offset_s
                photo_times_utc.append(datetime.fromtimestamp(utc_ts, tz=timezone.utc))
    else:
        time_offset_s = estimate_time_offset(log_rows, photo_times_naive)
        photo_times_utc = []
        for t in photo_times_naive:
            if t is None:
                photo_times_utc.append(None)
            else:
                utc_ts = t.replace(tzinfo=timezone.utc).timestamp() + time_offset_s
                photo_times_utc.append(datetime.fromtimestamp(utc_ts, tz=timezone.utc))

    print("\n=== Schritte 4–5: GPS interpolieren, Korrektur & EXIF schreiben ===")
    csv_rows      = []
    n_tagged      = 0
    n_skipped     = 0
    versatz_liste = []

    for i, (photo_path, t_utc) in enumerate(zip(photo_files, photo_times_utc)):
        print(f"  [{i+1:3d}/{len(photo_files)}] {photo_path.name}", end=" … ")

        if t_utc is None:
            print("ÜBERSPRUNGEN (kein EXIF-Zeitstempel)")
            n_skipped += 1
            csv_rows.append({
                "dateiname": photo_path.name,
                "utc_zeit": "",
                "lat_original": "", "lon_original": "",
                "lat_korrigiert": "", "lon_korrigiert": "",
                "alt": "", "pitch": "", "roll": "", "yaw": "", "versatz_m": "",
            })
            continue

        gps = interpolate_gps(log_rows, t_utc)
        if gps is None:
            print(f"ÜBERSPRUNGEN (Zeitstempel {t_utc.isoformat()} außerhalb Log-Bereich)")
            n_skipped += 1
            csv_rows.append({
                "dateiname": photo_path.name,
                "utc_zeit": t_utc.isoformat(),
                "lat_original": "", "lon_original": "",
                "lat_korrigiert": "", "lon_korrigiert": "",
                "alt": "", "pitch": "", "roll": "", "yaw": "", "versatz_m": "",
            })
            continue

        # Höhe: aus Log oder Argument verwenden
        alt_m = gps["alt"] if gps["alt"] > 0 else args.altitude

        # Bildmitte-Korrektur durch Lagewinkel
        lat_korr, lon_korr, versatz_m = apply_attitude_correction(
            lat=gps["lat"], lon=gps["lon"], alt_m=alt_m,
            pitch_deg=gps["pitch"], roll_deg=gps["roll"],
            course_deg=gps["course"],
        )

        # Kopie anlegen und EXIF schreiben
        dst_name = photo_path.stem + "_geotagged.jpg"
        dst_path = output_dir / dst_name
        write_gps_exif(str(photo_path), str(dst_path),
                       lat=lat_korr, lon=lon_korr, alt=alt_m)

        # Optional: GeoTIFF erstellen
        if args.geotiff:
            tiff_path = output_dir / (photo_path.stem + "_geotagged.tif")
            create_geotiff(str(photo_path), str(tiff_path),
                           lat_korr, lon_korr, alt_m)

        versatz_liste.append(versatz_m)
        n_tagged += 1

        print(f"OK  lat={lat_korr:.6f}  lon={lon_korr:.6f}  "
              f"versatz={versatz_m:.1f}m  pitch={gps['pitch']:.1f}°  roll={gps['roll']:.1f}°")

        csv_rows.append({
            "dateiname":    dst_name,
            "utc_zeit":     t_utc.isoformat(),
            "lat_original": f"{gps['lat']:.8f}",
            "lon_original": f"{gps['lon']:.8f}",
            "lat_korrigiert": f"{lat_korr:.8f}",
            "lon_korrigiert": f"{lon_korr:.8f}",
            "alt":    f"{alt_m:.2f}",
            "pitch":  f"{gps['pitch']:.2f}",
            "roll":   f"{gps['roll']:.2f}",
            "yaw":    f"{gps['yaw']:.2f}",
            "versatz_m": f"{versatz_m:.3f}",
        })

    print("\n=== Schritt 6: CSV-Export ===")
    csv_out = output_dir / "geotag_ergebnis.csv"
    fieldnames = [
        "dateiname", "utc_zeit",
        "lat_original", "lon_original",
        "lat_korrigiert", "lon_korrigiert",
        "alt", "pitch", "roll", "yaw", "versatz_m",
    ]
    with open(csv_out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(csv_rows)
    print(f"  Ergebnis-CSV gespeichert: {csv_out}")

    # ---------------------------------------------------------------------------
    # Statistik
    # ---------------------------------------------------------------------------
    print("\n========== STATISTIK ==========")
    print(f"  Fotos gesamt:          {len(photo_files)}")
    print(f"  Erfolgreich getaggt:   {n_tagged}")
    print(f"  Übersprungen:          {n_skipped}")
    if versatz_liste:
        print(f"  Mittlerer Versatz:     {np.mean(versatz_liste):.2f} m")
        print(f"  Max. Versatz:          {np.max(versatz_liste):.2f} m")
    print(f"  Zeitversatz Kamera→FC: {time_offset_s:.2f} s")
    print(f"  Ausgabeordner:         {output_dir}")
    if args.geotiff and not GDAL_AVAILABLE:
        print("  HINWEIS: --geotiff wurde angegeben, aber GDAL ist nicht installiert.")
    print("================================\n")


if __name__ == "__main__":
    main()
