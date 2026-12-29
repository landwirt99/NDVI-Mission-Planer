#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 landwirt99
"""
NDVI Mission Planner für INAV 8
================================
Liest Felder aus KML oder Shapefile (SHP) ein und erzeugt pro Feld:
  - Eine INAV .mission Datei (Waypoint-Lawnmower-Muster)
  - Eine KML Vorschau-Datei (Spuren + Wegpunkte)

Kamera:  Mapir Survey3W RGN
Drohne:  Multirotor mit INAV 8
Autor:   generiert von OpenCode
"""

import math
import json
import struct
import os
import sys
import xml.etree.ElementTree as ET
from itertools import groupby
from pathlib import Path
from typing import List, Tuple, Optional

# ---------------------------------------------------------------------------
# KONFIGURATION – hier anpassen
# ---------------------------------------------------------------------------

CONFIG = {
    # Flugparameter
    "altitude_m": 100,          # Flughöhe in Metern (AGL, relativ zum Startpunkt)
    "speed_ms": 9,              # Fluggeschwindigkeit m/s
    "capture_interval_s": 2.0,  # Kamera-Intervall in Sekunden (JPG laut Kamera ca. min. 1.5s, RAW+JPG: min. 2.75s)
    "strip_angle": None,        # Streifenwinkel in Grad (None = automatisch)

    # Kamera / Überlappung
    "hfov_deg": 87.0,           # Horizontales Sichtfeld (Mapir Survey3W)
    "aspect_ratio": 4 / 3,      # Bildformat (4000x3000)
    "overlap_side": 0.70,       # Seitenüberlappung (70%)
    "overlap_front": 0.70,      # Längsüberlappung (70%)

    # Puffer: Wegpunkte X Meter über den Feldrand hinaus setzen
    "overshoot_m": 15,

    # INAV Wegpunkt-Radius (cm) – Drohne gilt WP als erreicht
    "wp_radius_cm": 500,

    # Ausgabe
    "output_dir": "output",     # Unterordner für Ausgabedateien
}

# ---------------------------------------------------------------------------
# GEOMETRIE-HILFSFUNKTIONEN (nur stdlib, kein shapely)
# ---------------------------------------------------------------------------

def deg2rad(d: float) -> float:
    return d * math.pi / 180.0

def rad2deg(r: float) -> float:
    return r * 180.0 / math.pi

def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distanz in Metern zwischen zwei GPS-Punkten."""
    R = 6371000.0
    dlat = deg2rad(lat2 - lat1)
    dlon = deg2rad(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(deg2rad(lat1)) * math.cos(deg2rad(lat2)) * math.sin(dlon / 2) ** 2
    return R * 2 * math.asin(math.sqrt(a))

def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Kurs in Grad (0=Nord, 90=Ost) von Punkt 1 zu Punkt 2."""
    dlon = deg2rad(lon2 - lon1)
    x = math.sin(dlon) * math.cos(deg2rad(lat2))
    y = math.cos(deg2rad(lat1)) * math.sin(deg2rad(lat2)) - math.sin(deg2rad(lat1)) * math.cos(deg2rad(lat2)) * math.cos(dlon)
    return (rad2deg(math.atan2(x, y)) + 360) % 360

def offset_point(lat: float, lon: float, bearing: float, dist_m: float) -> Tuple[float, float]:
    """Verschiebt einen GPS-Punkt um dist_m Meter in Richtung bearing."""
    R = 6371000.0
    lat_r = deg2rad(lat)
    lon_r = deg2rad(lon)
    b_r = deg2rad(bearing)
    lat2 = math.asin(math.sin(lat_r) * math.cos(dist_m / R) +
                     math.cos(lat_r) * math.sin(dist_m / R) * math.cos(b_r))
    lon2 = lon_r + math.atan2(math.sin(b_r) * math.sin(dist_m / R) * math.cos(lat_r),
                               math.cos(dist_m / R) - math.sin(lat_r) * math.sin(lat2))
    return rad2deg(lat2), rad2deg(lon2)

def polygon_centroid(coords: List[Tuple[float, float]]) -> Tuple[float, float]:
    """Schwerpunkt eines Polygons (lon, lat Paare)."""
    n = len(coords)
    cx = sum(c[0] for c in coords) / n
    cy = sum(c[1] for c in coords) / n
    return cx, cy

def polygon_area_m2(coords: List[Tuple[float, float]]) -> float:
    """Näherungsweise Fläche in m² (Shoelace, lokale Projektion)."""
    if not coords:
        return 0.0
    lat0 = coords[0][1]
    lon0 = coords[0][0]
    m_per_deg_lat = 111320.0
    m_per_deg_lon = 111320.0 * math.cos(deg2rad(lat0))
    pts = [((c[0] - lon0) * m_per_deg_lon, (c[1] - lat0) * m_per_deg_lat) for c in coords]
    n = len(pts)
    area = 0.0
    for i in range(n):
        j = (i + 1) % n
        area += pts[i][0] * pts[j][1]
        area -= pts[j][0] * pts[i][1]
    return abs(area) / 2.0

def rotate_coords(coords: List[Tuple[float, float]], cx: float, cy: float, angle_deg: float) -> List[Tuple[float, float]]:
    """Rotiert Koordinaten (x,y in Metern) um einen Mittelpunkt."""
    a = deg2rad(angle_deg)
    result = []
    for x, y in coords:
        dx, dy = x - cx, y - cy
        rx = dx * math.cos(a) - dy * math.sin(a)
        ry = dx * math.sin(a) + dy * math.cos(a)
        result.append((rx + cx, ry + cy))
    return result

def lonlat_to_local(coords: List[Tuple[float, float]], origin_lon: float, origin_lat: float) -> List[Tuple[float, float]]:
    """Konvertiert lon/lat in lokale Meter (x=Ost, y=Nord)."""
    m_lat = 111320.0
    m_lon = 111320.0 * math.cos(deg2rad(origin_lat))
    return [((c[0] - origin_lon) * m_lon, (c[1] - origin_lat) * m_lat) for c in coords]

def local_to_lonlat(pts: List[Tuple[float, float]], origin_lon: float, origin_lat: float) -> List[Tuple[float, float]]:
    """Konvertiert lokale Meter zurück in lon/lat."""
    m_lat = 111320.0
    m_lon = 111320.0 * math.cos(deg2rad(origin_lat))
    return [(origin_lon + p[0] / m_lon, origin_lat + p[1] / m_lat) for p in pts]

def point_in_polygon(px: float, py: float, polygon: List[Tuple[float, float]]) -> bool:
    """Ray-casting Algorithmus: Punkt-in-Polygon-Test (lokale Koordinaten)."""
    n = len(polygon)
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-15) + xi):
            inside = not inside
        j = i
    return inside

# ---------------------------------------------------------------------------
# SPURPLANUNG (Lawnmower)
# ---------------------------------------------------------------------------

def compute_footprint(altitude_m: float, hfov_deg: float = 87.0, aspect: float = 4/3) -> Tuple[float, float]:
    """
    Bildabdeckung am Boden in Metern (Breite=quer, Höhe=längs).
    Mapir Survey3W RGN: Sensor 6.2496×4.6872mm, Brennweite 3.37mm, 1.55µm Pixel
    Kamera-Montage: lange Seite (4032px) PARALLEL zur Flugrichtung
    → Quer (Streifenabstand): 139.1m (3024px-Seite)
    → Längs (Überlappung):   185.4m (4032px-Seite)
    Bei 100m: Breite=139.1m, Höhe=185.4m
    """
    sensor_w_mm = 6.2496  # mm (4032px × 1.55µm) – parallel zur Flugrichtung
    sensor_h_mm = 4.6872  # mm (3024px × 1.55µm) – quer zur Flugrichtung
    focal_mm    = 3.37    # mm
    # Breite = quer zur Flugrichtung = kurze Sensor-Seite (h)
    # Höhe   = längs zur Flugrichtung = lange Sensor-Seite (w)
    width  = 2 * altitude_m * math.tan(math.atan(sensor_h_mm / (2 * focal_mm)))
    height = 2 * altitude_m * math.tan(math.atan(sensor_w_mm / (2 * focal_mm)))
    return width, height

def estimate_flight_distance(coords_local: List[Tuple[float, float]], angle_deg: float, strip_spacing: float, overshoot: float) -> float:
    """Schätzt Gesamtflugstrecke für einen Streifenwinkel – für Winkeloptimierung."""
    cx = sum(p[0] for p in coords_local) / len(coords_local)
    cy = sum(p[1] for p in coords_local) / len(coords_local)
    rotated = rotate_coords(coords_local, cx, cy, -angle_deg)
    min_x = min(p[0] for p in rotated)
    max_x = max(p[0] for p in rotated)
    min_y = min(p[1] for p in rotated)
    max_y = max(p[1] for p in rotated)
    total = 0.0
    y = min_y + strip_spacing / 2
    prev = None
    while y <= max_y + strip_spacing / 2:
        hits = clip_line_to_polygon(min_x - 500, y, max_x + 500, y, rotated)
        if len(hits) >= 2:
            strip_len = abs(hits[-1][1] - hits[0][1]) + 2 * overshoot
            total += strip_len
            if prev is not None:
                total += strip_spacing
            prev = hits[-1][1]
        y += strip_spacing
    return total

def best_strip_angle(coords_local: List[Tuple[float, float]], strip_spacing: float = 55.0, overshoot: float = 15.0) -> float:
    """
    Bestimmt den optimalen Flugwinkel durch Testen aller 180° (2°-Schritte + Feinsuche).
    Wählt den Winkel mit der kürzesten Gesamtflugstrecke.
    """
    best_angle = 0.0
    best_dist = float("inf")
    for deg in range(0, 180, 2):
        d = estimate_flight_distance(coords_local, float(deg), strip_spacing, overshoot)
        if d < best_dist - 1.0:  # 1m Toleranz → bei Gleichstand bleibt kleinerer Winkel (Nord-Süd bevorzugt)
            best_dist = d
            best_angle = float(deg)
    for deg_f in range(int(best_angle) - 5, int(best_angle) + 6):
        d = estimate_flight_distance(coords_local, float(deg_f % 180), strip_spacing, overshoot)
        if d < best_dist - 1.0:
            best_dist = d
            best_angle = float(deg_f % 180)
    return best_angle

