#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 landwirt99
"""
NDVI Mission Planner – Browser GUI
====================================
Startet einen lokalen Webserver und öffnet die GUI im Browser.
Verwendung: python3 gui.py
"""

import http.server
import json
import math
import os
import sys
import threading
import urllib.parse
import webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler

# mission_planner.py muss im gleichen Ordner liegen
sys.path.insert(0, str(Path(__file__).parent))
from mission_planner import (
    parse_kml, parse_shp, generate_lawnmower, compute_stats,
    build_inav_mission, write_inav_mission, write_preview_kml,
    write_overview_kml, polygon_area_m2, CONFIG
)

PORT = 8742
OUT_DIR = Path(__file__).parent / "output"

# ---------------------------------------------------------------------------
# HTML / CSS / JS der GUI
# ---------------------------------------------------------------------------

HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<title>NDVI Mission Planner</title>
<link rel="stylesheet" href="/static/leaflet.css"/>
<link rel="stylesheet" href="/static/leaflet.draw.css"/>
<script src="/static/leaflet.js"></script>
<script src="/static/leaflet.draw.js"></script>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', sans-serif; background: #1a1a2e; color: #e0e0e0; display: flex; flex-direction: column; height: 100vh; overflow: hidden; }

  header { background: #16213e; padding: 10px 20px; display: flex; align-items: center; gap: 15px; border-bottom: 2px solid #0f3460; flex-shrink: 0; }
  header h1 { font-size: 1.2em; color: #e94560; }
  header span { font-size: 0.85em; color: #aaa; }

  #main { display: flex; flex: 1; overflow: hidden; }

  /* Sidebar */
  #sidebar { width: 320px; background: #16213e; overflow-y: auto; padding: 15px; display: flex; flex-direction: column; gap: 12px; border-right: 1px solid #0f3460; }

  .card { background: #0f3460; border-radius: 8px; padding: 12px; }
  .card h3 { font-size: 0.85em; color: #e94560; text-transform: uppercase; letter-spacing: 1px; margin-bottom: 10px; }

  label { font-size: 0.8em; color: #aaa; display: block; margin-bottom: 2px; margin-top: 8px; }
  label:first-of-type { margin-top: 0; }

  input[type=number], input[type=range], select {
    width: 100%; background: #1a1a2e; border: 1px solid #0f3460;
    color: #e0e0e0; padding: 5px 8px; border-radius: 4px; font-size: 0.85em;
  }
  input[type=range] { padding: 0; cursor: pointer; }
  .range-row { display: flex; align-items: center; gap: 8px; }
  .range-row input[type=range] { flex: 1; }
  .range-val { font-size: 0.85em; color: #e94560; min-width: 38px; text-align: right; }

  .btn { width: 100%; padding: 10px; border: none; border-radius: 6px; cursor: pointer; font-size: 0.9em; font-weight: bold; transition: 0.2s; }
  .btn-primary { background: #e94560; color: white; }
  .btn-primary:hover { background: #c73652; }
  .btn-secondary { background: #0f3460; color: #e0e0e0; border: 1px solid #e94560; }
  .toggle-switch { position:relative; display:inline-block; width:42px; height:22px; }
  .toggle-switch input { opacity:0; width:0; height:0; }
  .toggle-slider { position:absolute; cursor:pointer; top:0; left:0; right:0; bottom:0; background:#333; border-radius:22px; transition:.3s; }
  .toggle-slider:before { position:absolute; content:""; height:16px; width:16px; left:3px; bottom:3px; background:#aaa; border-radius:50%; transition:.3s; }
  input:checked + .toggle-slider { background:#e94560; }
  input:checked + .toggle-slider:before { transform:translateX(20px); background:#fff; }
  .btn-secondary:hover { background: #1a4a80; }
  .btn:disabled { opacity: 0.4; cursor: not-allowed; }

  #upload-area {
    border: 2px dashed #e94560; border-radius: 8px; padding: 20px;
    text-align: center; cursor: pointer; transition: 0.2s; font-size: 0.85em; color: #aaa;
  }
  #upload-area:hover, #upload-area.drag { background: #1a1a2e; border-color: #fff; }
  #upload-area input { display: none; }

  #field-list { display: flex; flex-direction: column; gap: 6px; }
  .field-item {
    background: #1a1a2e; border-radius: 6px; padding: 8px 10px;
    display: flex; justify-content: space-between; align-items: center;
    border-left: 3px solid #e94560; font-size: 0.82em; cursor: pointer;
  }
  .field-item:hover { background: #222244; }
  .field-item.active { border-left-color: #00ff88; }
  .field-item .fi-name { font-weight: bold; color: #e0e0e0; }
  .field-item .fi-info { color: #aaa; font-size: 0.9em; }
  .field-item .fi-del  { color: #e94560; cursor: pointer; padding: 0 4px; font-size: 1.1em; }
  .field-item .fi-edit { color: #ffaa00; cursor: pointer; padding: 0 4px; font-size: 1.0em; }

  /* Feld-Drawer (eigene Spalte im Flex-Layout) */
  #field-drawer {
    width: 0; min-width: 0; overflow: hidden;
    background: #16213e;
    border-right: 1px solid #0f3460;
    transition: width 0.25s ease, min-width 0.25s ease;
    display: flex; flex-direction: column; flex-shrink: 0;
  }
  #field-drawer.open { width: 300px; min-width: 300px; }
  #field-drawer-footer {
    flex-shrink: 0; display: flex; flex-direction: column; gap: 4px;
    padding: 10px 14px; background: #16213e; border-top: 1px solid #0f3460;
    box-shadow: 0 -4px 12px rgba(0,0,0,0.35);
  }
  #field-drawer-footer:empty { display: none; }
  #field-drawer-footer .btn { font-size: 0.85em; padding: 7px; margin-top: 0; }
  #field-drawer-header {
    display: flex; align-items: center; justify-content: space-between;
    padding: 12px 14px; background: #0f3460; flex-shrink: 0;
    border-bottom: 1px solid #1a3a6a;
  }
  #field-drawer-header .drawer-title { font-size: 1.0em; font-weight: bold; color: #e0e0e0; }
  #field-drawer-header .drawer-close { cursor: pointer; color: #e94560; font-size: 1.3em; padding: 0 4px; }
  #field-drawer-body { flex: 1; overflow-y: auto; padding: 14px; display: flex; flex-direction: column; gap: 10px; }
  #field-drawer label { font-size: 0.88em; color: #aaa; display:block; margin-top:8px; margin-bottom:3px; }
  #field-drawer label:first-of-type { margin-top:0; }
  #field-drawer input[type=text], #field-drawer input[type=number], #field-drawer select {
    width:100%; background:#1a1a2e; border:1px solid #0f3460;
    color:#e0e0e0; padding:6px 9px; border-radius:4px; font-size:0.9em;
  }
  #field-drawer .range-row { display:flex; align-items:center; gap:8px; }
  #field-drawer .range-row input[type=range] { flex:1; }
  #field-drawer .range-val { font-size:0.88em; color:#e94560; min-width:48px; text-align:right; }
  #field-drawer .btn { font-size:0.88em; padding:8px; margin-top:4px; }

  #stats-box { font-size: 0.82em; line-height: 1.8; }
  #stats-box .stat-row { display: flex; justify-content: space-between; }
  #stats-box .stat-val { color: #00ff88; font-weight: bold; }

  #log { font-size: 0.75em; color: #aaa; max-height: 80px; overflow-y: auto; font-family: monospace; }

  /* Sidebar Tabs */
  #sidebar { width: 320px; background: #16213e; overflow: hidden; display: flex; flex-direction: column; border-right: 1px solid #0f3460; }
  .sidebar-tabs { display: flex; flex-shrink: 0; border-bottom: 2px solid #0f3460; }
  .sidebar-tab {
    flex: 1; padding: 10px 8px; text-align: center; cursor: pointer;
    font-size: 0.95em; font-weight: bold; color: #aaa;
    border-bottom: 3px solid transparent; transition: 0.2s;
    user-select: none;
  }
  .sidebar-tab:hover { color: #e0e0e0; background: #1a2a4a; }
  .sidebar-tab.active { color: #e94560; border-bottom-color: #e94560; background: #1a2a4a; }
  .sidebar-panel { display: none; flex: 1; overflow-y: auto; padding: 12px; flex-direction: column; gap: 10px; }
  .sidebar-panel.active { display: flex; }
  #map { flex: 1; min-height: 0; background: #2a2a3e; }

  /* Startpunkt-Hinweis */
  #start-hint {
    position: absolute; top: 70px; left: 50%; transform: translateX(-50%);
    background: rgba(233,69,96,0.9); color: white; padding: 8px 18px;
    border-radius: 20px; font-size: 0.85em; z-index: 1000; display: none;
    pointer-events: none;
  }

  .leaflet-popup-content { font-size: 0.85em; }
</style>
</head>
<body>

<header>
  <h1>🚁 NDVI Mission Planner</h1>
  <span>Mapir Survey3W RGN · INAV 8 · Multirotor</span>
</header>

<div id="main">
<div id="sidebar">

  <!-- Tab-Navigation -->
  <div class="sidebar-tabs">
    <div class="sidebar-tab active" id="tab-btn-felder"    onclick="switchTab('felder')">🌾 Felder</div>
    <div class="sidebar-tab"        id="tab-btn-parameter" onclick="switchTab('parameter')">⚙️ Parameter</div>
    <div class="sidebar-tab"        id="tab-btn-ergebnis"  onclick="switchTab('ergebnis')">📊 Ergebnisse</div>
  </div>

  <!-- Tab: Felder -->
  <div class="sidebar-panel active" id="tab-felder">

    <!-- KML Upload -->
    <div class="card">
      <h3>📂 Felder laden</h3>
      <div id="upload-area" onclick="document.getElementById('file-input').click()"
           ondragover="event.preventDefault();this.classList.add('drag')"
           ondragleave="this.classList.remove('drag')"
           ondrop="handleDrop(event)">
        <input type="file" id="file-input" accept=".kml,.shp" multiple onchange="loadFiles(this.files)">
        KML oder SHP hier ablegen<br>oder klicken
      </div>
    </div>

    <!-- Feld zeichnen -->
    <div class="card">
      <h3>✏️ Feld zeichnen</h3>
      <div style="font-size:0.78em;color:#aaa;margin-bottom:8px;">Polygon direkt auf der Karte zeichnen. Doppelklick zum Abschließen.</div>
      <button class="btn btn-secondary" id="btn-draw" onclick="startDrawing()">✏️ Neues Feld zeichnen</button>
      <button class="btn btn-secondary" id="btn-draw-cancel" onclick="cancelDrawing()" style="display:none;margin-top:4px;border-color:#ff4455;color:#ff4455;">✕ Abbrechen</button>
      <div id="draw-name-row" style="display:none;margin-top:8px;">
        <label>Feldname</label>
        <input type="text" id="draw-field-name" placeholder="z.B. Mein Feld" style="width:100%;background:#1a1a2e;border:1px solid #0f3460;color:#e0e0e0;padding:5px 8px;border-radius:4px;font-size:0.85em;">
        <button class="btn btn-primary" onclick="confirmDrawnField()" style="margin-top:6px;">✅ Feld übernehmen</button>
      </div>
    </div>

    <!-- Feldliste -->
    <div class="card" id="field-list-card" style="display:none">
      <h3>🌾 Felder</h3>
      <div id="field-list"></div>
    </div>

    <!-- Berechnen – sticky am unteren Rand -->
    <div style="position:sticky;bottom:0;background:#16213e;padding:8px 0 4px 0;margin-top:auto;">
      <button class="btn btn-primary" id="btn-calc" onclick="calculate()" disabled>
        🚀 Mission berechnen
      </button>
    </div>

    <!-- Download -->
    <div class="card" id="download-card" style="display:none">
      <h3>💾 Download</h3>
      <button class="btn btn-secondary" onclick="downloadAll()" style="margin-bottom:6px">
        ⬇ Alle .mission Dateien (ZIP)
      </button>
      <button class="btn btn-secondary" onclick="downloadKML()">
        ⬇ Übersichts-KML
      </button>
    </div>

    <!-- Log -->
    <div class="card">
      <h3>📋 Log</h3>
      <div id="log">Bereit.</div>
    </div>

  </div><!-- /tab-felder -->

  <!-- Tab: Parameter -->
  <div class="sidebar-panel" id="tab-parameter">

    <div class="card">
      <h3>⚙️ Standard-Parameter <span style="font-size:0.75em;color:#aaa;font-weight:normal;">(für alle Felder)</span></h3>

      <label>Flughöhe (m)</label>
      <div class="range-row">
        <input type="range" id="altitude" min="30" max="150" value="100" oninput="syncAltitude()">
        <span class="range-val" id="altitude-val">100 m</span>
      </div>

      <label>Seitenüberlappung (%)</label>
      <div class="range-row">
        <input type="range" id="overlap-side" min="50" max="90" value="70" oninput="syncParam(this,'overlap-side-val','%'); saveSession();">
        <span class="range-val" id="overlap-side-val">70%</span>
      </div>

      <label>Geschwindigkeit (m/s)</label>
      <div class="range-row">
        <input type="range" id="speed" min="2" max="15" value="10" step="0.5" oninput="calcOverlap()">
        <span class="range-val" id="speed-val">10.0 m/s</span>
      </div>

      <label>Kamera-Intervall (s)</label>
      <div class="range-row">
        <input type="range" id="interval" min="1" max="5" value="2" step="0.5" oninput="calcOverlap()">
        <span class="range-val" id="interval-val">2.0s</span>
      </div>

      <div style="background:#1a1a2e;border-radius:6px;padding:8px;margin-top:8px;font-size:0.82em;">
        <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
          <span>Längsüberlappung</span>
          <span class="range-val" id="overlap-front-eff-display">87%</span>
        </div>
        <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
          <span>Seitenüberlappung</span>
          <span class="range-val" id="overlap-side-display">70%</span>
        </div>
        <div style="display:flex;justify-content:space-between;">
          <span>Foto alle</span>
          <span class="range-val" id="photo-dist-display">20.0 m</span>
        </div>
      </div>

      <label>Overshoot Feldrand (m)</label>
      <div class="range-row">
        <input type="range" id="overshoot" min="0" max="40" value="15" oninput="syncParam(this,'overshoot-val','m'); saveSession();">
        <span class="range-val" id="overshoot-val">15m</span>
      </div>

      <label>Geländefolge (Terrain Following)</label>
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:4px;">
        <label class="toggle-switch">
          <input type="checkbox" id="terrain-follow" onchange="saveSession();">
          <span class="toggle-slider"></span>
        </label>
        <span style="font-size:0.85em;color:#aaa;" id="terrain-follow-label">Aus – konstante Höhe über Start</span>
      </div>
      <div style="font-size:0.76em;color:#666;">DGM1 M-V (1 m), außerhalb EUDEM 25 m · WP-Höhe = Gelände + AGL</div>
      <label>Geländetoleranz (Zwischenpunkte)</label>
      <div class="range-row">
        <input type="range" id="terrain-tol" min="2" max="15" step="1" value="5" oninput="syncParam(this,'terrain-tol-val','%'); saveSession();">
        <span class="range-val" id="terrain-tol-val">5%</span>
      </div>
      <div style="font-size:0.76em;color:#666;">Kleiner = mehr Zwischenpunkte (% der Flughöhe). INAV max. 120 WPs.</div>

      <label>Streifenwinkel</label>
      <select id="angle-mode" onchange="toggleAngleInput(); saveSession();">
        <option value="best">Kürzeste Strecke (Automatisch)</option>
        <option value="auto">Nullspur aus KML</option>
        <option value="longest">Längste Kante</option>
        <option value="manual">Manuell eingeben</option>
      </select>
      <div id="angle-manual" style="display:none; margin-top:6px;">
        <input type="number" id="angle-val" min="0" max="179" value="90" placeholder="Kompass 0–179°" oninput="saveSession();">
        <div style="font-size:0.75em;color:#aaa;margin-top:3px;">0°=N↔S &nbsp;·&nbsp; 90°=O↔W &nbsp;·&nbsp; 45°=NO↔SW</div>
      </div>
    </div>

  </div><!-- /tab-parameter -->

  <!-- Tab: Ergebnis -->
  <div class="sidebar-panel" id="tab-ergebnis">

    <div class="card" id="stats-card-inner">
      <h3>📊 Statistik</h3>
      <div id="stats-box"></div>
    </div>

  </div><!-- /tab-ergebnis -->

</div><!-- /sidebar -->

<!-- Feld-Drawer (eigene Spalte zwischen Sidebar und Karte) -->
<div id="field-drawer">
  <div id="field-drawer-header">
    <span class="drawer-title" id="field-drawer-title">Feld</span>
    <span class="drawer-close" onclick="closeDrawer()">✕</span>
  </div>
  <div id="field-drawer-body"></div>
  <div id="field-drawer-footer"></div>
</div>

<div style="position:relative; flex:1; display:flex; flex-direction:column; min-height:0;">
  <div id="map" style="flex:1; min-height:0;"></div>
  <div id="start-hint">📍 Klicke auf die Karte um den Startpunkt zu setzen</div>
  <!-- Höhenprofil-Panel -->
  <div id="elev-panel" style="display:none; position:absolute; bottom:0; left:50%; transform:translateX(-50%);
       width:min(1200px,96%); background:#0d1b2e; border:1px solid #1a3a5c; border-bottom:none;
       border-radius:8px 8px 0 0; box-shadow:0 -4px 20px rgba(0,0,0,0.5); z-index:1000;">
    <div style="display:flex; align-items:center; justify-content:space-between; padding:6px 12px; cursor:pointer; user-select:none;"
         onclick="toggleElevPanel()">
      <span style="font-size:1.0em; color:#ccc; font-weight:bold;" id="elev-panel-title">📈 Höhenprofil</span>
      <span id="elev-panel-chevron" style="color:#aaa; font-size:0.9em;">▲</span>
    </div>
    <div id="elev-panel-body" style="padding:0 12px 10px;">
      <svg id="elev-svg" viewBox="0 0 1200 230" width="100%" style="display:block; background:#0a1628; border-radius:4px;"></svg>
      <div id="elev-attrib" style="font-size:0.72em; color:#789; margin-top:4px; text-align:right;"></div>
    </div>
  </div>
</div>
</div><!-- /main -->

<script>
// ---------------------------------------------------------------------------
// Karte initialisieren
// ---------------------------------------------------------------------------

// Globaler JS Fehler-Catcher
window.onerror = (msg, src, line) => {
  log('❌ JS Fehler: ' + msg + ' (Zeile ' + line + ')');
};

const map = L.map('map', { preferCanvas: true, zoomControl: false }).setView([53.9, 12.5], 8);
L.control.zoom({ position: 'bottomleft' }).addTo(map);

// Leaflet Marker-Icons korrigieren (lokale Pfade)
delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconUrl:       '/static/marker-icon.png',
  shadowUrl:     '/static/marker-shadow.png',
  iconRetinaUrl: '/static/marker-icon.png',
});

L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '© OpenStreetMap', maxZoom: 19
}).addTo(map);

// Tile-Layer Auswahl
const esriSat = L.tileLayer(
  'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
  { attribution: '© Esri, Maxar, Earthstar Geographics', maxZoom: 19 }
);
const esriHybrid = L.layerGroup([
  L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    { attribution: '© Esri', maxZoom: 19 }),
  L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}',
    { attribution: '© Esri', maxZoom: 19 }),
  L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}',
    { attribution: '© Esri', maxZoom: 19 }),
]);
const tileLayers = {
  'Satellit (Esri)': esriSat,
  'Satellit + Straßen': esriHybrid,
  'OpenStreetMap': L.tileLayer(
    'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    { attribution: '© OpenStreetMap', maxZoom: 19 }
  ),
  'Topo (OpenTopoMap)': L.tileLayer(
    'https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png',
    { attribution: '© OpenTopoMap', maxZoom: 17 }
  ),
  'Höhenkarte (Esri Topo)': L.tileLayer(
    'https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}',
    { attribution: '© Esri, HERE, Garmin, FAO, NOAA, USGS', maxZoom: 19 }
  ),
};

// Standard: Satellit
esriSat.addTo(map);

// Karte nach vollem Laden neu berechnen
window.addEventListener('load', () => { setTimeout(() => map.invalidateSize(), 100); });

// Layer – müssen VOR der Layer-Kontrolle definiert werden
const fieldLayer    = L.layerGroup().addTo(map);
const coverageLayer = L.layerGroup().addTo(map);
const routeLayer    = L.layerGroup().addTo(map);
const wpLayer       = L.layerGroup().addTo(map);
const startLayer    = L.layerGroup().addTo(map);

// Layer-Kontrolle (oben rechts)
L.control.layers(tileLayers, {
  '🟩 Kameraabdeckung': coverageLayer,
  '🔵 Wayline':         routeLayer,
  '🔢 Wegpunkte':       wpLayer,
  '🌾 Felder':          fieldLayer,
}, { position: 'topright', collapsed: false }).addTo(map);

// Zustand
let fields = [];          // [{name, coords, nullspur_angle, color, start_point}]
let pickingStartForField = null;  // Index des Feldes für das der Startpunkt gesetzt wird
let lastResults = null;

const COLORS = ['#ff4455','#00cc88','#4499ff','#ffaa00','#cc44ff','#00ddff'];

// ---------------------------------------------------------------------------
// Leaflet.draw – Feld zeichnen
// ---------------------------------------------------------------------------
let drawLayer = new L.FeatureGroup().addTo(map);
let drawControl = null;
let activeDrawer = null;
let drawnPolygon = null;  // Zuletzt gezeichnetes Polygon (vor Bestätigung)

function startDrawing() {
  // Bestehende Draw-Instanz aufräumen
  if (activeDrawer) { activeDrawer.disable(); activeDrawer = null; }

  drawnPolygon = null;
  drawLayer.clearLayers();

  document.getElementById('btn-draw').style.display = 'none';
  document.getElementById('btn-draw-cancel').style.display = 'block';
  document.getElementById('draw-name-row').style.display = 'none';

  activeDrawer = new L.Draw.Polygon(map, {
    shapeOptions: {
      color: '#e94560',
      weight: 2,
      fillOpacity: 0.15,
    },
    showArea: true,
    metric: true,
    allowIntersection: false,
  });
  activeDrawer.enable();
  log('✏️ Polygon zeichnen – Klicken um Punkte zu setzen, Doppelklick zum Abschließen');
}

function cancelDrawing() {
  if (activeDrawer) { activeDrawer.disable(); activeDrawer = null; }
  drawLayer.clearLayers();
  drawnPolygon = null;
  document.getElementById('btn-draw').style.display = 'block';
  document.getElementById('btn-draw-cancel').style.display = 'none';
  document.getElementById('draw-name-row').style.display = 'none';
  log('✕ Zeichnen abgebrochen');
}

map.on(L.Draw.Event.CREATED, function(e) {
  activeDrawer = null;
  drawLayer.clearLayers();

  const layer = e.layer;
  drawLayer.addLayer(layer);

  // Leaflet.draw Edit-Control aktivieren damit Punkte verschiebbar sind
  if (drawControl) { map.removeControl(drawControl); }
  drawControl = new L.Control.Draw({
    draw: false,
    edit: {
      featureGroup: drawLayer,
      remove: false,
    }
  });
  map.addControl(drawControl);

  drawnPolygon = layer;

  document.getElementById('btn-draw-cancel').style.display = 'none';
  document.getElementById('btn-draw').style.display = 'block';
  document.getElementById('draw-name-row').style.display = 'block';

  // Vorschlag für Feldnamen
  const existing = fields.length + 1;
  document.getElementById('draw-field-name').value = `Feld_${existing}`;
  document.getElementById('draw-field-name').focus();
  document.getElementById('draw-field-name').select();

  log('✅ Polygon gezeichnet – Punkte verschiebbar, dann Feldname eingeben und übernehmen');
});

map.on(L.Draw.Event.EDITED, function(e) {
  e.layers.eachLayer(layer => { drawnPolygon = layer; });
});

function confirmDrawnField() {
  if (!drawnPolygon) { log('❌ Kein Polygon gezeichnet'); return; }

  const name = document.getElementById('draw-field-name').value.trim() || `Feld_${fields.length + 1}`;
  const latlngs = drawnPolygon.getLatLngs()[0];

  // Leaflet gibt [lat,lng] – wir brauchen [lon,lat]
  const coords = latlngs.map(ll => [ll.lng, ll.lat]);
  // Polygon schließen (erster = letzter Punkt)
  if (coords.length > 0 && (coords[0][0] !== coords[coords.length-1][0] || coords[0][1] !== coords[coords.length-1][1])) {
    coords.push(coords[0]);
  }

  const color = COLORS[fields.length % COLORS.length];
  fields.push({
    name:           name,
    coords:         coords,
    nullspur_angle: null,  // kein KML → kein Nullspur-Winkel
    color:          color,
    start_point:    null,
  });
  sortFields();

  // Zeichnungs-Layer aufräumen
  drawLayer.clearLayers();
  drawnPolygon = null;
  if (drawControl) { map.removeControl(drawControl); drawControl = null; }

  document.getElementById('draw-name-row').style.display = 'none';

  renderFieldList();
  renderFieldPolygons();
  updateButtons();
  saveSession();
  log(`✅ Feld "${name}" mit ${coords.length - 1} Punkten übernommen`);
}

// ---------------------------------------------------------------------------
// Hilfsfunktionen
// ---------------------------------------------------------------------------
function log(msg) {
  const el = document.getElementById('log');
  el.innerHTML = msg + '<br>' + el.innerHTML;
}

function syncParam(el, valId, unit='') {
  const suffix = unit || (el.id === 'altitude' ? ' m' : '');
  document.getElementById(valId).textContent = el.value + suffix;
}

// Kamera-Specs (Mapir Survey3W) – lange Seite (4032px) parallel zur Flugrichtung
// → Quer (Streifenabstand): 139.1m @ 100m (3024px-Seite)
// → Längs (Überlappung):   185.4m @ 100m (4032px-Seite)
const SENSOR_QUER_MM = 4.6872;  // mm (3024px) – quer zur Flugrichtung
const SENSOR_LAENGS_MM = 6.2496; // mm (4032px) – längs zur Flugrichtung
const FOCAL_MM    = 3.37;

function getImgDims(altitude) {
  const imgW = 2 * altitude * Math.tan(Math.atan(SENSOR_QUER_MM   / (2 * FOCAL_MM)));  // quer
  const imgH = 2 * altitude * Math.tan(Math.atan(SENSOR_LAENGS_MM / (2 * FOCAL_MM)));  // längs
  return { imgH, imgW };
}

function calcOverlap() {
  const altitude = parseFloat(document.getElementById('altitude').value);
  const speed    = parseFloat(document.getElementById('speed').value);
  const interval = parseFloat(document.getElementById('interval').value);

  document.getElementById('speed-val').textContent    = speed.toFixed(1) + ' m/s';
  const ivEl = document.getElementById('interval-val');
  ivEl.textContent = interval.toFixed(1) + 's' + (interval < 1.5 ? ' ⚠' : '');
  ivEl.title = interval < 1.5 ? 'Unter 1,5 s: prüfen, ob die Kamera (Survey3W, JPG) so schnell auslösen kann' : '';

  const { imgH, imgW } = getImgDims(altitude);
  const photoDist      = speed * interval;
  const overlapFront   = (1 - photoDist / imgH) * 100;
  const overlapSide    = parseFloat(document.getElementById('overlap-side').value);
  const stripSpacing   = imgW * (1 - overlapSide / 100);

  document.getElementById('photo-dist-display').textContent = photoDist.toFixed(1) + ' m';

  const frontEl = document.getElementById('overlap-front-eff-display');
  frontEl.textContent = Math.round(overlapFront) + '%';
  if (overlapFront < 60) {
    frontEl.style.color = '#ff4455';
    frontEl.textContent += ' ⚠ zu wenig!';
  } else if (overlapFront < 70) {
    frontEl.style.color = '#ffaa00';
    frontEl.textContent += ' ⚠';
  } else {
    frontEl.style.color = '#00ff88';
  }

  document.getElementById('overlap-side-display').textContent = overlapSide.toFixed(0) + '%';

  // Nur speichern wenn Änderung vom Nutzer kommt (nicht bei Remote-Sync)
  if (!applyingRemote) saveSession();
}

function syncAltitude() {
  const val = document.getElementById('altitude').value;
  document.getElementById('altitude-val').textContent = val + ' m';
  calcOverlap();
}

function getParams() {
  const altitude   = parseFloat(document.getElementById('altitude').value);
  const speed      = parseFloat(document.getElementById('speed').value);
  const interval   = parseFloat(document.getElementById('interval').value);
  const { imgH }   = getImgDims(altitude);
  const photoDist  = speed * interval;
  const overlapFront = Math.max(0, 1 - photoDist / imgH);

  return {
    altitude_m:          altitude,
    speed_ms:            speed,
    overlap_side:        parseFloat(document.getElementById('overlap-side').value) / 100,
    overlap_front:       overlapFront,
    capture_interval_s:  interval,
    overshoot_m:         parseFloat(document.getElementById('overshoot').value),
    angle_mode:          document.getElementById('angle-mode').value,
    // Kompass-Bearing → interner Winkel: bearing=0(N)→internal=90, bearing=90(O)→internal=0
    angle_manual:        (90 - (parseFloat(document.getElementById('angle-val').value) || 0) + 360) % 180,
    terrain_follow:      document.getElementById('terrain-follow').checked,
    terrain_tol_pct:     parseFloat(document.getElementById('terrain-tol').value),
  };
}

// Beim Laden einmal berechnen + Session laden
window.addEventListener('load', () => { setTimeout(() => { map.invalidateSize(); calcOverlap(); loadSession(); }, 150); });

function switchTab(name) {
  ['felder','parameter','ergebnis'].forEach(t => {
    document.getElementById('tab-btn-'+t).classList.toggle('active', t === name);
    document.getElementById('tab-'+t).classList.toggle('active', t === name);
  });
}

function toggleAngleInput() {
  document.getElementById('angle-manual').style.display =
    document.getElementById('angle-mode').value === 'manual' ? 'block' : 'none';
}

function updateButtons() {
  const hasFields = fields.length > 0;
  document.getElementById('btn-calc').disabled = !hasFields;
  document.getElementById('btn-calc').textContent = '🚀 Mission berechnen';
}

// ---------------------------------------------------------------------------
// Session speichern / laden (Server + localStorage)
// Tabs arbeiten unabhängig – Session wird beim Öffnen vom Server geladen
// ---------------------------------------------------------------------------
const SESSION_KEY = 'ndvi_session';
let saveTimer = null;
let applyingRemote = false;

function getParamsRaw() {
  return {
    altitude:       document.getElementById('altitude').value,
    overlap_side:   document.getElementById('overlap-side').value,
    speed:          document.getElementById('speed').value,
    interval:       document.getElementById('interval').value,
    overshoot:      document.getElementById('overshoot').value,
    angle_mode:     document.getElementById('angle-mode').value,
    angle_val:      document.getElementById('angle-val').value,
    terrain_follow: document.getElementById('terrain-follow').checked,
    terrain_tol:    document.getElementById('terrain-tol').value,
  };
}

function applyParamsRaw(p) {
  if (!p) return;
  if (p.altitude)     { document.getElementById('altitude').value     = p.altitude;     syncAltitude(); }
  if (p.overlap_side) { document.getElementById('overlap-side').value = p.overlap_side; }
  if (p.speed)        { document.getElementById('speed').value        = p.speed;        }
  if (p.interval)     { document.getElementById('interval').value     = p.interval;     }
  if (p.overshoot)    { document.getElementById('overshoot').value    = p.overshoot;    syncParam(document.getElementById('overshoot'),'overshoot-val','m'); }
  if (p.angle_mode)   { document.getElementById('angle-mode').value   = p.angle_mode;  toggleAngleInput(); }
  if (p.angle_val)    { document.getElementById('angle-val').value    = p.angle_val;   }
  if (p.terrain_follow !== undefined) {
    document.getElementById('terrain-follow').checked = p.terrain_follow;
    updateTerrainLabel();
  }
  if (p.terrain_tol) { document.getElementById('terrain-tol').value = p.terrain_tol; syncParam(document.getElementById('terrain-tol'),'terrain-tol-val','%'); }
  calcOverlap();
}

function updateTerrainLabel() {
  const on = document.getElementById('terrain-follow').checked;
  document.getElementById('terrain-follow-label').textContent =
    on ? 'An – WP-Höhe = Gelände + AGL' : 'Aus – konstante Höhe über Start';
}
document.getElementById('terrain-follow').addEventListener('change', updateTerrainLabel);

function buildSessionData() {
  return { fields, params: getParamsRaw(), lastResults };
}

function applySessionData(data, autoCalculate = false) {
  if (!data || !data.fields) return;
  // Farbe sicherstellen falls nicht gespeichert
  fields = data.fields.map((f, i) => ({
    ...f,
    color: f.color || COLORS[i % COLORS.length],
  })).sort((a, b) => a.name.localeCompare(b.name, 'de'));
  applyParamsRaw(data.params);
  renderFieldList();
  renderFieldPolygons();
  startLayer.clearLayers();
  fields.forEach(f => {
    if (f.start_point) {
      L.marker([f.start_point.lat, f.start_point.lon], { icon: startIcon })
        .bindPopup(`🏠 Startpunkt: ${f.name}`)
        .addTo(startLayer);
    }
  });
  updateButtons();
  // Gespeicherte Mission-Ergebnisse wiederherstellen – nur für vorhandene Felder
  if (data.lastResults && data.lastResults.results) {
    const validResults = data.lastResults.results.filter(r =>
      fields.some(f => f.name === r.name)
    );
    if (validResults.length > 0) {
      lastResults = { results: validResults };
      renderRoutes(validResults);
      renderStats(validResults);
      document.getElementById('download-card').style.display = 'block';
    } else {
      lastResults = null;
      routeLayer.clearLayers();
      wpLayer.clearLayers();
      coverageLayer.clearLayers();
    }
  }
  if (autoCalculate && fields.length > 0) calculate();
}

function saveSession(immediate = false) {
  const data = buildSessionData();
  // localStorage sofort aktualisieren (auch bei leerem Stand)
  try { localStorage.setItem(SESSION_KEY, JSON.stringify(data)); } catch(e) {}
  // Keine leere Session auf Server speichern – würde gespeicherte Felder überschreiben
  if (fields.length === 0) return;
  // Server: sofort bei important actions, sonst Debounce 500ms
  const doSave = () => {
    fetch('/session/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    }).catch(() => {});
  };
  if (immediate) {
    doSave();
  } else {
    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(doSave, 500);
  }
}

async function loadSession(fromServerOnly = false) {
  let data = null;
  // Immer zuerst vom Server laden
  try {
    const r = await fetch('/session/load', { method: 'POST', body: '{}' });
    const j = await r.json();
    if (j.fields && j.fields.length > 0) data = j;
  } catch(e) {}
  // Fallback: localStorage – nur beim automatischen Laden beim Start
  if (!data && !fromServerOnly) {
    try {
      const raw = localStorage.getItem(SESSION_KEY);
      if (raw) data = JSON.parse(raw);
    } catch(e) {}
  }
  if (!data || !data.fields || data.fields.length === 0) {
    if (fromServerOnly) log('📂 Kein gespeicherter Stand auf dem Server.');
    return;
  }
  applyingRemote = true;
  applySessionData(data);
  applyingRemote = false;
  log(`📂 Session geladen: ${fields.length} Feld(er)`);
}

// ---------------------------------------------------------------------------
// Datei laden
// ---------------------------------------------------------------------------
function handleDrop(e) {
  e.preventDefault();
  document.getElementById('upload-area').classList.remove('drag');
  loadFiles(e.dataTransfer.files);
}

function loadFiles(files) {
  Array.from(files).forEach(file => {
    const reader = new FileReader();
    reader.onload = e => {
      const formData = new FormData();
      formData.append('file', new Blob([e.target.result]), file.name);
      fetch('/upload', { method: 'POST', body: formData })
        .then(r => r.json())
        .then(data => {
          if (data.error) { log('❌ ' + data.error); return; }
          data.fields.forEach((f, i) => {
            const color = COLORS[(fields.length + i) % COLORS.length];
            fields.push({ ...f, color });
          });
          sortFields();
          renderFieldList();
          renderFieldPolygons();
          updateButtons();
          saveSession();
          log(`✅ ${data.fields.length} Feld(er) aus ${file.name} geladen`);
        })
        .catch(err => log('❌ Upload-Fehler: ' + err));
    };
    reader.readAsArrayBuffer(file);
  });
}

// ---------------------------------------------------------------------------
// Hilfsfunktion: Feldparameter auslesen (feldspezifisch oder global)
// ---------------------------------------------------------------------------
function getFieldParam(f, key) {
  if (f.params && f.params[key] !== undefined && f.params[key] !== '') return f.params[key];
  const globalMap = {
    altitude: 'altitude', overlap_side: 'overlap-side', speed: 'speed',
    interval: 'interval', overshoot: 'overshoot',
    angle_mode: 'angle-mode', angle_val: 'angle-val',
    terrain_tol: 'terrain-tol',
  };
  return document.getElementById(globalMap[key])?.value ?? '';
}

// ---------------------------------------------------------------------------
// Feld-Drawer
// ---------------------------------------------------------------------------
let drawerFieldIdx = null;

function openDrawer(i) {
  drawerFieldIdx = i;
  const f = fields[i];

  // Höhenprofil anzeigen wenn Ergebnis vorhanden
  if (lastResults && lastResults.results) {
    const r = lastResults.results.find(res => res.name === f.name);
    if (r && r.elevation_profile && r.elevation_profile.length >= 2) {
      showElevProfile(r);
    } else {
      hideElevProfile();
    }
  } else {
    hideElevProfile();
  }
  const p = f.params || {};
  const sp = f.start_point;
  const angleMode = p.angle_mode || '';
  const isManual = angleMode === 'manual';
  const terrainOn = p.terrain_follow !== undefined ? p.terrain_follow : document.getElementById('terrain-follow').checked;

  document.getElementById('field-drawer-title').textContent = f.name;

  document.getElementById('field-drawer-body').innerHTML = `
    <label>Feldname</label>
    <input type="text" value="${f.name}" oninput="updateFieldName(${i}, this.value); document.getElementById('field-drawer-title').textContent=this.value;" onchange="fieldNameDone()">

    <label>Flughöhe (m)</label>
    <div class="range-row">
      <input type="range" min="30" max="150" value="${p.altitude || getFieldParam(f,'altitude')}" step="5"
        oninput="updateFieldParam(${i},'altitude',this.value); this.nextElementSibling.textContent=this.value+' m'">
      <span class="range-val">${p.altitude || getFieldParam(f,'altitude')} m</span>
    </div>

    <label>Geschwindigkeit (m/s)</label>
    <div class="range-row">
      <input type="range" min="2" max="15" value="${p.speed || getFieldParam(f,'speed')}" step="0.5"
        oninput="updateFieldParam(${i},'speed',this.value); this.nextElementSibling.textContent=parseFloat(this.value).toFixed(1)+' m/s'">
      <span class="range-val">${parseFloat(p.speed || getFieldParam(f,'speed')).toFixed(1)} m/s</span>
    </div>

    <label>Seitenüberlappung (%)</label>
    <div class="range-row">
      <input type="range" min="50" max="90" value="${p.overlap_side || getFieldParam(f,'overlap_side')}"
        oninput="updateFieldParam(${i},'overlap_side',this.value); this.nextElementSibling.textContent=this.value+'%'">
      <span class="range-val">${p.overlap_side || getFieldParam(f,'overlap_side')}%</span>
    </div>

    <label>Kamera-Intervall (s)</label>
    <div class="range-row">
      <input type="range" min="1" max="5" value="${p.interval || getFieldParam(f,'interval')}" step="0.5"
        oninput="updateFieldParam(${i},'interval',this.value); this.nextElementSibling.textContent=parseFloat(this.value).toFixed(1)+'s'+(this.value<1.5?' ⚠':'')">
      <span class="range-val">${parseFloat(p.interval || getFieldParam(f,'interval')).toFixed(1)}s</span>
    </div>

    <label>Overshoot (m)</label>
    <div class="range-row">
      <input type="range" min="0" max="40" value="${p.overshoot || getFieldParam(f,'overshoot')}"
        oninput="updateFieldParam(${i},'overshoot',this.value); this.nextElementSibling.textContent=this.value+'m'">
      <span class="range-val">${p.overshoot || getFieldParam(f,'overshoot')}m</span>
    </div>

    <label>Streifenwinkel</label>
    <select onchange="updateFieldParam(${i},'angle_mode',this.value); document.getElementById('drawer-angle-manual').style.display=this.value==='manual'?'block':'none'">
      <option value=""       ${ !angleMode          ? 'selected':''}>Standard (global)</option>
      <option value="best"   ${ angleMode==='best'   ? 'selected':''}>Kürzeste Strecke</option>
      <option value="auto"   ${ angleMode==='auto' || angleMode==='nullspur' ? 'selected':''}>Nullspur aus KML</option>
      <option value="longest"${ angleMode==='longest'? 'selected':''}>Längste Kante</option>
      <option value="manual" ${ angleMode==='manual' ? 'selected':''}>Manuell</option>
    </select>
    ${(() => {
      const eff = angleMode || document.getElementById('angle-mode').value;
      if (eff !== 'auto' && eff !== 'nullspur') return '';
      return f.nullspur_angle == null
        ? '<div style="font-size:0.76em;color:#ffaa00;margin-top:3px;">⚠ Dieses Feld hat keine Nullspur – es wird die Strecken-optimierte Richtung verwendet. Mit „Grenze ersetzen“ die KML neu laden, um die Nullspur zu übernehmen.</div>'
        : `<div style="font-size:0.76em;color:#888;margin-top:3px;">Nullspur: ${(+f.nullspur_angle).toFixed(1)}°</div>`;
    })()}
    <div id="drawer-angle-manual" style="display:${isManual?'block':'none'};margin-top:4px;">
      <input type="number" min="0" max="179" value="${p.angle_val || '90'}" placeholder="0–179°"
        oninput="updateFieldParam(${i},'angle_val',this.value)">
      <div style="font-size:0.78em;color:#aaa;margin-top:2px;">0°=N↔S · 90°=O↔W</div>
    </div>

    <label>Geländefolge</label>
    <div style="display:flex;align-items:center;gap:10px;">
      <label class="toggle-switch">
        <input type="checkbox" id="drawer-terrain-${i}" ${terrainOn ? 'checked' : ''}
          onchange="updateFieldParam(${i},'terrain_follow',this.checked); this.parentElement.nextElementSibling.textContent=this.checked?'An – WP-Höhe = Gelände + AGL':'Aus – konstant';">
        <span class="toggle-slider"></span>
      </label>
      <span style="font-size:0.82em;color:#aaa;">${terrainOn ? 'An – WP-Höhe = Gelände + AGL' : 'Aus – konstant'}</span>
    </div>
    <div style="font-size:0.76em;color:#666;margin-top:2px;">DGM1 M-V (1 m), außerhalb EUDEM 25 m · MSL (p3=1)</div>

    <label>Geländetoleranz (Zwischenpunkte)</label>
    <div class="range-row">
      <input type="range" min="2" max="15" step="1" value="${p.terrain_tol || getFieldParam(f,'terrain_tol')}"
        oninput="updateFieldParam(${i},'terrain_tol',this.value); this.nextElementSibling.textContent=this.value+'%'">
      <span class="range-val">${p.terrain_tol || getFieldParam(f,'terrain_tol')}%</span>
    </div>


    <label>Startpunkt</label>
    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
      <button class="btn btn-secondary" style="flex:1;font-size:0.85em;padding:6px 8px;" onclick="pickStartForField(${i})">
        📍 ${sp ? 'Neu setzen' : 'Auf Karte klicken'}
      </button>
      ${sp ? `<span style="font-size:0.8em;color:#00ff88;width:100%;">${sp.lat.toFixed(5)}, ${sp.lon.toFixed(5)}</span>
              <button class="btn btn-secondary" style="font-size:0.82em;padding:4px 8px;color:#ff4455;" onclick="clearStartForField(${i},event)">✕ entfernen</button>` : ''}
    </div>
    <div style="font-size:0.76em;color:#888;margin-top:3px;">💡 Startpunkt an der <b>kurzen Seite</b> setzen – die Drohne fliegt immer zum nächsten Streifenende</div>

    ${fieldResultHtml(i)}

  `;

  document.getElementById('field-drawer-footer').innerHTML = `
      <button class="btn btn-primary" onclick="zoomToField(${i})">🔍 Zoom auf Feld</button>
      <input type="file" id="replace-boundary-${i}" accept=".kml,.shp" style="display:none"
        onchange="replaceBoundary(${i}, this.files); this.value=''">
      <button class="btn btn-secondary" onclick="document.getElementById('replace-boundary-${i}').click()">🗺 Grenze ersetzen (KML/SHP)</button>
      <button class="btn btn-secondary" onclick="downloadFieldMission(${i})" ${!lastResults?'disabled':''}>⬇ .mission herunterladen</button>
      <button class="btn btn-secondary" style="color:#aaa;" onclick="resetFieldParams(${i}); openDrawer(${i})">↺ Standard wiederherstellen</button>
  `;

  document.getElementById('field-drawer').classList.add('open');
  filterLayersForField(i);
  updateButtons();
  map.invalidateSize();
}

function closeDrawer() {
  document.getElementById('field-drawer').classList.remove('open');
  document.getElementById('field-drawer-footer').innerHTML = '';
  drawerFieldIdx = null;
  updateButtons();
  map.invalidateSize();
  filterLayersForField(null);
  hideElevProfile();
}

function filterLayersForField(idx) {
  // Feldpolygone: nur das gewählte Feld zeigen (oder alle)
  fieldLayer.clearLayers();
  fields.forEach((f, i) => {
    if (idx !== null && i !== idx) return;
    const latlngs = f.coords.map(c => [c[1], c[0]]);
    const poly = L.polygon(latlngs, {
      color: f.color, weight: 2, fillOpacity: 0.15, interactive: true
    });
    poly.on('click', (e) => {
      L.DomEvent.stopPropagation(e);
      if (pickingStartForField !== null) return;
      openDrawer(i); switchTab('felder'); zoomToField(i);
    });
    poly.on('mouseover', () => poly.setStyle({ fillOpacity: 0.35, weight: 3 }));
    poly.on('mouseout',  () => poly.setStyle({ fillOpacity: 0.15, weight: 2 }));
    poly.addTo(fieldLayer);
  });

  // Wayline/WPs/Coverage: nur das gewählte Feld zeigen (oder alle)
  if (lastResults && lastResults.results) {
    routeLayer.clearLayers();
    wpLayer.clearLayers();
    coverageLayer.clearLayers();
    const toShow = idx !== null
      ? lastResults.results.filter(r => r.name === fields[idx]?.name)
      : lastResults.results;
    renderRoutes(toShow);
  }
}

function fieldResultHtml(i) {
  if (!lastResults || !lastResults.results) return '';
  const fieldName = fields[i] ? fields[i].name : '';
  const r = lastResults.results.find(res => res.name === fieldName);
  if (!r) return `<div style="border-top:1px solid #0f3460;margin-top:12px;padding-top:10px;font-size:0.82em;color:#aaa;">Noch keine Mission berechnet.</div>`;
  return `
    <div style="border-top:1px solid #0f3460;margin-top:12px;padding-top:10px;">
      <div style="font-size:0.85em;color:#e94560;font-weight:bold;margin-bottom:8px;">📊 Ergebnis</div>
      <div style="font-size:0.85em;line-height:2;display:grid;grid-template-columns:1fr auto;gap:0 8px;">
        <span style="color:#aaa;">Fläche</span>       <span style="color:#00ff88;font-weight:bold;">${r.area_ha} ha</span>
        <span style="color:#aaa;">Streifen</span>      <span style="color:#00ff88;font-weight:bold;">${r.num_strips}</span>
        <span style="color:#aaa;">Wegpunkte</span>     <span style="color:#00ff88;font-weight:bold;">${r.num_waypoints}</span>
        <span style="color:#aaa;">Strecke</span>       <span style="color:#00ff88;font-weight:bold;">${r.total_dist_m} m</span>
        <span style="color:#aaa;">Flugzeit</span>      <span style="color:#00ff88;font-weight:bold;">~${r.flight_time_min} min</span>
        <span style="color:#aaa;">Fotos (est.)</span>  <span style="color:#00ff88;font-weight:bold;">~${r.estimated_photos}</span>
        <span style="color:#aaa;">GSD</span>           <span style="color:#00ff88;font-weight:bold;">${r.gsd_cm} cm/px</span>
        <span style="color:#aaa;">Überlappung</span>   <span style="color:#00ff88;font-weight:bold;">${r.overlap_front_eff_pct}% / ${r.overlap_side_pct}%</span>
      </div>
    </div>`;
}

// ---------------------------------------------------------------------------
// Feldliste + Polygone
// ---------------------------------------------------------------------------
function renderFieldList() {
  const list = document.getElementById('field-list');
  list.innerHTML = '';

  fields.forEach((f, i) => {
    const area = polygonAreaHa(f.coords);
    const sp = f.start_point;
    const hasParams = f.params && Object.keys(f.params).length > 0;

    const wrapper = document.createElement('div');
    wrapper.style.cssText = 'margin-bottom:4px;';

    const head = document.createElement('div');
    head.className = 'field-item';
    head.style.borderLeftColor = f.color;
    head.style.cursor = 'pointer';
    head.innerHTML = `
      <div style="flex:1;min-width:0;" onclick="openDrawer(${i}); zoomToField(${i})">
        <div class="fi-name">${f.name}${hasParams ? ' <span style="color:#ffaa00;font-size:0.8em;">✦</span>' : ''}</div>
        <div class="fi-info">${area.toFixed(1)} ha${sp ? ' · 📍' : ''}</div>
      </div>
      <span class="fi-edit" title="Grenzen bearbeiten" onclick="editField(${i},event)">✏️</span>
      <span class="fi-del"  title="Feld entfernen"     onclick="removeField(${i},event)">✕</span>`;

    wrapper.appendChild(head);
    list.appendChild(wrapper);
  });

  document.getElementById('field-list-card').style.display = fields.length ? 'block' : 'none';

  // Offenen Drawer aktualisieren
  if (drawerFieldIdx !== null && drawerFieldIdx < fields.length) {
    openDrawer(drawerFieldIdx);
  }
}

function sortFields() {
  // Alphabetisch sortieren; Index des offenen Drawers bleibt am selben Feld
  const cur = drawerFieldIdx !== null ? fields[drawerFieldIdx] : null;
  const before = fields.slice();
  fields.sort((a, b) => a.name.localeCompare(b.name, 'de'));
  if (cur) drawerFieldIdx = fields.indexOf(cur);
  const changed = fields.some((f, k) => f !== before[k]);
  // Drawer-Handler enthalten den Index -> bei geänderter Reihenfolge neu aufbauen
  if (changed && drawerFieldIdx !== null) openDrawer(drawerFieldIdx);
  return changed;
}

function updateFieldName(i, val) {
  fields[i].name = val;
  saveSession();
}

function fieldNameDone() {
  if (!sortFields()) return;
  renderFieldList();
  saveSession();
}

function updateFieldParam(i, key, val) {
  if (!fields[i].params) fields[i].params = {};
  fields[i].params[key] = val;
  saveSession();
}

function resetFieldParams(i) {
  fields[i].params = {};
  renderFieldList();
  // Panel wieder aufklappen
  const detail = document.getElementById(`field-detail-${i}`);
  const toggle = document.getElementById(`fi-toggle-${i}`);
  if (detail) { detail.classList.add('open'); toggle.textContent = '▼'; toggle.classList.add('open'); }
  saveSession();
}

function removeField(i, e) {
  e.stopPropagation();
  fields.splice(i, 1);
  // Drawer schließen wenn das gelöschte Feld offen war
  if (drawerFieldIdx === i) {
    closeDrawer();
  } else if (drawerFieldIdx !== null && drawerFieldIdx > i) {
    // Index anpassen wenn ein Feld davor gelöscht wurde
    drawerFieldIdx--;
  }
  // Wayline/Coverage/WPs der gelöschten Mission entfernen
  routeLayer.clearLayers();
  wpLayer.clearLayers();
  coverageLayer.clearLayers();
  startLayer.clearLayers();
  // Verbleibende Ergebnisse neu zeichnen
  if (lastResults && lastResults.results) {
    const remaining = lastResults.results.filter(r => fields.some(f => f.name === r.name));
    if (remaining.length > 0) {
      renderRoutes(remaining);
      renderStats(remaining);
    } else {
      lastResults = null;
      document.getElementById('stats-box').innerHTML = '';
      document.getElementById('download-card').style.display = 'none';
    }
  }
  renderFieldList();
  renderFieldPolygons();
  updateButtons();
  saveSession(true);  // sofort speichern, kein Debounce
}

// ---------------------------------------------------------------------------
// Feldgrenzen nachträglich bearbeiten – eigene Implementierung
// Verschieben: Punkt draggen
// Hinzufügen:  Klick auf Kante zwischen zwei Punkten
// Löschen:     Rechtsklick auf Punkt
// ---------------------------------------------------------------------------
let editingFieldIdx = null;
let editPts = [];        // [{lat,lng}] – aktuelle Punkte während Edit
let editMarkers = [];    // Leaflet-Marker für jeden Punkt
let editPolyline = null; // oranges Polygon während Edit
let editPolylineHit = null; // unsichtbare dicke Linie für Klick-Erkennung
const editLayer = new L.FeatureGroup().addTo(map);

function editField(i, e) {
  e.stopPropagation();
  if (editingFieldIdx !== null) finishEdit(false);

  editingFieldIdx = i;
  const f = fields[i];

  // Koordinaten ohne schließenden Doppelpunkt
  let pts = f.coords.map(c => ({ lat: c[1], lng: c[0] }));
  if (pts.length > 1) {
    const first = pts[0], last = pts[pts.length - 1];
    if (first.lat === last.lat && first.lng === last.lng) pts.pop();
  }
  editPts = pts;

  fieldLayer.clearLayers();
  editLayer.clearLayers();
  editMarkers = [];

  renderEditPolygon();
  renderEditMarkers();

  map.fitBounds(editPolyline.getBounds().pad(0.05));
  showEditBanner(i);
  log(`✏️ "${f.name}" bearbeiten – Ziehen: verschieben · Klick auf Kante: Punkt hinzufügen · Rechtsklick: löschen`);
}

function renderEditPolygon() {
  if (editPolyline) editLayer.removeLayer(editPolyline);
  if (editPolylineHit) editLayer.removeLayer(editPolylineHit);

  const latlngs = [...editPts.map(p => [p.lat, p.lng]), [editPts[0].lat, editPts[0].lng]];

  // Unsichtbare dicke Linie für einfacheres Klicken (20px Klickbereich)
  editPolylineHit = L.polyline(latlngs, {
    color: 'transparent',
    weight: 20,
    opacity: 0,
    bubblingMouseEvents: false,
  });
  editLayer.addLayer(editPolylineHit);

  // Sichtbare dünne Linie
  editPolyline = L.polyline(latlngs, { color: '#ffaa00', weight: 2.5, opacity: 0.9 });
  editLayer.addLayer(editPolyline);

  // Klick auf Kante → neuen Punkt einfügen (auf beiden Linien)
  function onEdgeClick(ev) {
    L.DomEvent.stopPropagation(ev);
    const click = ev.latlng;
    let bestIdx = 0, bestDist = Infinity;
    for (let j = 0; j < editPts.length; j++) {
      const a = editPts[j];
      const b = editPts[(j + 1) % editPts.length];
      const d = distToSegment(click, a, b);
      if (d < bestDist) { bestDist = d; bestIdx = j; }
    }
    editPts.splice(bestIdx + 1, 0, { lat: click.lat, lng: click.lng });
    editLayer.clearLayers();
    editMarkers = [];
    renderEditPolygon();
    renderEditMarkers();
  }
  editPolyline.on('click', onEdgeClick);
  editPolylineHit.on('click', onEdgeClick);
}

function renderEditMarkers() {
  editMarkers.forEach(m => editLayer.removeLayer(m));
  editMarkers = [];

  editPts.forEach((pt, idx) => {
    const marker = L.circleMarker([pt.lat, pt.lng], {
      radius: 7,
      color: '#fff',
      weight: 2,
      fillColor: '#ffaa00',
      fillOpacity: 1,
      bubblingMouseEvents: false,
    });
    marker.addTo(editLayer);
    marker._editIdx = idx;  // Index am Marker speichern

    // Verschieben per Drag
    marker.on('mousedown', function(ev) {
      L.DomEvent.stopPropagation(ev);
      const myIdx = marker._editIdx;
      map.dragging.disable();

      function onDrag(e) {
        editPts[myIdx] = { lat: e.latlng.lat, lng: e.latlng.lng };
        marker.setLatLng(e.latlng);
        const latlngs = [...editPts.map(p => [p.lat, p.lng]), [editPts[0].lat, editPts[0].lng]];
        editPolyline.setLatLngs(latlngs);
      }
      function onDrop() {
        map.dragging.enable();
        map.off('mousemove', onDrag);
        map.off('mouseup',   onDrop);
      }
      map.on('mousemove', onDrag);
      map.on('mouseup',   onDrop);
    });

    // Rechtsklick → Punkt löschen
    marker.on('contextmenu', function(ev) {
      L.DomEvent.stopPropagation(ev);
      const myIdx = marker._editIdx;
      if (editPts.length <= 3) { log('⚠️ Mindestens 3 Punkte nötig'); return; }
      editPts.splice(myIdx, 1);
      editLayer.clearLayers();
      editMarkers = [];
      renderEditPolygon();
      renderEditMarkers();
    });

    editMarkers.push(marker);
  });
}

// Hilfsfunktion: Abstand Punkt → Liniensegment (in Grad, für Klick-Erkennung)
function distToSegment(p, a, b) {
  const dx = b.lng - a.lng, dy = b.lat - a.lat;
  if (dx === 0 && dy === 0) return Math.hypot(p.lng - a.lng, p.lat - a.lat);
  const t = Math.max(0, Math.min(1, ((p.lng - a.lng) * dx + (p.lat - a.lat) * dy) / (dx*dx + dy*dy)));
  return Math.hypot(p.lng - a.lng - t*dx, p.lat - a.lat - t*dy);
}

function showEditBanner(i) {
  let banner = document.getElementById('edit-banner');
  if (!banner) {
    banner = document.createElement('div');
    banner.id = 'edit-banner';
    banner.style.cssText = `
      position:absolute; bottom:20px; left:50%; transform:translateX(-50%);
      background:rgba(255,170,0,0.95); color:#000; padding:10px 20px;
      border-radius:24px; font-size:0.85em; font-weight:bold;
      z-index:1000; display:flex; gap:12px; align-items:center;
      box-shadow:0 2px 12px rgba(0,0,0,0.4); white-space:nowrap;
    `;
    document.querySelector('#map').parentElement.appendChild(banner);
  }
  banner.innerHTML = `
    ✏️ <span>Ziehen=verschieben &nbsp;·&nbsp; Kante klicken=hinzufügen &nbsp;·&nbsp; Rechtsklick=löschen</span>
    <button onclick="finishEdit(true)"  style="background:#00cc44;border:none;color:white;padding:5px 14px;border-radius:12px;cursor:pointer;font-weight:bold;">✅ Fertig</button>
    <button onclick="finishEdit(false)" style="background:#e94560;border:none;color:white;padding:5px 14px;border-radius:12px;cursor:pointer;font-weight:bold;">✕ Abbrechen</button>
  `;
  banner.style.display = 'flex';
}

function finishEdit(save) {
  const banner = document.getElementById('edit-banner');
  if (banner) banner.style.display = 'none';
  map.dragging.enable();

  if (save && editingFieldIdx !== null) {
    let coords = editPts.map(p => [p.lng, p.lat]);
    coords.push(coords[0]);  // Polygon schließen
    fields[editingFieldIdx].coords = coords;
    log(`✅ Feldgrenze "${fields[editingFieldIdx].name}" gespeichert (${editPts.length} Punkte)`);
    renderFieldList();
    renderFieldPolygons();
    saveSession();
    if (fields.length > 0) calculate();
  } else {
    renderFieldPolygons();
    log('✕ Bearbeitung abgebrochen');
  }

  editLayer.clearLayers();
  editMarkers = [];
  editPts = [];
  editingFieldIdx = null;
}

function renderFieldPolygons() {
  filterLayersForField(drawerFieldIdx);
  if (drawerFieldIdx === null && fields.length > 0) {
    const allCoords = fields.flatMap(f => f.coords.map(c => [c[1], c[0]]));
    map.fitBounds(L.latLngBounds(allCoords).pad(0.05));
  }
}

function replaceBoundary(i, fileList) {
  const file = fileList && fileList[0];
  const f = fields[i];
  if (!file || !f) return;
  const formData = new FormData();
  formData.append('file', file, file.name);
  fetch('/upload', { method: 'POST', body: formData })
    .then(r => r.json())
    .then(data => {
      if (data.error) { log('❌ ' + data.error); return; }
      if (!data.fields || data.fields.length === 0) { log('❌ Keine Grenze in der Datei gefunden'); return; }
      // Bei mehreren Polygonen das gleichnamige nehmen, sonst das erste
      const nf = data.fields.find(x => x.name === f.name) || data.fields[0];
      if (data.fields.length > 1) log(`⚠ ${data.fields.length} Flächen in der Datei – verwendet: "${nf.name}"`);
      const oldHa = polygonAreaHa(f.coords);
      // Nur Geometrie tauschen – Name, Parameter, Startpunkt und Farbe bleiben
      f.coords = nf.coords;
      // Nullspur nur überschreiben, wenn die neue Datei eine enthält
      if (nf.nullspur_angle != null) f.nullspur_angle = nf.nullspur_angle;
      // Altes Ergebnis ist ungültig
      if (lastResults && lastResults.results) {
        lastResults.results = lastResults.results.filter(r => r.name !== f.name);
        if (lastResults.results.length === 0) {
          lastResults = null;
          document.getElementById('stats-box').innerHTML = '';
          document.getElementById('download-card').style.display = 'none';
        }
      }
      // Startpunkt prüfen: weit von der neuen Grenze entfernt?
      let sp = '';
      if (f.start_point) {
        const m_lat = 111320, m_lon = 111320 * Math.cos(f.start_point.lat * Math.PI / 180);
        const dmin = Math.min(...f.coords.map(c => Math.hypot((c[0]-f.start_point.lon)*m_lon, (c[1]-f.start_point.lat)*m_lat)));
        if (dmin > 300) sp = ` ⚠ Startpunkt ist ${Math.round(dmin)} m von der neuen Grenze entfernt – prüfen`;
      }
      filterLayersForField(drawerFieldIdx);
      renderFieldList();
      openDrawer(i);
      zoomToField(i);
      saveSession(true);
      log(`🗺 Grenze von "${f.name}" ersetzt (${oldHa.toFixed(1)} → ${polygonAreaHa(f.coords).toFixed(1)} ha), Parameter und Startpunkt bleiben – bitte neu berechnen.${sp}`);
    })
    .catch(err => log('❌ Upload-Fehler: ' + err));
}

function zoomToField(i) {
  const latlngs = fields[i].coords.map(c => [c[1], c[0]]);
  map.fitBounds(L.latLngBounds(latlngs).pad(0.05));
}

function polygonAreaHa(coords) {
  if (coords.length < 3) return 0;
  const lat0 = coords[0][1], lon0 = coords[0][0];
  const mLon = 111320 * Math.cos(lat0 * Math.PI / 180);
  const pts = coords.map(c => [(c[0]-lon0)*mLon, (c[1]-lat0)*111320]);
  let area = 0;
  for (let i = 0; i < pts.length; i++) {
    const j = (i+1) % pts.length;
    area += pts[i][0]*pts[j][1] - pts[j][0]*pts[i][1];
  }
  return Math.abs(area) / 2 / 10000;
}

// ---------------------------------------------------------------------------
// Startpunkt pro Feld setzen
// ---------------------------------------------------------------------------
const startIcon = L.divIcon({
  html: '<div style="background:#e94560;width:14px;height:14px;border-radius:50%;border:3px solid white;box-shadow:0 0 6px rgba(0,0,0,0.5)"></div>',
  iconSize: [14,14], iconAnchor: [7,7]
});

function pickStartForField(fieldIdx) {
  pickingStartForField = fieldIdx;
  document.getElementById('start-hint').style.display = 'block';
  document.getElementById('start-hint').textContent = `📍 Klicke auf die Karte für "${fields[fieldIdx].name}"…`;
  map.getContainer().style.cursor = 'crosshair';
}

function clearStartForField(fieldIdx, e) {
  e.stopPropagation();
  fields[fieldIdx].start_point = null;
  startLayer.clearLayers();
  // Alle verbleibenden Startpunkte neu zeichnen
  fields.forEach((f, i) => {
    if (f.start_point) {
      L.marker([f.start_point.lat, f.start_point.lon], { icon: startIcon })
        .bindPopup(`🏠 Startpunkt: ${f.name}`)
        .addTo(startLayer);
    }
  });
  renderFieldList();
  if (fields.length > 0) { saveSession(); calculate(); }
}

map.on('click', e => {
  if (pickingStartForField === null) return;
  // Nicht auslösen wenn Leaflet.draw oder Edit aktiv
  if (activeDrawer || editingFieldIdx !== null) return;
  const fieldIdx = pickingStartForField;
  pickingStartForField = null;
  document.getElementById('start-hint').style.display = 'none';
  map.getContainer().style.cursor = '';

  fields[fieldIdx].start_point = { lat: e.latlng.lat, lon: e.latlng.lng };

  startLayer.clearLayers();
  fields.forEach((f, i) => {
    if (f.start_point) {
      L.marker([f.start_point.lat, f.start_point.lon], { icon: startIcon })
        .bindPopup(`🏠 Startpunkt: ${f.name}`)
        .addTo(startLayer);
    }
  });

  renderFieldList();
  log(`📍 Startpunkt für "${fields[fieldIdx].name}": ${e.latlng.lat.toFixed(5)}, ${e.latlng.lng.toFixed(5)}`);

  if (fields.length > 0) {
    saveSession();
    log('🔄 Berechne Mission neu mit Startpunkt...');
    calculate();
  }
});

// ---------------------------------------------------------------------------
// Mission berechnen
// ---------------------------------------------------------------------------
function calculate() {
  if (fields.length === 0) { log('❌ Keine Felder geladen'); return; }

  // Wenn Drawer offen: nur das aktive Feld berechnen
  const targetFields = drawerFieldIdx !== null ? [fields[drawerFieldIdx]] : fields;
  const targetIndices = drawerFieldIdx !== null ? [drawerFieldIdx] : fields.map((_, i) => i);

  log(`⏳ Berechne ${targetFields.length === 1 ? '"' + targetFields[0].name + '"' : targetFields.length + ' Missionen'}...`);
  const btn = document.getElementById('btn-calc');
  btn.disabled = true;
  btn.textContent = '⏳ Berechne...';

  // Felder mit aufgelösten Parametern (feldspezifisch überschreibt global)
  const globalP = getParams();
  const fieldsWithParams = targetFields.map(f => {
    const p = f.params || {};
    return {
      ...f,
      _resolved: {
        altitude_m:          parseFloat(p.altitude    || globalP.altitude_m),
        speed_ms:            parseFloat(p.speed       || globalP.speed_ms),
        overlap_side:        parseFloat(p.overlap_side ? p.overlap_side/100 : globalP.overlap_side),
        capture_interval_s:  parseFloat(p.interval    || globalP.capture_interval_s),
        overshoot_m:         parseFloat(p.overshoot   || globalP.overshoot_m),
        angle_mode:          p.angle_mode || globalP.angle_mode,
        angle_manual:        (90 - parseFloat(p.angle_val || (p.angle_mode === 'manual' ? 90 : (document.getElementById('angle-val').value||90))) + 360) % 180,
        terrain_follow:      p.terrain_follow !== undefined ? p.terrain_follow : globalP.terrain_follow,
        terrain_tol_pct:     parseFloat(p.terrain_tol || globalP.terrain_tol_pct),
      }
    };
  });

  const payload = { fields: fieldsWithParams, params: globalP };
  fetch('/calculate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  })
  .then(r => r.json())
  .then(data => {
    btn.disabled = false;
    updateButtons();
    if (data.error) { log('❌ ' + data.error); return; }

    // Ergebnisse zusammenführen (Einzel-Berechnung überschreibt altes Ergebnis des Feldes)
    if (drawerFieldIdx !== null && lastResults && lastResults.results) {
      const merged = lastResults.results.filter(r => r.name !== targetFields[0].name);
      lastResults = { results: [...merged, ...data.results] };
    } else {
      lastResults = data;
    }
    renderRoutes(drawerFieldIdx !== null ? data.results : lastResults.results);
    renderStats(data.results);
    document.getElementById('download-card').style.display = 'block';
    // Höhenprofil aktualisieren
    if (drawerFieldIdx !== null) {
      const r = data.results.find(res => res.name === fields[drawerFieldIdx]?.name);
      if (r && r.elevation_profile && r.elevation_profile.length >= 2) showElevProfile(r);
    }
    // Offenen Drawer aktualisieren damit Ergebnis sofort sichtbar
    if (drawerFieldIdx !== null) openDrawer(drawerFieldIdx);
    saveSession();
    log(`✅ ${data.results.length} Mission(en) berechnet`);
  })
  .catch(err => {
    btn.disabled = false;
    btn.textContent = '🚀 Mission berechnen';
    log('❌ Fehler: ' + err);
  });
}

// ---------------------------------------------------------------------------
// Höhenprofil-Panel
// ---------------------------------------------------------------------------
let elevPanelOpen = false;
let elevPanelData = null;  // { profile, name, terrain }

function toggleElevPanel() {
  const body = document.getElementById('elev-panel-body');
  const chev = document.getElementById('elev-panel-chevron');
  elevPanelOpen = !elevPanelOpen;
  body.style.display = elevPanelOpen ? 'block' : 'none';
  chev.textContent = elevPanelOpen ? '▼' : '▲';
}

function showElevProfile(result) {
  const ep = result.elevation_profile || [];
  const panel = document.getElementById('elev-panel');
  if (!ep || ep.length < 2) { panel.style.display = 'none'; return; }

  elevPanelData = ep;
  panel.style.display = 'block';
  elevPanelOpen = true;
  document.getElementById('elev-panel-body').style.display = 'block';
  document.getElementById('elev-panel-chevron').textContent = '▼';
  document.getElementById('elev-panel-title').textContent =
    `📈 Höhenprofil – ${result.name}  ${result.terrain_follow ? '(Geländefolge MSL · ' + (result.elev_source || 'EUDEM') + ')' : '(konstant)'}`;

  renderElevSvg(ep, result.terrain_follow);
  const mv = (result.elev_source || '').includes('M-V');
  document.getElementById('elev-attrib').textContent =
    result.terrain_follow ? (mv ? '© GeoBasis-DE/M-V (DGM1, CC BY 4.0)' : 'Höhendaten: EUDEM 25 m (Copernicus)') : '';
}

function hideElevProfile() {
  document.getElementById('elev-panel').style.display = 'none';
}

function renderElevSvg(ep, terrain) {
  const svg = document.getElementById('elev-svg');
  const W = 1200, H = 230, PL = 62, PR = 16, PT = 30, PB = 30;
  const col = terrain ? '#e94560' : '#3a7bd5';

  const dMax = ep[ep.length-1].d || 1;
  let altMin = Math.min(...ep.map(p => p.alt));
  let altMax = Math.max(...ep.map(p => p.alt));
  const pad = Math.max(2, (altMax - altMin) * 0.12);
  const lo = altMin - pad, hi = altMax + pad;
  const range = (hi - lo) || 1;

  const sx = d   => PL + (d / dMax) * (W - PL - PR);
  const sy = alt => PT + (1 - (alt - lo) / range) * (H - PT - PB);
  const base = H - PB;

  // Gitter + Y-Achse (5 Stufen)
  let grid = '';
  for (let i = 0; i <= 4; i++) {
    const alt = lo + (range / 4) * i;
    const y = sy(alt);
    grid += `<line x1="${PL}" y1="${y.toFixed(1)}" x2="${W-PR}" y2="${y.toFixed(1)}" stroke="#1a2a3a" stroke-width="1"/>`;
    grid += `<text x="${PL-8}" y="${(y+5).toFixed(1)}" font-size="14" fill="#9ab" text-anchor="end">${alt.toFixed(0)} m</text>`;
  }
  // X-Achse
  for (let i = 0; i <= 6; i++) {
    const d = (dMax / 6) * i;
    const x = sx(d);
    grid += `<line x1="${x.toFixed(1)}" y1="${PT}" x2="${x.toFixed(1)}" y2="${base}" stroke="#1a2a3a" stroke-width="1"/>`;
    grid += `<text x="${x.toFixed(1)}" y="${H-8}" font-size="14" fill="#9ab" text-anchor="middle">${(d/1000).toFixed(1)} km</text>`;
  }

  let poly = `${sx(ep[0].d).toFixed(1)},${base} `;
  ep.forEach(p => { poly += `${sx(p.d).toFixed(1)},${sy(p.alt).toFixed(1)} `; });
  poly += `${sx(ep[ep.length-1].d).toFixed(1)},${base}`;
  const pts = ep.map(p => `${sx(p.d).toFixed(1)},${sy(p.alt).toFixed(1)}`).join(' ');

  // Wegpunkte: Punkt + Nummer + Höhe; Beschriftung abwechselnd oben/unten bei engem Abstand
  let marks = '';
  let lastX = -999, lastSide = 1;
  ep.forEach((p, i) => {
    const x = sx(p.d), y = sy(p.alt);
    let side = 1;  // 1 = oben, -1 = unten
    if (x - lastX < 26) side = -lastSide;
    lastX = x; lastSide = side;
    const ty = side === 1 ? y - 10 : y + 20;
    const no = p.no || (i + 1);
    marks += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4" fill="#fff" stroke="${col}" stroke-width="2"/>`;
    marks += `<text x="${x.toFixed(1)}" y="${ty.toFixed(1)}" font-size="13" font-weight="bold" fill="#ffd166" text-anchor="middle">${no}</text>`;
  });

  svg.innerHTML = `
    <defs>
      <linearGradient id="eg2" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="${col}" stop-opacity="0.45"/>
        <stop offset="100%" stop-color="${col}" stop-opacity="0.05"/>
      </linearGradient>
    </defs>
    ${grid}
    <polygon points="${poly}" fill="url(#eg2)"/>
    <polyline points="${pts}" fill="none" stroke="${col}" stroke-width="2.5"/>
    ${marks}
    <text x="${PL}" y="18" font-size="14" fill="#9ab">Min ${altMin.toFixed(0)} m · Max ${altMax.toFixed(0)} m · Δ ${(altMax-altMin).toFixed(0)} m · ${ep.length} Wegpunkte · ${(dMax/1000).toFixed(2)} km</text>`;
}

function wpPopup(r, j, ll) {
  const w = (r.waypoints || [])[j] || {};
  let h = `<b>${r.name}</b><br>WP${j + 1}<br>${ll[0].toFixed(6)}, ${ll[1].toFixed(6)}`;
  if (w.alt !== undefined && w.alt !== null) {
    const abs = w.action === 'WAYPOINT' && r.terrain_follow;
    if (w.action === 'RTH') {
      h += `<br>Höhe: ${w.alt} m (RTH)`;
    } else if (abs) {
      h += `<br>Höhe: <b>${w.alt} m MSL</b>`;
      if (r.altitude_m) h += `<br>Gelände ≈ ${(w.alt - r.altitude_m).toFixed(0)} m (${r.altitude_m} m AGL)`;
    } else {
      h += `<br>Höhe: <b>${w.alt} m</b> über Start`;
    }
  }
  return h;
}

function renderRoutes(results) {
  routeLayer.clearLayers();
  wpLayer.clearLayers();
  coverageLayer.clearLayers();

  // Kamera-Specs (Mapir Survey3W) – Bildbreite quer zur Flugrichtung
  const IMG_W_M = 139.1;  // Meter quer zur Flugrichtung (3024px-Seite, lange Seite parallel zur Flugrichtung)
  const half_w  = IMG_W_M / 2.0;

  // Hilfsfunktion: Meter-Offset von einem Lat/Lon-Punkt
  function offsetLatLon(lat, lon, dx_m, dy_m) {
    const m_lat = 111320.0;
    const m_lon = 111320.0 * Math.cos(lat * Math.PI / 180);
    return [lat + dy_m / m_lat, lon + dx_m / m_lon];
  }

  results.forEach((r, i) => {
    const color = fields[i] ? fields[i].color : COLORS[i % COLORS.length];
    const latlngs = r.waypoints.map(wp => [wp.lat, wp.lon]);

    // Kameraabdeckung als grüne Rechtecke – nur echte Mapping-Streifen
    const strips = r.strips || [];
    for (let j = 0; j < strips.length; j++) {
      const a = strips[j][0];
      const b = strips[j][1];

      // Flugrichtungsvektor
      const m_lat = 111320.0;
      const m_lon = 111320.0 * Math.cos(a.lat * Math.PI / 180);
      const dx_m = (b.lon - a.lon) * m_lon;
      const dy_m = (b.lat - a.lat) * m_lat;
      const dist = Math.sqrt(dx_m*dx_m + dy_m*dy_m);
      if (dist < 1) continue;

      // Einheitsvektoren
      const fly_x = dx_m / dist;
      const fly_y = dy_m / dist;
      // Querrichtung (90° zur Flugrichtung)
      const perp_x = -fly_y;
      const perp_y =  fly_x;

      // Kameraabdeckung: Bildbreite QUER + halbe Bildlänge LÄNGS (zeigt echte Bildabdeckung)
      const half_h = 92.7;  // halbe Bildlänge längs (185.4m / 2) @ 100m
      const a_ext = offsetLatLon(a.lat, a.lon, -fly_x * half_h, -fly_y * half_h);
      const b_ext = offsetLatLon(b.lat, b.lon,  fly_x * half_h,  fly_y * half_h);
      const c1 = offsetLatLon(a_ext[0], a_ext[1],  perp_x * half_w,  perp_y * half_w);
      const c2 = offsetLatLon(a_ext[0], a_ext[1], -perp_x * half_w, -perp_y * half_w);
      const c3 = offsetLatLon(b_ext[0], b_ext[1], -perp_x * half_w, -perp_y * half_w);
      const c4 = offsetLatLon(b_ext[0], b_ext[1],  perp_x * half_w,  perp_y * half_w);

      L.polygon([c1, c2, c3, c4], {
        color: '#00cc44',
        weight: 1,
        fillColor: '#00cc44',
        fillOpacity: 0.15,
        opacity: 0.6,
        interactive: false,
      }).bindPopup(`<b>${r.name}</b><br>Streifen ${j/2 + 1}<br>${dist.toFixed(0)}m`)
        .addTo(coverageLayer);
    }

    // Route blau
    L.polyline(latlngs, { color: '#2277ff', weight: 2, opacity: 0.9, interactive: false }).addTo(routeLayer);

    // Wegpunkte mit Nummern
    latlngs.forEach((ll, j) => {
      const wpNum = j + 1;
      const wpIcon = L.divIcon({
        html: `<div style="
          background:${color};
          color:white;
          font-size:9px;
          font-weight:bold;
          width:20px;height:20px;
          border-radius:50%;
          border:2px solid white;
          display:flex;align-items:center;justify-content:center;
          box-shadow:0 1px 3px rgba(0,0,0,0.5);
          white-space:nowrap;
        ">${wpNum}</div>`,
        iconSize: [20, 20],
        iconAnchor: [10, 10],
        className: ''
      });
      L.marker(ll, { icon: wpIcon })
        .bindPopup(wpPopup(r, j, ll))
        .addTo(wpLayer);
    });
  });
}

function renderStats(results) {
  const totalHa  = results.reduce((s,r) => s + r.area_ha, 0);
  const totalMin = results.reduce((s,r) => s + r.flight_time_min, 0);
  const totalPho = results.reduce((s,r) => s + r.estimated_photos, 0);

  let html = '';
  results.forEach(r => {
    html += `<div style="color:#e94560;font-weight:bold;margin-top:6px">${r.name}</div>`;
    html += row('Fläche',      r.area_ha + ' ha');
    html += row('Streifen',    r.num_strips);
    html += row('Wegpunkte',   r.num_waypoints);
    html += row('Strecke',     r.total_dist_m + ' m');
    html += row('Flugzeit',    '~' + r.flight_time_min + ' min');
    html += row('Fotos (est)', '~' + r.estimated_photos);
    html += row('GSD',         r.gsd_cm + ' cm/px');
    html += row('Überlap.',    r.overlap_front_eff_pct + '% / ' + r.overlap_side_pct + '%');
  });
  if (results.length > 1) {
    html += `<div style="border-top:1px solid #0f3460;margin-top:8px;padding-top:8px">`;
    html += row('∑ Fläche',    totalHa.toFixed(1) + ' ha');
    html += row('∑ Flugzeit',  '~' + totalMin.toFixed(0) + ' min');
    html += row('∑ Fotos',     '~' + totalPho);
    html += '</div>';
  }

  document.getElementById('stats-box').innerHTML = html;
}

function row(label, val) {
  return `<div class="stat-row"><span>${label}</span><span class="stat-val">${val}</span></div>`;
}

// ---------------------------------------------------------------------------
// Downloads
// ---------------------------------------------------------------------------
function downloadAll() {
  if (!lastResults || !lastResults.results || lastResults.results.length === 0) { log('❌ Erst Mission berechnen'); return; }
  const qs = lastResults.results.map(r => 'file=' + encodeURIComponent(r.mission_file)).join('&');
  fetch('/download_zip?' + qs)
    .then(res => { if (!res.ok) throw new Error('HTTP ' + res.status); return res.blob(); })
    .then(blob => {
      const d = new Date();
      const p = n => String(n).padStart(2, '0');
      const name = `Missionen_${d.getFullYear()}${p(d.getMonth()+1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}.zip`;
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = name;
      a.click();
      log(`⬇ ${name} (${lastResults.results.length} Missionen)`);
    })
    .catch(err => log('❌ ZIP-Download fehlgeschlagen: ' + err));
}

function downloadFieldMission(fieldIdx) {
  if (!lastResults || !lastResults.results) { log('❌ Erst Mission berechnen'); return; }
  // Passendes Ergebnis anhand Feldname finden
  const fieldName = fields[fieldIdx].name;
  const result = lastResults.results.find(r => r.name === fieldName);
  if (!result) { log(`❌ Keine Mission für "${fieldName}" – Mission berechnen`); return; }
  fetch('/download?file=' + encodeURIComponent(result.mission_file))
    .then(res => res.blob())
    .then(blob => {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = result.mission_file;
      a.click();
      log(`⬇ ${result.mission_file} heruntergeladen`);
    });
}

function downloadKML() {
  fetch('/download?file=UEBERSICHT_alle_felder.kml')
    .then(res => res.blob())
    .then(blob => {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'UEBERSICHT_alle_felder.kml';
      a.click();
    });
}
</script>
</body>
</html>
"""

# ---------------------------------------------------------------------------
# HTTP Handler
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        pass  # Kein Serverlog im Terminal

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path == "/" or parsed.path == "/index.html":
            body = HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)

        elif parsed.path.startswith("/static/"):
            fname = parsed.path[8:]  # /static/ entfernen
            fpath = Path(__file__).parent / "static" / fname
            if not fpath.exists():
                self.send_response(404); self.end_headers(); return
            mime = {
                ".css": "text/css", ".js": "application/javascript",
                ".png": "image/png",
            }.get(fpath.suffix, "application/octet-stream")
            body = fpath.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)

        elif parsed.path == "/download_zip":
            import zipfile, io
            params = urllib.parse.parse_qs(parsed.query)
            names = [Path(n).name for n in params.get("file", []) if n]
            buf = io.BytesIO()
            added = 0
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for n in dict.fromkeys(names):
                    fp = OUT_DIR / n
                    if fp.is_file() and fp.suffix in (".mission", ".kml", ".csv"):
                        zf.write(fp, arcname=n)
                        added += 1
            if added == 0:
                self.send_response(404)
                self.end_headers()
                return
            body = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", 'attachment; filename="Missionen.zip"')
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)

        elif parsed.path == "/download":
            params = urllib.parse.parse_qs(parsed.query)
            fname = Path(params.get("file", [""])[0]).name
            fpath = OUT_DIR / fname
            if not fname or not fpath.is_file():
                self.send_response(404)
                self.end_headers()
                return
            body = fpath.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)

        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        body   = self.rfile.read(length)

        # ----- /session/load -----
        if parsed.path == "/session/load":
            session_path = OUT_DIR / "session.json"
            if session_path.exists():
                self.send_json(json.loads(session_path.read_text(encoding="utf-8")))
            else:
                self.send_json({})
            return

        # ----- /session/save -----
        if parsed.path == "/session/save":
            try:
                OUT_DIR.mkdir(exist_ok=True)
                data = json.loads(body)
                (OUT_DIR / "session.json").write_text(
                    json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                self.send_json({"ok": True})
            except Exception as e:
                self.send_json({"error": str(e)}, 500)
            return

        # ----- /upload -----
        if parsed.path == "/upload":
            try:
                # Multipart parsen – Dateiname aus Content-Disposition
                ct = self.headers.get("Content-Type", "")
                boundary = None
                for part in ct.split(";"):
                    part = part.strip()
                    if part.startswith("boundary="):
                        boundary = part[9:].strip('"').encode()

                if boundary is None:
                    self.send_json({"error": "Kein Boundary gefunden"}, 400)
                    return

                # Datei aus Multipart extrahieren
                parts = body.split(b"--" + boundary)
                file_data = None
                file_name = "upload.kml"
                for p in parts:
                    if b"Content-Disposition" not in p:
                        continue
                    header, _, content = p.partition(b"\r\n\r\n")
                    header_str = header.decode("utf-8", errors="replace")
                    if 'filename="' in header_str:
                        fn_start = header_str.index('filename="') + 10
                        fn_end   = header_str.index('"', fn_start)
                        file_name = header_str[fn_start:fn_end]
                        file_data = content.rstrip(b"\r\n")
                        break

                if file_data is None:
                    self.send_json({"error": "Keine Datei gefunden"}, 400)
                    return

                # Temporär speichern – Originalname behalten für parse_kml (Feldname-Fallback)
                tmp_path = OUT_DIR / file_name
                OUT_DIR.mkdir(exist_ok=True)
                tmp_path.write_bytes(file_data)

                ext = Path(file_name).suffix.lower()
                if ext == ".kml":
                    raw_fields = parse_kml(str(tmp_path))
                elif ext == ".shp":
                    raw_fields = parse_shp(str(tmp_path))
                else:
                    tmp_path.unlink(missing_ok=True)
                    self.send_json({"error": f"Unbekanntes Format: {ext}"}, 400)
                    return

                tmp_path.unlink(missing_ok=True)

                result_fields = []
                for name, coords, nullspur_angle in raw_fields:
                    area = polygon_area_m2(coords) / 10000
                    result_fields.append({
                        "name":          name,
                        "coords":        coords,
                        "nullspur_angle": nullspur_angle,
                        "area_ha":       round(area, 2),
                    })

                self.send_json({"fields": result_fields})

            except Exception as e:
                self.send_json({"error": str(e)}, 500)

        # ----- /calculate -----
        elif parsed.path == "/calculate":
            try:
                payload = json.loads(body)
                fields  = payload["fields"]
                params  = payload["params"]

                # Globale Defaults
                cfg_global = dict(CONFIG)
                cfg_global["altitude_m"]         = float(params.get("altitude_m", 100))
                cfg_global["speed_ms"]           = float(params.get("speed_ms", 10))
                cfg_global["overlap_side"]       = float(params.get("overlap_side", 0.70))
                cfg_global["capture_interval_s"] = float(params.get("capture_interval_s", 2.0))
                cfg_global["overshoot_m"]        = float(params.get("overshoot_m", 15))
                cfg_global["strip_angle"]        = None

                angle_mode = params.get("angle_mode", "auto")
                if angle_mode == "manual":
                    cfg_global["strip_angle"] = float(params.get("angle_manual", 0))
                elif angle_mode == "longest":
                    cfg_global["strip_angle"] = "longest"
                elif angle_mode == "best":
                    cfg_global["strip_angle"] = None  # None = best_strip_angle()

                OUT_DIR.mkdir(exist_ok=True)
                results = []
                all_for_overview = []

                for idx, f in enumerate(fields):
                    name   = f["name"]
                    coords = [tuple(c) for c in f["coords"]]
                    nullspur_angle = f.get("nullspur_angle")

                    # Feldspezifische Parameter (_resolved vom JS gesetzt)
                    resolved = f.get("_resolved", {})
                    cfg_field = dict(cfg_global)
                    if resolved:
                        cfg_field["altitude_m"]         = float(resolved.get("altitude_m",         cfg_global["altitude_m"]))
                        cfg_field["speed_ms"]           = float(resolved.get("speed_ms",           cfg_global["speed_ms"]))
                        cfg_field["overlap_side"]       = float(resolved.get("overlap_side",       cfg_global["overlap_side"]))
                        cfg_field["capture_interval_s"] = float(resolved.get("capture_interval_s", cfg_global["capture_interval_s"]))
                        cfg_field["overshoot_m"]        = float(resolved.get("overshoot_m",        cfg_global["overshoot_m"]))
                        # Streifenwinkel feldspezifisch
                        field_angle_mode = resolved.get("angle_mode", "")
                        if field_angle_mode == "manual":
                            cfg_field["strip_angle"] = float(resolved.get("angle_manual", 0))
                        elif field_angle_mode == "longest":
                            cfg_field["strip_angle"] = "longest"
                        elif field_angle_mode == "best":
                            cfg_field["strip_angle"] = None   # → best_strip_angle()
                        elif field_angle_mode == "auto":
                            cfg_field["strip_angle"] = nullspur_angle  # Nullspur aus KML
                        elif field_angle_mode == "nullspur":
                            cfg_field["strip_angle"] = nullspur_angle
                        # else: leer → global bleibt

                    # Nullspur aus KML wenn globaler Modus "auto" und kein manueller Winkel
                    if cfg_field["strip_angle"] is None and angle_mode == "auto" and nullspur_angle is not None:
                        cfg_field["strip_angle"] = nullspur_angle

                    # Geländefolge – feldspezifisch hat Vorrang vor global
                    if resolved and "terrain_follow" in resolved:
                        cfg_field["terrain_follow"] = bool(resolved.get("terrain_follow", False))
                    else:
                        cfg_field["terrain_follow"] = bool(params.get("terrain_follow", False))

                    cfg_field["terrain_tol_pct"] = float((resolved or {}).get("terrain_tol_pct") or params.get("terrain_tol_pct", 5))

                    # Startpunkt pro Feld
                    field_start = f.get("start_point")
                    if field_start:
                        cfg_field["start_lonlat"] = (field_start["lon"], field_start["lat"])

                    waypoints = generate_lawnmower(coords, cfg_field)

                    stats = compute_stats(waypoints, coords, cfg_field)

                    safe_name = "".join(c if c.isalnum() or c in "-_. " else "_" for c in name).strip()
                    mission = build_inav_mission(waypoints, cfg_field, name)
                    mission_path = OUT_DIR / f"{safe_name}.mission"
                    write_inav_mission(mission, mission_path)

                    kml_path = OUT_DIR / f"{safe_name}_preview.kml"
                    write_preview_kml(name, coords, waypoints, kml_path, idx)

                    all_for_overview.append((name, coords, waypoints))

                    # wp_list für GUI: Mapping-WPs + RTH aus Mission
                    wp_list = [{"lat": w["lat"], "lon": w["lon"], "alt": w.get("alt"), "action": w.get("action"), "p3": w.get("p3", w.get("parameter3"))} for w in mission["waypoints"]]

                    # Streifen-Paare für Kameraabdeckung
                    # Nur echte Streifen (gleiche y im rotierten System), keine Verbindungsstücke
                    import math as _math
                    raw_wps = waypoints  # generate_lawnmower gibt nur Mapping-WPs zurück, keinen Rückkehr-WP
                    strips_list = []

                    if len(raw_wps) >= 2:
                        # Mittelpunkt für lokale Projektion
                        _clon = sum(c[0] for c in coords) / len(coords)
                        _clat = sum(c[1] for c in coords) / len(coords)

                        # Streifen-Winkel aus cfg_field
                        # Tatsächlich verwendeten Winkel aus dem Generator übernehmen
                        try:
                            _angle = float(cfg_field.get("_angle_used", 0.0))
                        except (TypeError, ValueError):
                            _angle = 0.0

                        # WPs in rotiertes System transformieren
                        def _ll_to_local(pts):
                            m_lat = 111320.0
                            m_lon = 111320.0 * _math.cos(_math.radians(_clat))
                            return [((p[0]-_clon)*m_lon, (p[1]-_clat)*m_lat) for p in pts]

                        def _rotate(pts, cx, cy, a):
                            ra = _math.radians(a)
                            return [(cx + (p[0]-cx)*_math.cos(ra) - (p[1]-cy)*_math.sin(ra),
                                     cy + (p[0]-cx)*_math.sin(ra) + (p[1]-cy)*_math.cos(ra)) for p in pts]

                        _local = _ll_to_local(raw_wps)
                        _cx = sum(p[0] for p in _local) / len(_local)
                        _cy = sum(p[1] for p in _local) / len(_local)
                        _rot = _rotate(_local, _cx, _cy, -_angle)

                        # Paare mit ähnlichem y-Wert = echter Streifen
                        # Schwellwert 5m: echte Streifen haben y-Differenz ~0, Verbindungsstücke viel mehr
                        for si in range(0, len(raw_wps) - 1, 2):
                            ya = _rot[si][1]
                            yb = _rot[si+1][1]
                            if abs(ya - yb) < 5.0:  # gleicher Streifen
                                a = raw_wps[si]
                                b = raw_wps[si + 1]
                                strips_list.append([
                                    {"lat": a[1], "lon": a[0]},
                                    {"lat": b[1], "lon": b[0]}
                                ])

                    # Höhenprofil aus Mission-WPs berechnen
                    elev_profile = []
                    dist_acc = 0.0
                    from mission_planner import haversine_m as _hav
                    mwps = [w for w in mission["waypoints"] if w["action"] == "WAYPOINT"]
                    for wi, w in enumerate(mwps):
                        if wi > 0:
                            prev = mwps[wi-1]
                            dist_acc += _hav(prev["lat"], prev["lon"], w["lat"], w["lon"])
                        elev_profile.append({"d": round(dist_acc, 0), "alt": w["alt"], "no": w.get("no", wi + 1)})

                    results.append({
                        "name":                 name,
                        "waypoints":            wp_list,
                        "strips":               strips_list,
                        "mission_file":         mission_path.name,
                        "area_ha":              stats["area_ha"],
                        "num_strips":           stats["num_strips"],
                        "num_waypoints":        stats["num_waypoints"],
                        "total_dist_m":         stats["total_dist_m"],
                        "flight_time_min":      stats["flight_time_min"],
                        "estimated_photos":     stats["estimated_photos"],
                        "gsd_cm":               stats["gsd_cm"],
                        "overlap_front_eff_pct": stats["overlap_front_eff_pct"],
                        "overlap_side_pct":     int(cfg_field["overlap_side"] * 100),
                        "elevation_profile":    elev_profile,
                        "terrain_follow":       cfg_field.get("terrain_follow", False),
                        "altitude_m":           cfg_field.get("altitude_m"),
                        "elev_source":          cfg_field.get("_elev_source") if cfg_field.get("terrain_follow") else None,
                    })

                write_overview_kml(all_for_overview, OUT_DIR / "UEBERSICHT_alle_felder.kml")

                self.send_json({"results": results})

            except Exception as e:
                import traceback
                self.send_json({"error": str(e) + "\n" + traceback.format_exc()}, 500)

        else:
            self.send_response(404)
            self.end_headers()


# ---------------------------------------------------------------------------
# Server starten
# ---------------------------------------------------------------------------

def run():
    OUT_DIR.mkdir(exist_ok=True)
    server = http.server.HTTPServer(("0.0.0.0", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}"
    print(f"\n🚁 NDVI Mission Planner GUI")
    print(f"   Öffne im Browser: {url}")
    print(f"   Beenden: Strg+C\n")
    # Browser nur öffnen wenn nicht im Container
    if not os.environ.get("DOCKER_CONTAINER"):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n👋 Server beendet.")

if __name__ == "__main__":
    run()