def segment_intersect(p1, p2, p3, p4):
    """
    Schnittpunkt zweier Liniensegmente p1-p2 und p3-p4.
    Gibt (x, y, t) zurück wenn Schnittpunkt existiert, sonst None.
    t ist der Parameter auf p1-p2 (0..1).
    """
    x1, y1 = p1; x2, y2 = p2
    x3, y3 = p3; x4, y4 = p4
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-12:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / denom
    if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9:
        x = x1 + t * (x2 - x1)
        y = y1 + t * (y2 - y1)
        return (x, y, t)
    return None

def clip_line_to_polygon(ax, ay, bx, by, polygon):
    """
    Schneidet eine horizontale Linie (ax,ay)→(bx,by) am Polygon.
    Gibt alle Schnittpunkte mit den Polygonkanten sortiert nach x zurück.
    Für gerade Linien durch ein konvexes/konkaves Polygon liefert das
    immer Paare von Ein-/Austrittspunkten.
    """
    intersections = []
    n = len(polygon)
    for i in range(n):
        j = (i + 1) % n
        result = segment_intersect((ax, ay), (bx, by), polygon[i], polygon[j])
        if result is not None:
            ix, iy, t = result
            intersections.append((t, ix, iy))
    # Nach Parameter t sortieren → Reihenfolge entlang der Linie
    intersections.sort(key=lambda r: r[0])
    # Duplikate entfernen (Ecktreffer)
    deduped = []
    for item in intersections:
        if not deduped or abs(item[1] - deduped[-1][1]) > 1e-6 or abs(item[2] - deduped[-1][2]) > 1e-6:
            deduped.append(item)
    return deduped

def path_outside_polygon(
    p_from: Tuple[float, float],
    p_to: Tuple[float, float],
    polygon: List[Tuple[float, float]],
    margin: float = 5.0
) -> List[Tuple[float, float]]:
    """
    Prüft ob die direkte Verbindung p_from→p_to das Polygon verlässt
    und durch eine Lücke (konkave Einbuchtung) fährt.
    Falls ja: gibt Zwischenpunkte zurück die außen am Polygon entlangführen.
    Falls nein: gibt leere Liste zurück (direkter Weg ist OK).

    Strategie: Schnittpunkte der Verbindungslinie mit dem Polygon suchen.
    Gibt es mehr als 2 Schnittpunkte → Linie verlässt das Polygon zwischendurch
    → Umweg über Polygon-Ecken.
    """
    # Schnittpunkte der Linie p_from→p_to mit dem Polygon
    n = len(polygon)
    intersections = []
    for i in range(n):
        j = (i + 1) % n
        result = segment_intersect(p_from, p_to, polygon[i], polygon[j])
        if result is not None:
            intersections.append(result)

    # Duplikate entfernen
    deduped = []
    for item in intersections:
        if not deduped or abs(item[0] - deduped[-1][0]) > 1e-6:
            deduped.append(item)

    # Weniger als 3 Schnittpunkte → Linie bleibt im Polygon → kein Umweg nötig
    if len(deduped) < 3:
        return []

    # Linie verlässt Polygon → Umweg über Polygon-Rand
    # Strategie: finde den kürzesten Pfad entlang der Polygon-Ecken
    # von p_from nach p_to (beide Richtungen testen)

    # Nächste Polygon-Ecke zu p_from
    def nearest_vertex_idx(pt):
        best_i, best_d = 0, float("inf")
        for i, v in enumerate(polygon):
            d = math.hypot(v[0] - pt[0], v[1] - pt[1])
            if d < best_d:
                best_d = d; best_i = i
        return best_i

    start_i = nearest_vertex_idx(p_from)
    end_i   = nearest_vertex_idx(p_to)

    if start_i == end_i:
        return []

    # Pfad im Uhrzeigersinn
    path_cw = []
    i = start_i
    while i != end_i:
        i = (i + 1) % n
        path_cw.append(polygon[i])

    # Pfad gegen Uhrzeigersinn
    path_ccw = []
    i = start_i
    while i != end_i:
        i = (i - 1) % n
        path_ccw.append(polygon[i])

    # Kürzeren Pfad wählen
    def path_len(pts):
        all_pts = [p_from] + pts + [p_to]
        return sum(math.hypot(all_pts[k+1][0]-all_pts[k][0], all_pts[k+1][1]-all_pts[k][1])
                   for k in range(len(all_pts)-1))

    chosen = path_cw if path_len(path_cw) <= path_len(path_ccw) else path_ccw

    # Margin: Punkte leicht nach innen verschieben (damit sie sicher im Polygon liegen)
    # Hier: einfach die Polygon-Ecken direkt nutzen, margin ignorieren
    return chosen


def insert_transition_waypoints(
    waypoints_local: List[Tuple[float, float]],
    clip_points_local: List[Tuple[float, float]],
    transition_flags: List[bool],
    rotated_polygon: List[Tuple[float, float]],
    min_x: float, max_x: float, min_y: float, max_y: float,
    overshoot: float
) -> List[Tuple[float, float]]:
    """
    Prüft Streifen-Übergänge mit den Clip-Punkten (ohne Overshoot).
    Falls ein Übergang das Polygon verlässt → sicherer Umweg über den
    Polygon-Rand auf der Seite des Feldes wo der Übergang stattfindet.

    Strategie: Statt aufwändigem Polygon-Routing wird der Übergangspunkt
    direkt auf den nächsten Polygon-Rand-Punkt auf der richtigen Seite gelegt.
    """

    def line_exits_polygon(p1, p2, polygon, samples=9):
        for i in range(1, samples):
            t = i / samples
            px = p1[0] + t * (p2[0] - p1[0])
            py = p1[1] + t * (p2[1] - p1[1])
            if not point_in_polygon(px, py, polygon):
                return True
        return False

    def find_safe_transition(p_from, p_to, polygon):
        """
        Findet sichere Zwischenpunkte für einen Übergang der das Polygon verlässt.
        Testet L-förmige Umwege und Mittelpunkte systematisch.
        """
        def path_ok(pts):
            all_pts = [p_from] + pts + [p_to]
            for k in range(len(all_pts) - 1):
                a, b = all_pts[k], all_pts[k+1]
                for s in range(1, 9):
                    t = s / 9
                    px = a[0] + t*(b[0]-a[0])
                    py = a[1] + t*(b[1]-a[1])
                    if not point_in_polygon(px, py, polygon):
                        return False
            return True

        def in_poly(pt):
            return point_in_polygon(pt[0], pt[1], polygon)

        mx = (p_from[0] + p_to[0]) / 2
        my = (p_from[1] + p_to[1]) / 2

        # 1 Zwischenpunkt
        for via in [(p_from[0], p_to[1]), (p_to[0], p_from[1]), (mx, my)]:
            if in_poly(via) and path_ok([via]):
                return [via]

        # 2 Zwischenpunkte
        for vias in [
            [(p_from[0], my), (p_to[0], my)],
            [(mx, p_from[1]), (mx, p_to[1])],
            [(p_from[0], my), (p_to[0], p_to[1])],
            [(mx, p_from[1]), (mx, p_to[1])],
        ]:
            if all(in_poly(v) for v in vias) and path_ok(vias):
                return vias

        # Raster-Suche
        for x in [p_from[0], mx, p_to[0]]:
            for y in [p_from[1], my, p_to[1]]:
                via = (x, y)
                if in_poly(via) and path_ok([via]):
                    return [via]

        # Fallback: direkte Verbindung
        return []

    result = [waypoints_local[0]]
    for i in range(1, len(waypoints_local)):
        p_from  = waypoints_local[i - 1]
        p_to    = waypoints_local[i]
        cp_from = clip_points_local[i - 1]
        cp_to   = clip_points_local[i]

        if transition_flags[i - 1] and line_exits_polygon(cp_from, cp_to, rotated_polygon):
            via = find_safe_transition(cp_from, cp_to, rotated_polygon)
            # Zwischenpunkte zurück in WP-Koordinaten (mit Overshoot-Offset)
            # Da via aus clip_points stammt (kein Overshoot), direkt verwenden
            result.extend(via)

        result.append(p_to)

    return result


def generate_lawnmower(
    coords_lonlat: List[Tuple[float, float]],
    cfg: dict
) -> List[Tuple[float, float]]:
    """
    Erzeugt Wegpunkte für ein Lawnmower-Muster innerhalb des Polygons.
    Streifen werden exakt an der Feldgrenze geclippt.
    Gibt eine Liste von (lon, lat) Waypoints zurück.
    """
    alt       = cfg["altitude_m"]
    hfov      = cfg["hfov_deg"]
    aspect    = cfg["aspect_ratio"]
    o_side    = cfg["overlap_side"]
    overshoot = cfg["overshoot_m"]

    img_w, img_h = compute_footprint(alt, hfov, aspect)
    strip_spacing = img_w * (1 - o_side)

    # Ursprung = Schwerpunkt für lokale Projektion
    clon, clat = polygon_centroid(coords_lonlat)
    local = lonlat_to_local(coords_lonlat, clon, clat)

    # Optimaler Flugwinkel
    strip_angle_cfg = cfg.get("strip_angle")
    if strip_angle_cfg == "longest":
        # Längste Kante via konvexe Hülle – ignoriert kleine Zacken bei vielen Punkten
        def _convex_hull(pts):
            pts = sorted(set(pts))
            if len(pts) <= 1: return pts
            def cross(o, a, b):
                return (a[0]-o[0])*(b[1]-o[1]) - (a[1]-o[1])*(b[0]-o[0])
            lower = []
            for p in pts:
                while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0: lower.pop()
                lower.append(p)
            upper = []
            for p in reversed(pts):
                while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0: upper.pop()
                upper.append(p)
            return lower[:-1] + upper[:-1]

        hull = _convex_hull(local)
        max_len = 0; angle = 0.0
        for i in range(len(hull)):
            a = hull[i]; b = hull[(i+1) % len(hull)]
            dx = b[0]-a[0]; dy = b[1]-a[1]
            edge_len = math.hypot(dx, dy)
            if edge_len > max_len:
                max_len = edge_len
                angle = math.degrees(math.atan2(dy, dx)) % 180
        print(f"      Streifenwinkel: {angle:.1f}° (längste Kante)")
    elif strip_angle_cfg is not None:
        angle = float(strip_angle_cfg)
        print(f"      Streifenwinkel: {angle}° (manuell)")
    else:
        angle = best_strip_angle(local, strip_spacing, cfg["overshoot_m"])
        print(f"      Streifenwinkel: {angle}° (auto)")

    cfg["_angle_used"] = angle

    # Polygon in rotiertes Koordinatensystem drehen
    cx = sum(p[0] for p in local) / len(local)
    cy = sum(p[1] for p in local) / len(local)
    rotated = rotate_coords(local, cx, cy, -angle)

    # Bounding Box im rotierten System
    min_x = min(p[0] for p in rotated)
    max_x = max(p[0] for p in rotated)
    min_y = min(p[1] for p in rotated)
    max_y = max(p[1] for p in rotated)

    # Bildbreite berechnen (für Randabstand)
    img_w_m, _ = compute_footprint(cfg["altitude_m"], cfg.get("hfov_deg", 87.0), cfg.get("aspect_ratio", 4/3))
    half_img_w = img_w_m / 2  # Bildkante genau auf Feldrand

    field_width = max_y - min_y
    strips_y = []

    if field_width <= img_w_m:
        # Feld schmaler als Bild → ein Streifen in der Mitte
        strips_y = [(min_y + max_y) / 2]
    else:
        y_start = min_y + half_img_w
        y_end   = max_y - half_img_w
        span    = y_end - y_start

        # Anzahl Intervalle so wählen dass strip_spacing eingehalten wird
        # n_intervals = ceil(span / strip_spacing) → n_strips = n_intervals + 1
        import math as _math
        n_intervals = max(1, _math.ceil(span / strip_spacing))
        actual_spacing = span / n_intervals

        strips_y = [round(y_start + i * actual_spacing, 4) for i in range(n_intervals + 1)]

    # Alle Segmente aller Streifen sammeln
    all_segments = []  # (y, xa, xb)

    for strip_y in strips_y:
        hits = clip_line_to_polygon(min_x - 500, strip_y, max_x + 500, strip_y, rotated)
        if len(hits) % 2 != 0:
            hits = hits[:-1]
        if hits:
            for i in range(0, len(hits), 2):
                xa = hits[i][1]
                xb = hits[i + 1][1]
                all_segments.append((strip_y, min(xa, xb), max(xa, xb)))

    # Segmente sortieren: erst nach y (Streifenreihe), dann nach x (linkes Teilsegment zuerst)
    all_segments.sort(key=lambda s: (s[0], s[1]))

    # Lawnmower-Reihenfolge: wechselnde Richtung pro y-Niveau
    # Innerhalb eines Streifens (gleiche y) KEINE Richtungsumkehr
    # Richtungsumkehr NUR zwischen verschiedenen y-Niveaus
    # Startrichtung bestimmen: welche Seite des ersten Streifens liegt näher
    # am gewünschten Startpunkt?
    start_lonlat = cfg.get("start_lonlat")
    if start_lonlat:
        sp_local = lonlat_to_local([start_lonlat], clon, clat)
        sp_rot   = rotate_coords(sp_local, cx, cy, -angle)
        sp_x, sp_y = sp_rot[0]
    else:
        # Fallback: erste Polygon-Ecke
        ref_local = lonlat_to_local([coords_lonlat[0]], clon, clat)
        ref_rot   = rotate_coords(ref_local, cx, cy, -angle)
        sp_x, sp_y = ref_rot[0]

    # Ersten Streifen abfragen
    first_y = strips_y[0]
    hits_first = clip_line_to_polygon(min_x - 500, first_y, max_x + 500, first_y, rotated)
    if len(hits_first) % 2 != 0:
        hits_first = hits_first[:-1]
    if hits_first:
        xa_first = min(hits_first[i][1] for i in range(0, len(hits_first), 2))
        xb_first = max(hits_first[i+1][1] for i in range(0, len(hits_first), 2))
        d_L = math.hypot(xa_first - sp_x, first_y - sp_y)
        d_R = math.hypot(xb_first - sp_x, first_y - sp_y)
        # R→L starten wenn rechte Seite näher am Startpunkt liegt
        left_to_right = d_L <= d_R
    else:
        left_to_right = True
    waypoints_local = []
    total_groups = len(set(s[0] for s in all_segments))
    group_idx = 0

    for y_val, group in groupby(all_segments, key=lambda s: s[0]):
        segs = list(group)
        is_edge = (group_idx == 0 or group_idx == total_groups - 1)
        ov = overshoot
        group_idx += 1

        if left_to_right:
            segs_ordered = sorted(segs, key=lambda s: s[1])
            if len(segs_ordered) == 1:
                y, xa, xb = segs_ordered[0]
                waypoints_local.append((xa - ov, y))
                waypoints_local.append((xb + ov, y))
            else:
                # Mehrere Segmente: äußerste Punkte + innere Segmentgrenzen
                # L→R: starte am linken Ende des linksten Segments,
                # Wenn die Lücke kleiner als 2×overshoot → Übergangspunkte weglassen
                y = segs_ordered[0][0]
                waypoints_local.append((segs_ordered[0][1] - ov, y))  # ganz links
                for i in range(len(segs_ordered) - 1):
                    cur_xb = segs_ordered[i][2]
                    nxt_xa = segs_ordered[i + 1][1]
                    # Nur einfügen wenn kein Rücksprung entsteht
                    if (cur_xb + ov) < (nxt_xa - ov):
                        waypoints_local.append((cur_xb + ov, y))
                        waypoints_local.append((nxt_xa - ov, y))
                waypoints_local.append((segs_ordered[-1][2] + ov, y))  # ganz rechts
        else:
            segs_ordered = sorted(segs, key=lambda s: s[2], reverse=True)
            if len(segs_ordered) == 1:
                y, xa, xb = segs_ordered[0]
                waypoints_local.append((xb + ov, y))
                waypoints_local.append((xa - ov, y))
            else:
                # R→L: starte am rechten Ende des rechtsten Segments,
                # dann für jede Lücke: linkes Ende aktuelles Seg, rechtes Ende nächstes Seg
                # Wenn die Lücke kleiner als 2×overshoot ist → Übergangspunkte weglassen
                y = segs_ordered[0][0]
                waypoints_local.append((segs_ordered[0][2] + ov, y))  # ganz rechts
                for i in range(len(segs_ordered) - 1):
                    cur_xa = segs_ordered[i][1]
                    nxt_xb = segs_ordered[i + 1][2]
                    # Nur einfügen wenn nächstes Segment weiter links liegt (kein Rücksprung)
                    if (nxt_xb + ov) < (cur_xa - ov):
                        waypoints_local.append((cur_xa - ov, y))
                        waypoints_local.append((nxt_xb + ov, y))
                waypoints_local.append((segs_ordered[-1][1] - ov, y))  # ganz links

        # Richtung nur einmal pro Streifen (y-Gruppe) umschalten
        left_to_right = not left_to_right

    if not waypoints_local:
        raise ValueError("Keine Wegpunkte generiert – Polygon zu klein oder ungültig.")

    # Rückrotation in normales lokales System
    waypoints_unrotated = rotate_coords(waypoints_local, cx, cy, angle)

    # Zurück in lon/lat
    waypoints_lonlat = local_to_lonlat(waypoints_unrotated, clon, clat)

    # Streifen-Reihenfolge optimieren
    start_lonlat = cfg.get("start_lonlat")

    local_wps_tmp = lonlat_to_local(waypoints_lonlat, clon, clat)
    rot_wps_tmp   = rotate_coords(local_wps_tmp, cx, cy, -angle)

    # Paare in y-Gruppen einteilen (gleiche y = Einbuchtungssegmente, bleiben zusammen)
    groups = []  # jede Gruppe = [(y, a, b), ...]
    i = 0
    while i < len(waypoints_lonlat) - 1:
        y0 = rot_wps_tmp[i][1]
        g = [(y0, waypoints_lonlat[i], waypoints_lonlat[i+1])]
        i += 2
        while i < len(waypoints_lonlat) - 1 and abs(rot_wps_tmp[i][1] - y0) < 1.0:
            g.append((rot_wps_tmp[i][1], waypoints_lonlat[i], waypoints_lonlat[i+1]))
            i += 2
        groups.append(g)

    if not groups:
        return waypoints_lonlat

    ng = len(groups)

    if start_lonlat:
        s_lon, s_lat = start_lonlat
    else:
        s_lon, s_lat = groups[0][0][1][0], groups[0][0][1][1]

    # Finde die Gruppe deren nächster Eintrittspunkt (erstes a oder letztes b) dem Start
    # am nächsten liegt
    best_gi   = 0
    best_dist = float("inf")
    best_flip = False
    for gi, g in enumerate(groups):
        # Eintrittspunkte: g[0][1] (a des ersten Paares) oder g[-1][2] (b des letzten Paares)
        a_entry = g[0][1]
        b_entry = g[-1][2]
        da = haversine_m(s_lat, s_lon, a_entry[1], a_entry[0])
        db = haversine_m(s_lat, s_lon, b_entry[1], b_entry[0])
        if da < best_dist: best_dist=da; best_gi=gi; best_flip=False
        if db < best_dist: best_dist=db; best_gi=gi; best_flip=True

    # Route: best_gi zuerst, dann before rückwärts, dann after vorwärts
    after  = list(range(best_gi + 1, ng))
    before = list(range(best_gi - 1, -1, -1))
    after  = list(range(best_gi + 1, ng))

    # Erst die kleinere Seite, dann die größere – minimiert den Wendepunkt-Sprung
    if len(before) <= len(after):
        order = [best_gi] + before + after
    else:
        order = [best_gi] + after + before

    # Baue WP-Liste
    result = []
    cur_lon, cur_lat = s_lon, s_lat
    for idx, gi in enumerate(order):
        g = groups[gi]
        a_entry = g[0][1]
        b_entry = g[-1][2]
        if idx == 0:
            flip = best_flip
        else:
            da = haversine_m(cur_lat, cur_lon, a_entry[1], a_entry[0])
            db = haversine_m(cur_lat, cur_lon, b_entry[1], b_entry[0])
            flip = db < da
        if flip:
            for _, a, b in reversed(g):
                result.extend([b, a])
            cur_lon, cur_lat = g[0][1][0], g[0][1][1]
        else:
            for _, a, b in g:
                result.extend([a, b])
            cur_lon, cur_lat = g[-1][2][0], g[-1][2][1]

    return result



def sequential_route_with_entry(start_lon, start_lat, groups, clon, clat):
    """
    Route mit Lotfußpunkt-Einstieg: Findet den dem Startpunkt nächsten Streifen,
    steigt dort am nächsten Streifenende ein, fliegt sequenziell weiter.

    Da Mapping-WPs immer an Streifenenden liegen, fliegt die Drohne vom
    Startpunkt zum nächsten WP-Ende des nächsten Streifens – das ist geometrisch
    unvermeidbar bei Lawnmower. Die Reihenfolge der Streifen wird aber so gewählt
    dass der erste Schritt minimal ist.
    """
    if not groups:
        return []

    # Nächsten Eintrittspunkt unter ALLEN WP-Endpunkten aller Gruppen finden
    best_gidx = 0
    best_dist = float("inf")
    best_flip = False
    for gidx, g in enumerate(groups):
        for entry, flip in [(g[0][0], False), (g[-1][1], True)]:
            d = haversine_m(start_lat, start_lon, entry[1], entry[0])
            if d < best_dist:
                best_dist = d
                best_gidx = gidx
                best_flip = flip

    # Ab best_gidx sequenziell: vorwärts, dann Gruppen davor rückwärts
    after  = groups[best_gidx:]
    before = list(reversed(groups[:best_gidx]))
    ordered_groups = after + before

    ordered = []
    cur_lon, cur_lat = start_lon, start_lat

    for g in ordered_groups:
        a_first = g[0][0]
        b_last  = g[-1][1]
        d_fwd = haversine_m(cur_lat, cur_lon, a_first[1], a_first[0])
        d_rev = haversine_m(cur_lat, cur_lon, b_last[1],  b_last[0])

        if d_fwd <= d_rev:
            for a, b in g:
                ordered.extend([a, b])
            cur_lon, cur_lat = g[-1][1][0], g[-1][1][1]
        else:
            for a, b in reversed(g):
                ordered.extend([b, a])
            cur_lon, cur_lat = g[0][0][0], g[0][0][1]

    return ordered


def sequential_route(start_lon, start_lat, groups):
    """
    Schlangenlinien-Route ab dem dem Startpunkt nächsten WP-Endpunkt.
    Sucht unter ALLEN Eintrittspunkten aller Streifen den nächsten,
    dann weiter sequenziell zu benachbarten Streifen (kein Springen).
    """
    if not groups:
        return []

    # Finde nächsten Eintrittspunkt unter allen Gruppen
    best_gidx = 0
    best_dist = float("inf")
    best_flip = False
    for gidx, g in enumerate(groups):
        for entry, flip in [(g[0][0], False), (g[-1][1], True)]:
            d = haversine_m(start_lat, start_lon, entry[1], entry[0])
            if d < best_dist:
                best_dist = d
                best_gidx = gidx
                best_flip = flip

    # Ab best_gidx sequenziell: vorwärts, dann rückwärts (Boustrophedon)
    after  = groups[best_gidx:]
    before = list(reversed(groups[:best_gidx]))
    ordered_groups = after + before

    ordered = []
    cur_lon, cur_lat = start_lon, start_lat

    for g in ordered_groups:
        a_first = g[0][0]
        b_last  = g[-1][1]
        d_fwd = haversine_m(cur_lat, cur_lon, a_first[1], a_first[0])
        d_rev = haversine_m(cur_lat, cur_lon, b_last[1],  b_last[0])

        if d_fwd <= d_rev:
            for a, b in g:
                ordered.extend([a, b])
            cur_lon, cur_lat = g[-1][1][0], g[-1][1][1]
        else:
            for a, b in reversed(g):
                ordered.extend([b, a])
            cur_lon, cur_lat = g[0][0][0], g[0][0][1]

    return ordered


# ---------------------------------------------------------------------------
# INAV .mission DATEI EXPORT
# ---------------------------------------------------------------------------

INAV_WP_TYPES = {
    "WAYPOINT": 1,
    "POSHOLD_UNLIM": 2,
    "POSHOLD_TIME": 3,
    "RTH": 4,
    "SET_POI": 5,
    "JUMP": 6,
    "SET_HEAD": 7,
    "LAND": 8,
}

def fetch_elevations(coords_lonlat: List[Tuple[float, float]]) -> List[float]:
    """
    Fragt Geländehöhen (MSL) für eine Liste von (lon, lat) Koordinaten ab.
    Nutzt OpenTopoData EUDEM25m (25m Auflösung, Europa, kein API-Key).
    Max 100 Punkte pro Request. Gibt Höhen in Metern zurück.
    Bei Fehler: None für fehlende Werte.
    """
    import urllib.request, json as _json, time as _time

    ENDPOINT = "https://api.opentopodata.org/v1/eudem25m"
    BATCH = 100  # max Punkte pro Request

    results = [None] * len(coords_lonlat)

    for idx, start in enumerate(range(0, len(coords_lonlat), BATCH)):
        if idx > 0:
            _time.sleep(1.1)  # Rate-Limit: 1 Request/s
        batch = coords_lonlat[start:start + BATCH]
        locations = "|".join(f"{lat},{lon}" for lon, lat in batch)
        url = f"{ENDPOINT}?locations={locations}"
        for attempt in range(4):
            try:
                with urllib.request.urlopen(url, timeout=20) as r:
                    data = _json.loads(r.read())
                if data.get("status") == "OK":
                    for i, res in enumerate(data["results"]):
                        results[start + i] = res.get("elevation")
                break
            except Exception as e:
                print(f"      Höhenabfrage fehlgeschlagen (Batch {idx+1}, Versuch {attempt+1}): {e}")
                _time.sleep(2.0 * (attempt + 1))

    return results


MV_WCS = "https://www.geodaten-mv.de/dienste/dgm_wcs"
MV_BBOX = (10.34, 53.04, 14.47, 54.82)  # lon_min, lat_min, lon_max, lat_max


def make_mv_sampler(coords_lonlat: List[Tuple[float, float]], margin_m: float = 40.0):
    """
    Holt für den Bereich der Punkte ein DGM1-Raster (1 m, GeoBasis-DE/M-V, CC BY 4.0)
    per WCS und gibt eine Funktion f(lon, lat) -> Höhe (bilinear) zurück.
    Gibt None zurück, wenn Punkte außerhalb von M-V liegen oder der Abruf scheitert.
    """
    import urllib.request, io
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return None

    lons = [c[0] for c in coords_lonlat]
    lats = [c[1] for c in coords_lonlat]
    if (min(lons) < MV_BBOX[0] or max(lons) > MV_BBOX[2] or
            min(lats) < MV_BBOX[1] or max(lats) > MV_BBOX[3]):
        return None

    clat = (min(lats) + max(lats)) / 2
    m_lat = 111320.0
    m_lon = 111320.0 * math.cos(math.radians(clat))
    lo0 = min(lons) - margin_m / m_lon
    lo1 = max(lons) + margin_m / m_lon
    la0 = min(lats) - margin_m / m_lat
    la1 = max(lats) + margin_m / m_lat
    w_m = (lo1 - lo0) * m_lon
    h_m = (la1 - la0) * m_lat
    res = max(1.0, max(w_m, h_m) / 2500.0)  # 1 m, bei sehr großen Gebieten gröber
    W = max(2, int(w_m / res))
    H = max(2, int(h_m / res))

    url = (f"{MV_WCS}?SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCoverage&COVERAGE=mv_dgm"
           f"&CRS=EPSG:4326&BBOX={lo0},{la0},{lo1},{la1}&WIDTH={W}&HEIGHT={H}"
           f"&FORMAT=GTiff&INTERPOLATION=bilinear")
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read()
        arr = np.array(Image.open(io.BytesIO(data))).astype(float)
    except Exception as e:
        print(f"      DGM1 M-V nicht verfügbar: {e}")
        return None
    if arr.shape != (H, W):
        print("      DGM1 M-V: unerwartetes Raster – Rückfall auf EUDEM")
        return None
    arr[(arr < -100) | (arr > 1500) | ~np.isfinite(arr)] = np.nan

    def sample(lon: float, lat: float):
        fx = (lon - lo0) / (lo1 - lo0) * W - 0.5
        fy = (la1 - lat) / (la1 - la0) * H - 0.5
        x0, y0 = int(math.floor(fx)), int(math.floor(fy))
        if x0 < 0 or y0 < 0 or x0 + 1 >= W or y0 + 1 >= H:
            return None
        tx, ty = fx - x0, fy - y0
        v = arr[y0:y0 + 2, x0:x0 + 2]
        if np.isnan(v).any():
            return None
        return float((v[0, 0] * (1 - tx) + v[0, 1] * tx) * (1 - ty) +
                     (v[1, 0] * (1 - tx) + v[1, 1] * tx) * ty)

    print(f"      Höhenquelle: DGM1 M-V ({W}x{H} Pixel, {res:.1f} m)")
    return sample


def build_inav_mission(waypoints: List[Tuple[float, float]], cfg: dict, field_name: str) -> dict:
    """Erzeugt das INAV Mission XML-Format.
    Mit terrain_follow=True:
    - Höhenprofil entlang jedes Segments (alle 5m) per API abfragen
    - Lineare Interpolation zwischen WPs prüfen
    - Wo Abweichung > 10% der AGL-Höhe: Zwischenwaypoint einfügen
    """
    import math as _math

    agl     = cfg["altitude_m"]
    terrain = cfg.get("terrain_follow", False)
    speed   = cfg["speed_ms"] * 100  # cm/s

    def interpolate_points(lon1, lat1, lon2, lat2, interval_m=5):
        """Punkte entlang einer Linie im Abstand interval_m."""
        d = haversine_m(lat1, lon1, lat2, lon2)
        if d < interval_m:
            return [(lon1, lat1), (lon2, lat2)]
        n = max(2, int(d / interval_m) + 1)
        pts = []
        for i in range(n + 1):
            t = i / n
            pts.append((lon1 + t*(lon2-lon1), lat1 + t*(lat2-lat1)))
        return pts

    # Wenn Geländefolge: Höhenprofil berechnen und Zwischenpunkte einfügen
    final_wps = []  # (lon, lat, alt_msl)

    if terrain:
        # Quelle: DGM1 M-V (1 m) wenn möglich, sonst EUDEM 25 m über OpenTopoData
        mv_sample = make_mv_sampler(waypoints)
        interval = 5 if mv_sample else 20

        segments = []  # [(i_from, i_to, [(lon,lat), ...])]
        for i in range(len(waypoints) - 1):
            lon1, lat1 = waypoints[i]
            lon2, lat2 = waypoints[i+1]
            pts = interpolate_points(lon1, lat1, lon2, lat2, interval)
            segments.append((i, i+1, pts))

        if mv_sample:
            get_elev = mv_sample
            cfg["_elev_source"] = "DGM1 M-V (1 m)"
        else:
            all_pts = [pt for _, _, pts in segments for pt in pts]
            all_pts += list(waypoints)
            print(f"      Geländefolge: {len(all_pts)} Höhenpunkte abrufen (EUDEM)...")
            all_elevs = fetch_elevations(all_pts)
            elev_map = {(round(pt[0],6), round(pt[1],6)): elev
                        for pt, elev in zip(all_pts, all_elevs) if elev is not None}
            print(f"      {sum(1 for v in all_elevs if v is not None)}/{len(all_pts)} Höhen OK")
            cfg["_elev_source"] = "EUDEM (25 m)"

            def get_elev(lon, lat):
                return elev_map.get((round(lon,6), round(lat,6)))

        tol_pct = float(cfg.get("terrain_tol_pct", 5.0))
        tolerance = agl * tol_pct / 100.0

        def simplify(samples, lo, hi, out):
            """Douglas-Peucker: Punkt mit größter Abweichung von der Geraden einfügen, rekursiv."""
            if hi - lo < 2:
                return
            d0, a0 = samples[lo][0], samples[lo][3]
            d1, a1 = samples[hi][0], samples[hi][3]
            worst, worst_i = 0.0, None
            for k in range(lo + 1, hi):
                t = (samples[k][0] - d0) / (d1 - d0) if d1 > d0 else 0
                dev = abs(samples[k][3] - (a0 + t * (a1 - a0)))
                if dev > worst:
                    worst, worst_i = dev, k
            if worst_i is not None and worst > tolerance:
                simplify(samples, lo, worst_i, out)
                out.append(worst_i)
                simplify(samples, worst_i, hi, out)

        for seg_idx, (_, _, pts) in enumerate(segments):
            wp_start = waypoints[seg_idx]
            wp_end   = waypoints[seg_idx + 1] if seg_idx + 1 < len(waypoints) else waypoints[-1]

            e_start = get_elev(*wp_start)
            e_end   = get_elev(*wp_end)

            if e_start is None or e_end is None:
                # Fallback: feste Höhe
                if seg_idx == 0:
                    final_wps.append((wp_start[0], wp_start[1], agl))
                final_wps.append((wp_end[0], wp_end[1], agl))
                continue

            alt_start = e_start + agl
            alt_end   = e_end   + agl

            if seg_idx == 0:
                final_wps.append((wp_start[0], wp_start[1], round(alt_start, 1)))

            # Samples: (Distanz, lon, lat, Höhe) inkl. Start und Ende
            samples = [(0.0, wp_start[0], wp_start[1], alt_start)]
            for pt in pts[1:-1]:
                e_pt = get_elev(*pt)
                if e_pt is None:
                    continue
                d_pt = haversine_m(wp_start[1], wp_start[0], pt[1], pt[0])
                samples.append((d_pt, pt[0], pt[1], e_pt + agl))
            d_total = haversine_m(wp_start[1], wp_start[0], wp_end[1], wp_end[0])
            samples.append((d_total, wp_end[0], wp_end[1], alt_end))

            idx = []
            simplify(samples, 0, len(samples) - 1, idx)
            for k in idx:
                _, lo_, la_, al_ = samples[k]
                final_wps.append((lo_, la_, round(al_, 1)))
            final_wps.append((wp_end[0], wp_end[1], round(alt_end, 1)))

        n_extra = len(final_wps) - len(waypoints)
        print(f"      {n_extra} Zwischenpunkte eingefügt (Toleranz ±{tolerance:.1f}m = {tol_pct:.0f}%)")

    else:
        # Keine Geländefolge: konstante Höhe
        final_wps = [(lon, lat, agl) for lon, lat in waypoints]

    # INAV WP-Liste bauen
    items = []
    # p3 Bit 0 = 1 → absolute Höhe (AMSL/MSL), p3=0 → relativ zum Heimatpunkt
    # Quelle: INAV Navigation docs, parameter3 bit 0
    wp_p3 = 1 if terrain else 0

    for i, (lon, lat, alt) in enumerate(final_wps):
        items.append({
            "no":     i + 1,
            "action": "WAYPOINT",
            "lat":    round(lat, 7),
            "lon":    round(lon, 7),
            "alt":    alt,
            "p1":     speed,
            "p2":     0,
            "p3":     wp_p3,
            "flag":   0
        })

    # RTH als letzter Waypoint – zurück zum Startpunkt
    start_lonlat = cfg.get("start_lonlat")
    rth_lat = round(start_lonlat[1], 7) if start_lonlat else items[0]["lat"]
    rth_lon = round(start_lonlat[0], 7) if start_lonlat else items[0]["lon"]
    rth_alt = items[0]["alt"]

    # Erst ein normaler WAYPOINT auf Arbeitshöhe am RTH-Punkt (sichtbar in INAV)
    items.append({
        "no":     len(items) + 1,
        "action": "WAYPOINT",
        "lat":    rth_lat,
        "lon":    rth_lon,
        "alt":    rth_alt,
        "p1":     speed,
        "p2":     0,
        "p3":     wp_p3,
        "flag":   0
    })

    # Dann RTH
    items.append({
        "no": len(items) + 1,
        "action": "RTH",
        "lat": rth_lat,
        "lon": rth_lon,
        "alt": 25,
        "p1": 0,
        "p2": 0,
        "p3": 0,
        "flag": 0xa5
    })

    return {
        "meta": {
            "firmware": "INAV",
            "missionName": field_name,
            "waypointCount": len(items),
        },
        "waypoints": items
    }

def write_inav_mission(mission: dict, filepath: Path):
    """Schreibt INAV Mission als XML .mission Datei (INAV Configurator Format)."""
    wps = mission["waypoints"]

    # Mittelpunkt für mwp-Tag berechnen
    lats = [wp["lat"] for wp in wps]
    lons = [wp["lon"] for wp in wps]
    cx = sum(lons) / len(lons)
    cy = sum(lats) / len(lats)

    root = ET.Element("mission")
    ET.SubElement(root, "version", value="2.3-pre8")
    ET.SubElement(root, "mwp",
                  cx=f"{cx:.7f}",
                  cy=f"{cy:.7f}",
                  **{"home-x": "0", "home-y": "0"},
                  zoom="16")

    for wp in wps:
        ET.SubElement(root, "missionitem",
                      no=str(wp["no"]),
                      action=wp["action"],
                      lat=str(wp["lat"]),
                      lon=str(wp["lon"]),
                      alt=str(int(wp["alt"])),
                      parameter1=str(int(wp["p1"])),
                      parameter2=str(int(wp["p2"])),
                      parameter3=str(int(wp["p3"])),
                      flag=str(wp["flag"]))

    tree = ET.ElementTree(root)
    ET.indent(tree, space="\t")
    xml_str = ET.tostring(root, encoding="unicode")
    # Python ET schreibt " />" statt "/>" – INAV erwartet ohne Leerzeichen
    xml_str = xml_str.replace(" />", "/>")
    with open(filepath, "w", encoding="UTF-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n')
        f.write(xml_str)

# ---------------------------------------------------------------------------
# KML EXPORT (Vorschau)
# ---------------------------------------------------------------------------

KML_COLORS = [
    "ff0000ff",  # Rot
    "ff00ff00",  # Grün
    "ffff0000",  # Blau
    "ff00ffff",  # Gelb
    "ffff00ff",  # Magenta
    "ffffff00",  # Cyan
]

def write_coverage_kml(
    field_name: str,
    field_coords: List[Tuple[float, float]],
    waypoints: List[Tuple[float, float]],
    filepath: Path,
    cfg: dict,
):
    """
    Debug-KML: Zeigt die Kameraabdeckung als grüne Rechtecke parallel zu den Flugspuren.
    Pro Streifen (je 2 aufeinanderfolgende WPs) wird ein Rechteck gezeichnet:
    - Breite  = Bildbreite quer zur Flugrichtung (img_w)
    - Länge   = Streifen-Strecke
    """
    alt = cfg["altitude_m"]
    img_w, img_h = compute_footprint(alt, cfg["hfov_deg"], cfg["aspect_ratio"])

    clon, clat = polygon_centroid(field_coords)
    angle_deg = cfg.get("strip_angle", 0.0) or 0.0

    kml = ET.Element("kml", xmlns="http://www.opengis.net/kml/2.2")
    doc = ET.SubElement(kml, "Document")
    ET.SubElement(doc, "name").text = f"{field_name} – Kameraabdeckung"

    # Style Feldrand
    s_field = ET.SubElement(doc, "Style", id="fieldStyle")
    ls = ET.SubElement(s_field, "LineStyle")
    ET.SubElement(ls, "color").text = "ff0000ff"
    ET.SubElement(ls, "width").text = "2"
    ps = ET.SubElement(s_field, "PolyStyle")
    ET.SubElement(ps, "color").text = "220000ff"
    ET.SubElement(ps, "fill").text = "1"

    # Style Kameraabdeckung
    s_cov = ET.SubElement(doc, "Style", id="covStyle")
    ls2 = ET.SubElement(s_cov, "LineStyle")
    ET.SubElement(ls2, "color").text = "ff00cc00"  # grün
    ET.SubElement(ls2, "width").text = "1"
    ps2 = ET.SubElement(s_cov, "PolyStyle")
    ET.SubElement(ps2, "color").text = "5500cc00"  # halbtransparent grün
    ET.SubElement(ps2, "fill").text = "1"

    # Style Wayline
    s_line = ET.SubElement(doc, "Style", id="lineStyle")
    ls3 = ET.SubElement(s_line, "LineStyle")
    ET.SubElement(ls3, "color").text = "ffff4400"  # blau
    ET.SubElement(ls3, "width").text = "2"

    # Feldrand
    pm_f = ET.SubElement(doc, "Placemark")
    ET.SubElement(pm_f, "name").text = "Feldrand"
    ET.SubElement(pm_f, "styleUrl").text = "#fieldStyle"
    poly = ET.SubElement(pm_f, "Polygon")
    ET.SubElement(poly, "altitudeMode").text = "clampToGround"
    outer = ET.SubElement(poly, "outerBoundaryIs")
    lr = ET.SubElement(outer, "LinearRing")
    closed = list(field_coords)
    if closed[0] != closed[-1]:
        closed.append(closed[0])
    ET.SubElement(lr, "coordinates").text = "\n".join(f"{c[0]},{c[1]},0" for c in closed)

    # Kameraabdeckungs-Rechtecke pro Streifen
    cov_folder = ET.SubElement(doc, "Folder")
    ET.SubElement(cov_folder, "name").text = "Kameraabdeckung"

    # Flugrichtungsvektor (Einheitsvektor in Streifenrichtung)
    # Der Streifenwinkel ist in mathematischen Grad (von Ost-Achse)
    angle_rad = deg2rad(angle_deg)
    # Flugrichtung: entlang der Streifen
    fly_dx = math.cos(angle_rad)   # Ost-Komponente
    fly_dy = math.sin(angle_rad)   # Nord-Komponente
    # Querrichtung (90° zur Flugrichtung): Kamerabreite
    perp_dx = -fly_dy
    perp_dy =  fly_dx
    half_w = img_w / 2.0

    m_lon = 111320.0 * math.cos(deg2rad(clat))
    m_lat = 111320.0

    def offset_ll(lon, lat, dx_m, dy_m):
        return (lon + dx_m / m_lon, lat + dy_m / m_lat)

    # Paare von WPs = Streifen
    wps_no_last = waypoints[:-1]  # letzten (=ersten) WP weglassen
    for i in range(0, len(wps_no_last) - 1, 2):
        wp_a = wps_no_last[i]      # (lon, lat)
        wp_b = wps_no_last[i + 1]  # (lon, lat)

        # 4 Ecken des Rechtecks
        # Flugrichtungsvektor aus tatsächlichen WP-Koordinaten bestimmen
        dx_m = (wp_b[0] - wp_a[0]) * m_lon
        dy_m = (wp_b[1] - wp_a[1]) * m_lat
        dist = math.hypot(dx_m, dy_m)
        if dist < 1:
            continue
        fly_x = dx_m / dist
        fly_y = dy_m / dist
        perp_x = -fly_y
        perp_y =  fly_x

        c1 = offset_ll(wp_a[0], wp_a[1], perp_x * half_w,  perp_y * half_w)
        c2 = offset_ll(wp_a[0], wp_a[1], perp_x * -half_w, perp_y * -half_w)
        c3 = offset_ll(wp_b[0], wp_b[1], perp_x * -half_w, perp_y * -half_w)
        c4 = offset_ll(wp_b[0], wp_b[1], perp_x * half_w,  perp_y * half_w)
        corners = [c1, c2, c3, c4, c1]

        pm = ET.SubElement(cov_folder, "Placemark")
        ET.SubElement(pm, "name").text = f"Streifen {i//2 + 1}"
        ET.SubElement(pm, "styleUrl").text = "#covStyle"
        poly2 = ET.SubElement(pm, "Polygon")
        ET.SubElement(poly2, "altitudeMode").text = "clampToGround"
        ob = ET.SubElement(poly2, "outerBoundaryIs")
        lr2 = ET.SubElement(ob, "LinearRing")
        ET.SubElement(lr2, "coordinates").text = "\n".join(f"{c[0]},{c[1]},0" for c in corners)

    # Wayline
    pm_line = ET.SubElement(doc, "Placemark")
    ET.SubElement(pm_line, "name").text = "Wayline"
    ET.SubElement(pm_line, "styleUrl").text = "#lineStyle"
    ls_elem = ET.SubElement(pm_line, "LineString")
    ET.SubElement(ls_elem, "altitudeMode").text = "relativeToGround"
    ET.SubElement(ls_elem, "coordinates").text = "\n".join(
        f"{wp[0]},{wp[1]},{alt}" for wp in waypoints
    )

    tree = ET.ElementTree(kml)
    ET.indent(tree, space="  ")
    with open(filepath, "wb") as f:
        tree.write(f, xml_declaration=True, encoding="utf-8")


def write_preview_kml(
    field_name: str,
    field_coords: List[Tuple[float, float]],
    waypoints: List[Tuple[float, float]],
    filepath: Path,
    color_idx: int = 0
):
    """Schreibt eine KML Vorschau-Datei mit Feldumriss und Flugspuren."""
    color = KML_COLORS[color_idx % len(KML_COLORS)]

    kml = ET.Element("kml", xmlns="http://www.opengis.net/kml/2.2")
    doc = ET.SubElement(kml, "Document")
    ET.SubElement(doc, "name").text = field_name

    # Style Feldumriss
    style_poly = ET.SubElement(doc, "Style", id="fieldStyle")
    ls = ET.SubElement(style_poly, "LineStyle")
    ET.SubElement(ls, "color").text = "ff00aaff"
    ET.SubElement(ls, "width").text = "2"
    ps = ET.SubElement(style_poly, "PolyStyle")
    ET.SubElement(ps, "color").text = "330000ff"
    ET.SubElement(ps, "fill").text = "1"

    # Style Flugspuren
    style_line = ET.SubElement(doc, "Style", id="trackStyle")
    ls2 = ET.SubElement(style_line, "LineStyle")
    ET.SubElement(ls2, "color").text = color
    ET.SubElement(ls2, "width").text = "2"

    # Style Wegpunkte
    style_wp = ET.SubElement(doc, "Style", id="wpStyle")
    icon_style = ET.SubElement(style_wp, "IconStyle")
    ET.SubElement(icon_style, "color").text = color
    ET.SubElement(icon_style, "scale").text = "0.6"
    icon = ET.SubElement(icon_style, "Icon")
    ET.SubElement(icon, "href").text = "http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png"

    # Feldumriss Placemark
    pm_field = ET.SubElement(doc, "Placemark")
    ET.SubElement(pm_field, "name").text = f"Feld: {field_name}"
    ET.SubElement(pm_field, "styleUrl").text = "#fieldStyle"
    poly = ET.SubElement(pm_field, "Polygon")
    ET.SubElement(poly, "altitudeMode").text = "clampToGround"
    outer = ET.SubElement(poly, "outerBoundaryIs")
    lr = ET.SubElement(outer, "LinearRing")
    closed = list(field_coords)
    if closed[0] != closed[-1]:
        closed.append(closed[0])
    ET.SubElement(lr, "coordinates").text = "\n".join(f"{c[0]},{c[1]},0" for c in closed)

    # Flugspuren als LineString
    folder = ET.SubElement(doc, "Folder")
    ET.SubElement(folder, "name").text = "Flugspuren"

    pm_track = ET.SubElement(folder, "Placemark")
    ET.SubElement(pm_track, "name").text = "Route"
    ET.SubElement(pm_track, "styleUrl").text = "#trackStyle"
    ls_elem = ET.SubElement(pm_track, "LineString")
    ET.SubElement(ls_elem, "altitudeMode").text = "relativeToGround"
    ET.SubElement(ls_elem, "coordinates").text = "\n".join(
        f"{wp[0]},{wp[1]},{CONFIG['altitude_m']}" for wp in waypoints
    )

    # Wegpunkte als Placemarks
    wp_folder = ET.SubElement(doc, "Folder")
    ET.SubElement(wp_folder, "name").text = "Wegpunkte"
    for i, (lon, lat) in enumerate(waypoints):
        pm_wp = ET.SubElement(wp_folder, "Placemark")
        ET.SubElement(pm_wp, "name").text = f"WP{i+1}"
        ET.SubElement(pm_wp, "styleUrl").text = "#wpStyle"
        pt = ET.SubElement(pm_wp, "Point")
        ET.SubElement(pt, "altitudeMode").text = "relativeToGround"
        ET.SubElement(pt, "coordinates").text = f"{lon},{lat},{CONFIG['altitude_m']}"

    tree = ET.ElementTree(kml)
    ET.indent(tree, space="  ")
    with open(filepath, "wb") as f:
        tree.write(f, xml_declaration=True, encoding="utf-8")

# ---------------------------------------------------------------------------
# KOMBINIERTE ÜBERSICHTS-KML (alle Felder)
# ---------------------------------------------------------------------------

def write_overview_kml(fields: list, filepath: Path):
    """Schreibt eine einzelne KML mit allen Feldern und Routen."""
    kml = ET.Element("kml", xmlns="http://www.opengis.net/kml/2.2")
    doc = ET.SubElement(kml, "Document")
    ET.SubElement(doc, "name").text = "NDVI Mission Übersicht"

    for idx, (name, coords, waypoints) in enumerate(fields):
        color = KML_COLORS[idx % len(KML_COLORS)]

        style_id = f"style_{idx}"
        style = ET.SubElement(doc, "Style", id=style_id)
        ls = ET.SubElement(style, "LineStyle")
        ET.SubElement(ls, "color").text = color
        ET.SubElement(ls, "width").text = "2"
        ps = ET.SubElement(style, "PolyStyle")
        ET.SubElement(ps, "color").text = color[:2] + color[2:]  # gleiche Farbe
        ET.SubElement(ps, "fill").text = "0"

        folder = ET.SubElement(doc, "Folder")
        ET.SubElement(folder, "name").text = name

        # Feldumriss
        pm = ET.SubElement(folder, "Placemark")
        ET.SubElement(pm, "name").text = name
        ET.SubElement(pm, "styleUrl").text = f"#{style_id}"
        poly = ET.SubElement(pm, "Polygon")
        ET.SubElement(poly, "altitudeMode").text = "clampToGround"
        outer = ET.SubElement(poly, "outerBoundaryIs")
        lr = ET.SubElement(outer, "LinearRing")
        closed = list(coords)
        if closed[0] != closed[-1]:
            closed.append(closed[0])
        ET.SubElement(lr, "coordinates").text = " ".join(f"{c[0]},{c[1]},0" for c in closed)

        # Route
        pm2 = ET.SubElement(folder, "Placemark")
        ET.SubElement(pm2, "name").text = f"Route {name}"
        ET.SubElement(pm2, "styleUrl").text = f"#{style_id}"
        ls_elem = ET.SubElement(pm2, "LineString")
        ET.SubElement(ls_elem, "altitudeMode").text = "relativeToGround"
        ET.SubElement(ls_elem, "coordinates").text = " ".join(
            f"{wp[0]},{wp[1]},{CONFIG['altitude_m']}" for wp in waypoints
        )

    tree = ET.ElementTree(kml)
    ET.indent(tree, space="  ")
    with open(filepath, "wb") as f:
        tree.write(f, xml_declaration=True, encoding="utf-8")

# ---------------------------------------------------------------------------
# KML EINLESEN
# ---------------------------------------------------------------------------

def parse_kml(filepath: str) -> List[Tuple[str, List[Tuple[float, float]], Optional[float]]]:
    """
    Liest Felder aus einer KML-Datei.
    Gibt Liste von (Name, [(lon, lat), ...], nullspur_winkel_oder_None) zurück.

    Strukturerkennung:
    - LineString ohne Namen + BoundaryStyle  → Feldgrenze
    - LineString Name='Nullspur*'            → Referenzwinkel für Streifenrichtung
    - Polygone mit AreaObstacleStyle         → innere Hindernisse (werden ignoriert)
    """
    tree = ET.parse(filepath)
    root = tree.getroot()

    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}")[0] + "}"

    def find_all(elem, tag):
        return elem.findall(f".//{ns}{tag}")

    def parse_coord_text(text: str) -> List[Tuple[float, float]]:
        coords = []
        for token in text.strip().split():
            parts = token.split(",")
            if len(parts) >= 2:
                try:
                    coords.append((float(parts[0]), float(parts[1])))
                except ValueError:
                    pass
        return coords

    def linestring_angle(coords: List[Tuple[float, float]]) -> float:
        """
        Winkel eines LineStrings als mathematischer Winkel (0–180°),
        kompatibel mit rotate_coords(): von Ost-Achse, gegen Uhrzeigersinn.
        atan2(dy, dx) statt atan2(dx, dy) → korrekte Parallelität zu Flugstreifen.
        """
        if len(coords) < 2:
            return 0.0
        lon0, lat0 = coords[0]
        lon1, lat1 = coords[-1]
        m_lon = 111320.0 * math.cos(deg2rad(lat0))
        dx = (lon1 - lon0) * m_lon   # Ost-Komponente in Metern
        dy = (lat1 - lat0) * 111320.0  # Nord-Komponente in Metern
        return rad2deg(math.atan2(dy, dx)) % 180

    file_stem = Path(filepath).stem
    field_coords = None
    nullspur_angle = None

    placemarks = find_all(root, "Placemark")
    for pm in placemarks:
        name_elem = pm.find(f"{ns}name")
        raw_name = (name_elem.text or "").strip() if name_elem is not None else ""
        style_elem = pm.find(f"{ns}styleUrl")
        style_url = (style_elem.text or "").lower() if style_elem is not None else ""

        # --- Nullspur erkennen ---
        if "nullspur" in raw_name.lower():
            for ls in pm.findall(f".//{ns}LineString"):
                coord_elem = ls.find(f"{ns}coordinates")
                if coord_elem is not None and coord_elem.text:
                    coords = parse_coord_text(coord_elem.text)
                    if len(coords) >= 2:
                        angle = linestring_angle(coords)
                        # Erste Nullspur gewinnt (nicht "Quer" bevorzugen)
                        if nullspur_angle is None or "quer" not in raw_name.lower():
                            nullspur_angle = angle

        # --- Feldgrenze: namenloser LineString mit BoundaryStyle ---
        if field_coords is None:
            for ls in pm.findall(f".//{ns}LineString"):
                coord_elem = ls.find(f"{ns}coordinates")
                if coord_elem is None or not coord_elem.text:
                    continue
                coords = parse_coord_text(coord_elem.text)
                if len(coords) < 3:
                    continue
                is_boundary = (
                    not raw_name or
                    "boundary" in style_url or
                    "grenze" in raw_name.lower()
                )
                if is_boundary:
                    if coords[0] != coords[-1]:
                        coords.append(coords[0])
                    field_coords = coords

    if field_coords is None:
        # Fallback: größtes Polygon nehmen
        largest = []
        for pm in placemarks:
            name_elem = pm.find(f"{ns}name")
            raw_name = (name_elem.text or "").strip() if name_elem is not None else ""
            for poly in pm.findall(f".//{ns}Polygon"):
                outer = poly.find(f".//{ns}outerBoundaryIs/{ns}LinearRing/{ns}coordinates")
                if outer is None:
                    outer = poly.find(f".//{ns}coordinates")
                if outer is None or not outer.text:
                    continue
                coords = parse_coord_text(outer.text)
                if len(coords) > len(largest):
                    largest = coords
                    field_coords = coords

    if field_coords is None:
        return []

    name = file_stem
    return [(name, field_coords, nullspur_angle)]

# ---------------------------------------------------------------------------
# SHAPEFILE EINLESEN (nur stdlib – kein fiona/pyshp)
# ---------------------------------------------------------------------------

def read_uint16_le(data: bytes, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]

def read_uint32_le(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]

def read_int32_be(data: bytes, offset: int) -> int:
    return struct.unpack_from(">i", data, offset)[0]

def read_int32_le(data: bytes, offset: int) -> int:
    return struct.unpack_from("<i", data, offset)[0]

def read_double_le(data: bytes, offset: int) -> float:
    return struct.unpack_from("<d", data, offset)[0]

def parse_dbf(filepath: str) -> List[dict]:
    """Liest Attributtabelle aus .dbf Datei (dBASE III)."""
    with open(filepath, "rb") as f:
        data = f.read()

    num_records = read_uint32_le(data, 4)
    header_size = read_uint16_le(data, 8)
    record_size = read_uint16_le(data, 10)

    # Felder lesen (ab Byte 32, je 32 Byte pro Feld)
    fields = []
    offset = 32
    while offset < header_size - 1:
        if data[offset] == 0x0D:
            break
        fname = data[offset:offset+11].replace(b"\x00", b"").decode("latin-1")
        ftype = chr(data[offset+11])
        flen  = data[offset+16]
        fields.append((fname, ftype, flen))
        offset += 32

    # Records lesen
    records = []
    r_offset = header_size
    for _ in range(num_records):
        if r_offset >= len(data):
            break
        deleted = data[r_offset]
        r_offset += 1
        rec = {}
        for fname, ftype, flen in fields:
            raw = data[r_offset:r_offset+flen].decode("latin-1").strip()
            rec[fname] = raw
            r_offset += flen
        if deleted != 0x2A:  # 0x2A = '*' = gelöscht
            records.append(rec)

    return records

def parse_shp(filepath: str) -> List[Tuple[str, List[Tuple[float, float]]]]:
    """
    Liest Polygone aus einem Shapefile (.shp + .dbf).
    Gibt Liste von (Name, [(lon, lat), ...]) zurück.
    Shape Type 5 = Polygon.
    """
    with open(filepath, "rb") as f:
        shp_data = f.read()

    # DBF für Namen
    dbf_path = filepath.replace(".shp", ".dbf").replace(".SHP", ".DBF")
    records = []
    if os.path.exists(dbf_path):
        try:
            records = parse_dbf(dbf_path)
        except Exception as e:
            print(f"  ⚠ DBF konnte nicht gelesen werden: {e}")

    # Name-Feld bestimmen (erstes Textfeld)
    name_field = None
    if records:
        for key in records[0]:
            if key.lower() in ("name", "id", "feldname", "field_name", "bezeichnung", "flaeche"):
                name_field = key
                break
        if name_field is None:
            name_field = list(records[0].keys())[0]

    fields_out = []
    offset = 100  # Header überspringen
    rec_idx = 0

    while offset < len(shp_data) - 8:
        # Record Header
        rec_num  = read_int32_be(shp_data, offset)
        content_len = read_int32_be(shp_data, offset + 4)  # in 16-bit words
        offset += 8

        shape_type = read_int32_le(shp_data, offset)

        if shape_type == 5:  # Polygon
            # Bounding Box (8 doubles à 8 Bytes = 64 Bytes)
            # Num Parts und Num Points
            num_parts  = read_int32_le(shp_data, offset + 36)
            num_points = read_int32_le(shp_data, offset + 40)
            parts_start = offset + 44
            points_start = parts_start + num_parts * 4

            part_starts = [read_int32_le(shp_data, parts_start + i * 4) for i in range(num_parts)]

            # Alle Punkte lesen
            all_points = []
            for i in range(num_points):
                x = read_double_le(shp_data, points_start + i * 16)
                y = read_double_le(shp_data, points_start + i * 16 + 8)
                all_points.append((x, y))

            # Erster Part = äußerer Ring
            start = part_starts[0]
            end   = part_starts[1] if num_parts > 1 else num_points
            ring  = all_points[start:end]

            # Name aus DBF
            if rec_idx < len(records) and name_field:
                name = records[rec_idx].get(name_field, f"Feld_{rec_idx+1}").strip()
                if not name:
                    name = f"Feld_{rec_idx+1}"
            else:
                name = f"Feld_{rec_idx+1}"

            if len(ring) >= 3:
                fields_out.append((name, ring, None))  # SHP hat keine Nullspur

        offset += content_len * 2
        rec_idx += 1

    return fields_out

# ---------------------------------------------------------------------------
# STATISTIKEN BERECHNEN
# ---------------------------------------------------------------------------

def compute_stats(waypoints: List[Tuple[float, float]], field_coords: List[Tuple[float, float]], cfg: dict) -> dict:
    """Berechnet Missionstatistiken."""
    # Gesamtstrecke
    total_dist = 0.0
    for i in range(1, len(waypoints)):
        total_dist += haversine_m(waypoints[i-1][1], waypoints[i-1][0], waypoints[i][1], waypoints[i][0])

    # Flugzeit
    flight_time_s = total_dist / cfg["speed_ms"]

    # Anzahl Fotos basierend auf Kamera-Intervall
    interval_s = cfg.get("capture_interval_s", 2.0)
    photos = int(flight_time_s / interval_s)

    # Feldfläche
    area_m2 = polygon_area_m2(field_coords)
    area_ha = area_m2 / 10000

    # Footprint
    img_w, img_h = compute_footprint(cfg["altitude_m"], cfg["hfov_deg"], cfg["aspect_ratio"])

    # GSD
    gsd_cm = (cfg["altitude_m"] * 0.00155) / 3.37 * 100  # 1.55µm Pixelgröße

    # Effektive Längsüberlappung
    dist_per_photo = cfg["speed_ms"] * interval_s
    overlap_front_eff = max(0.0, 1 - dist_per_photo / img_h)

    return {
        "area_ha": round(area_ha, 2),
        "num_waypoints": len(waypoints),
        "num_strips": len(waypoints) // 2,
        "total_dist_m": round(total_dist),
        "flight_time_min": round(flight_time_s / 60, 1),
        "estimated_photos": photos,
        "gsd_cm": round(gsd_cm, 1),
        "footprint_m": f"{img_w:.0f} × {img_h:.0f} m",
        "strip_spacing_m": round(img_w * (1 - cfg["overlap_side"]), 1),
        "overlap_front_eff_pct": round(overlap_front_eff * 100, 1),
        "dist_per_photo_m": round(dist_per_photo, 1),
    }

# ---------------------------------------------------------------------------
# HAUPTPROGRAMM
# ---------------------------------------------------------------------------

def process_files(input_paths: List[str], cfg: dict = None):
    if cfg is None:
        cfg = CONFIG

    first_path = Path(input_paths[0])
    out_dir = first_path.parent / cfg["output_dir"]
    out_dir.mkdir(exist_ok=True)

    all_fields_for_overview = []
    summary_rows = []
    color_idx = 0

    for input_path_str in input_paths:
        input_path = Path(input_path_str)
        if not input_path.exists():
            print(f"❌ Datei nicht gefunden: {input_path}")
            continue

        ext = input_path.suffix.lower()
        print(f"\n📂 Lese Datei: {input_path}")

        if ext == ".kml":
            fields = parse_kml(str(input_path))
        elif ext == ".shp":
            fields = parse_shp(str(input_path))
        else:
            print(f"❌ Unbekanntes Format: {ext}")
            continue

        if not fields:
            print("❌ Keine Felder gefunden!")
            continue

        print(f"✅ {len(fields)} Feld(er) gefunden\n")

        for idx, (name, coords, nullspur_angle) in enumerate(fields):
            safe_name = "".join(c if c.isalnum() or c in "-_. " else "_" for c in name).strip()
            if not safe_name:
                safe_name = f"Feld_{idx+1}"

            print(f"  🌾 {name}")

            if nullspur_angle is not None and cfg.get("strip_angle") is None:
                cfg_field = dict(cfg)
                cfg_field["strip_angle"] = nullspur_angle
                print(f"      Nullspur:    {nullspur_angle:.1f}° (aus KML)")
            else:
                cfg_field = cfg

            try:
                waypoints = generate_lawnmower(coords, cfg_field)
            except Exception as e:
                print(f"      ⚠ Fehler beim Spurplanen: {e}")
                continue

            stats = compute_stats(waypoints, coords, cfg_field)

            print(f"      Fläche:      {stats['area_ha']} ha")
            print(f"      Streifen:    {stats['num_strips']}")
            print(f"      Wegpunkte:   {stats['num_waypoints']}")
            print(f"      Strecke:     {stats['total_dist_m']} m")
            print(f"      Flugzeit:    ~{stats['flight_time_min']} min")
            print(f"      Foto alle:   {stats['dist_per_photo_m']} m  ({cfg_field.get('capture_interval_s', 2.0)}s × {cfg_field['speed_ms']} m/s)")
            print(f"      Überlappung: {stats['overlap_front_eff_pct']}% längs / {int(cfg_field['overlap_side']*100)}% quer")
            print(f"      Fotos (est): ~{stats['estimated_photos']}")
            print(f"      GSD:         {stats['gsd_cm']} cm/px")

            mission = build_inav_mission(waypoints, cfg_field, name)
            mission_path = out_dir / f"{safe_name}.mission"
            write_inav_mission(mission, mission_path)
            print(f"      💾 Mission:  {mission_path.name}")

            kml_path = out_dir / f"{safe_name}_preview.kml"
            write_preview_kml(name, coords, waypoints, kml_path, color_idx)
            print(f"      🗺  KML:      {kml_path.name}")

            # Debug-KML: Kameraabdeckung als grüne Rechtecke
            cov_path = out_dir / f"{safe_name}_coverage.kml"
            write_coverage_kml(name, coords, waypoints, cov_path, cfg_field)
            print(f"      🟩 Coverage: {cov_path.name}\n")

            all_fields_for_overview.append((name, coords, waypoints))
            color_idx += 1

            summary_rows.append({
                "Datei": input_path.name,
                "Feld": name,
                "Fläche (ha)": stats["area_ha"],
                "Streifen": stats["num_strips"],
                "Wegpunkte": stats["num_waypoints"],
                "Strecke (m)": stats["total_dist_m"],
                "Flugzeit (min)": stats["flight_time_min"],
                "Fotos (est)": stats["estimated_photos"],
                "GSD (cm/px)": stats["gsd_cm"],
            })

    if not summary_rows:
        print("❌ Keine Felder verarbeitet.")
        return

    # Übersichts-KML mit ALLEN Feldern aus allen Dateien
    overview_path = out_dir / "UEBERSICHT_alle_felder.kml"
    write_overview_kml(all_fields_for_overview, overview_path)
    print(f"🗺  Übersichts-KML: {overview_path}")

    # Zusammenfassung CSV
    csv_path = out_dir / "zusammenfassung.csv"
    keys = list(summary_rows[0].keys())
    with open(csv_path, "w", encoding="utf-8") as f:
        f.write(";".join(keys) + "\n")
        for row in summary_rows:
            f.write(";".join(str(row[k]) for k in keys) + "\n")
    print(f"📊 Zusammenfassung: {csv_path}")

    total_ha     = sum(r["Fläche (ha)"] for r in summary_rows)
    total_min    = sum(r["Flugzeit (min)"] for r in summary_rows)
    total_photos = sum(r["Fotos (est)"] for r in summary_rows)
    print(f"\n{'='*50}")
    print(f"  Felder gesamt:   {len(summary_rows)}")
    print(f"  Fläche gesamt:   {total_ha:.1f} ha")
    print(f"  Flugzeit gesamt: ~{total_min:.0f} min (~{total_min/60:.1f} h)")
    print(f"  Fotos gesamt:    ~{total_photos}")
    print(f"  Ausgabe in:      {out_dir.resolve()}")
    print(f"{'='*50}\n")

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def print_usage():
    print("""
Verwendung:
  python3 mission_planner.py <datei1.kml> [datei2.kml] [datei3.shp] ...
  python3 mission_planner.py *.kml --altitude 80 --speed 8

Optionen:
  --altitude N      Flughöhe in Metern (Standard: 100)
  --speed N         Fluggeschwindigkeit in m/s (Standard: 9)
  --overlap-side N  Seitenüberlappung 0.0–1.0 (Standard: 0.70)
  --overshoot N     Overshoot über Feldrand in Metern (Standard: 15)
  --angle N         Streifenwinkel in Grad (überschreibt Nullspur)
  --output-dir DIR  Ausgabeverzeichnis (Standard: output)
  --help            Diese Hilfe anzeigen
""")

if __name__ == "__main__":
    args = sys.argv[1:]

    if not args or "--help" in args or "-h" in args:
        print_usage()
        sys.exit(0)

    cfg = dict(CONFIG)

    # Eingabedateien und Optionen trennen
    input_files = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--altitude" and i + 1 < len(args):
            cfg["altitude_m"] = int(args[i+1]); i += 2
        elif a == "--speed" and i + 1 < len(args):
            cfg["speed_ms"] = float(args[i+1]); i += 2
        elif a == "--overlap-side" and i + 1 < len(args):
            cfg["overlap_side"] = float(args[i+1]); i += 2
        elif a == "--overshoot" and i + 1 < len(args):
            cfg["overshoot_m"] = float(args[i+1]); i += 2
        elif a == "--angle" and i + 1 < len(args):
            cfg["strip_angle"] = float(args[i+1]); i += 2
        elif a == "--output-dir" and i + 1 < len(args):
            cfg["output_dir"] = args[i+1]; i += 2
        elif not a.startswith("--"):
            input_files.append(a); i += 1
        else:
            print(f"⚠ Unbekanntes Argument: {a}"); i += 1

    if not input_files:
        print("❌ Keine Eingabedateien angegeben.")
        print_usage()
        sys.exit(1)

    process_files(input_files, cfg)
