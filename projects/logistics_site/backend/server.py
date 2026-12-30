#!/usr/bin/env python3
"""
Vanguard Freight & Logistics — Production HTTP/JSON Backend Server
Standard-library Python 3 server serving the static frontend and live REST API.
Default port: 8095
"""

from __future__ import annotations

import argparse
import json
import math
import mimetypes
import os
import platform
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = (BASE_DIR.parent / "frontend").resolve()
SERVER_START_TIME = time.time()
APP_VERSION = "2.4.0"

# ---------------------------------------------------------------------------
# Reference Hub Coordinates (lat, lon) for distance & corridor calculation
# ---------------------------------------------------------------------------
HUBS: dict[str, dict[str, Any]] = {
    "RTM": {"name": "Rotterdam Europort", "city": "Rotterdam, NL", "lat": 51.9244, "lon": 4.4777, "util": 87},
    "SHA": {"name": "Shanghai Yangshan", "city": "Shanghai, CN", "lat": 31.2304, "lon": 121.4737, "util": 93},
    "LAX": {"name": "Port of Los Angeles", "city": "Los Angeles, US", "lat": 33.7405, "lon": -118.2719, "util": 84},
    "SIN": {"name": "Singapore Tuas Mega", "city": "Singapore, SG", "lat": 1.2903, "lon": 103.8519, "util": 91},
    "DXB": {"name": "Jebel Ali Logistics Hub", "city": "Dubai, AE", "lat": 24.9857, "lon": 55.0273, "util": 79},
    "NYC": {"name": "Port Newark-Elizabeth", "city": "New York, US", "lat": 40.6840, "lon": -74.1500, "util": 82},
    "HAM": {"name": "Hamburg Elbe Terminal", "city": "Hamburg, DE", "lat": 53.5413, "lon": 9.9841, "util": 76},
    "NRT": {"name": "Tokyo Bay Freight Hub", "city": "Tokyo, JP", "lat": 35.6528, "lon": 139.8395, "util": 88},
    "ORD": {"name": "Chicago Intermodal Yard", "city": "Chicago, US", "lat": 41.8781, "lon": -87.6298, "util": 74},
    "SAV": {"name": "Savannah Garden City", "city": "Savannah, US", "lat": 32.0809, "lon": -81.0912, "util": 81},
}

CITY_ALIAS_TO_CODE: dict[str, str] = {
    "rotterdam": "RTM",
    "rtm": "RTM",
    "shanghai": "SHA",
    "sha": "SHA",
    "los angeles": "LAX",
    "la": "LAX",
    "lax": "LAX",
    "singapore": "SIN",
    "sin": "SIN",
    "dubai": "DXB",
    "dxb": "DXB",
    "new york": "NYC",
    "newark": "NYC",
    "nyc": "NYC",
    "hamburg": "HAM",
    "ham": "HAM",
    "tokyo": "NRT",
    "nrt": "NRT",
    "chicago": "ORD",
    "ord": "ORD",
    "savannah": "SAV",
    "sav": "SAV",
}

# ---------------------------------------------------------------------------
# Seed Shipment Telemetry Dataset
# ---------------------------------------------------------------------------
SHIPMENTS: list[dict[str, Any]] = [
    {
        "tracking_id": "VFL-2026-8841",
        "client": "Helios Semiconductor Corp",
        "cargo": "Precision Lithography Modules (Climate Controlled)",
        "mode": "Air Express",
        "status": "In Transit",
        "origin": {"code": "NRT", "city": "Tokyo, JP", "lat": 35.65, "lon": 139.84},
        "destination": {"code": "LAX", "city": "Los Angeles, US", "lat": 33.74, "lon": -118.27},
        "current_location": {"city": "North Pacific Corridor (FL360)", "lat": 41.20, "lon": -152.40},
        "progress_pct": 68,
        "eta": "2026-12-10T09:40:00Z",
        "weight_kg": 4280,
        "volume_cbm": 18.4,
        "container_id": "ULD-AKE-44910",
        "vessel_or_unit": "Vanguard Cargo 777F · VG-409",
        "temperature_c": 18.2,
        "milestones": [
            {"timestamp": "2026-12-08T14:10:00Z", "location": "Tokyo Bay Freight Hub", "event": "Cargo screened & sealed in thermal ULD", "completed": True},
            {"timestamp": "2026-12-09T01:25:00Z", "location": "Narita Cargo Apron", "event": "Departed aboard VG-409 (B777F)", "completed": True},
            {"timestamp": "2026-12-09T12:15:00Z", "location": "North Pacific Waypoint", "event": "Telemetry nominal — 18.2°C, 0.04G shock", "completed": True},
            {"timestamp": "2026-12-10T09:40:00Z", "location": "Los Angeles Air Gateway", "event": "Scheduled arrival & priority customs release", "completed": False},
        ],
    },
    {
        "tracking_id": "VFL-2026-7392",
        "client": "Nordic Wind Systems AB",
        "cargo": "Offshore Turbine Gearbox Assemblies",
        "mode": "Ocean Freight",
        "status": "In Transit",
        "origin": {"code": "SHA", "city": "Shanghai, CN", "lat": 31.23, "lon": 121.47},
        "destination": {"code": "RTM", "city": "Rotterdam, NL", "lat": 51.92, "lon": 4.48},
        "current_location": {"city": "Suez Maritime Approach", "lat": 29.85, "lon": 32.56},
        "progress_pct": 74,
        "eta": "2026-12-16T18:00:00Z",
        "weight_kg": 48600,
        "volume_cbm": 134.0,
        "container_id": "VFLU-908412-4",
        "vessel_or_unit": "MV Vanguard Meridian (18,000 TEU)",
        "temperature_c": 21.6,
        "milestones": [
            {"timestamp": "2026-11-22T08:00:00Z", "location": "Shanghai Yangshan", "event": "Loaded 2x 40ft Flat-Rack containers", "completed": True},
            {"timestamp": "2026-11-30T19:45:00Z", "location": "Singapore Tuas Mega", "event": "Bunkering & manifest verification complete", "completed": True},
            {"timestamp": "2026-12-09T07:30:00Z", "location": "Suez Maritime Approach", "event": "Cleared northbound convoy queue", "completed": True},
            {"timestamp": "2026-12-16T18:00:00Z", "location": "Rotterdam Europort", "event": "Berth 14 gantry discharge scheduled", "completed": False},
        ],
    },
    {
        "tracking_id": "VFL-2026-5104",
        "client": "Aurelia BioPharma GmbH",
        "cargo": "Cold-Chain Biologics (2–8°C Active Reefer)",
        "mode": "Air Express",
        "status": "Customs Cleared",
        "origin": {"code": "HAM", "city": "Hamburg, DE", "lat": 53.54, "lon": 9.98},
        "destination": {"code": "NYC", "city": "New York, US", "lat": 40.68, "lon": -74.15},
        "current_location": {"city": "Newark Cold-Chain Vault B2", "lat": 40.69, "lon": -74.17},
        "progress_pct": 92,
        "eta": "2026-12-09T20:15:00Z",
        "weight_kg": 1850,
        "volume_cbm": 9.2,
        "container_id": "RKN-E1-77210",
        "vessel_or_unit": "Vanguard MedAir · VG-118",
        "temperature_c": 4.1,
        "milestones": [
            {"timestamp": "2026-12-08T06:20:00Z", "location": "Hamburg Elbe Terminal", "event": "Active Envirotainer pre-cooled to 4.0°C", "completed": True},
            {"timestamp": "2026-12-08T16:50:00Z", "location": "Frankfurt-Newark Air Bridge", "event": "Transatlantic flight landed on schedule", "completed": True},
            {"timestamp": "2026-12-09T11:05:00Z", "location": "Port Newark-Elizabeth", "event": "FDA & US Customs electronic release granted", "completed": True},
            {"timestamp": "2026-12-09T20:15:00Z", "location": "New Jersey Distribution Lab", "event": "Dedicated reefer van final-mile handoff", "completed": False},
        ],
    },
    {
        "tracking_id": "VFL-2026-9920",
        "client": "Apex Robotics Manufacturing",
        "cargo": "Autonomous Warehouse AMRs (24 Units)",
        "mode": "Intermodal Rail",
        "status": "Out for Delivery",
        "origin": {"code": "LAX", "city": "Los Angeles, US", "lat": 33.74, "lon": -118.27},
        "destination": {"code": "ORD", "city": "Chicago, US", "lat": 41.88, "lon": -87.63},
        "current_location": {"city": "Joliet Intermodal Drayage Corridor", "lat": 41.52, "lon": -88.08},
        "progress_pct": 95,
        "eta": "2026-12-09T18:30:00Z",
        "weight_kg": 19400,
        "volume_cbm": 67.5,
        "container_id": "VFLR-530119",
        "vessel_or_unit": "TransCon Express · Train #TC-88",
        "temperature_c": 16.0,
        "milestones": [
            {"timestamp": "2026-12-05T10:00:00Z", "location": "Port of Los Angeles", "event": "Double-stack 53ft domestic container departed", "completed": True},
            {"timestamp": "2026-12-07T22:15:00Z", "location": "Kansas City Rail Relay", "event": "Automated bogie inspection passed", "completed": True},
            {"timestamp": "2026-12-09T08:40:00Z", "location": "Chicago Intermodal Yard", "event": "Transferred to EV drayage tractor #EV-204", "completed": True},
            {"timestamp": "2026-12-09T18:30:00Z", "location": "Chicago, US", "event": "Dock 7 receiving window confirmed", "completed": False},
        ],
    },
    {
        "tracking_id": "VFL-2026-4418",
        "client": "Emirates Solar Grid LLC",
        "cargo": "High-Efficiency Photovoltaic Inverters",
        "mode": "Ocean Freight",
        "status": "Loading at Hub",
        "origin": {"code": "SIN", "city": "Singapore, SG", "lat": 1.29, "lon": 103.85},
        "destination": {"code": "DXB", "city": "Dubai, AE", "lat": 24.99, "lon": 55.03},
        "current_location": {"city": "Singapore Tuas Automated Berth 9", "lat": 1.29, "lon": 103.85},
        "progress_pct": 18,
        "eta": "2026-12-19T12:00:00Z",
        "weight_kg": 31200,
        "volume_cbm": 92.0,
        "container_id": "VFLU-612044-9",
        "vessel_or_unit": "MV Vanguard Horizon (14,500 TEU)",
        "temperature_c": 27.4,
        "milestones": [
            {"timestamp": "2026-12-08T19:00:00Z", "location": "Singapore Tuas Mega", "event": "Gate-in verified via smart seal telemetry", "completed": True},
            {"timestamp": "2026-12-09T13:00:00Z", "location": "Singapore Tuas Mega", "event": "Automated crane stowage in Bay 18", "completed": True},
            {"timestamp": "2026-12-10T04:00:00Z", "location": "Strait of Malacca", "event": "Vessel departure scheduled", "completed": False},
            {"timestamp": "2026-12-19T12:00:00Z", "location": "Jebel Ali Logistics Hub", "event": "Estimated port arrival", "completed": False},
        ],
    },
    {
        "tracking_id": "VFL-2026-6155",
        "client": "Meridian Aerospace Components",
        "cargo": "Carbon-Fiber Wing Spars (Oversized)",
        "mode": "Autonomous Road",
        "status": "Delivered",
        "origin": {"code": "SAV", "city": "Savannah, US", "lat": 32.08, "lon": -81.09},
        "destination": {"code": "NYC", "city": "New York, US", "lat": 40.68, "lon": -74.15},
        "current_location": {"city": "Port Newark-Elizabeth", "lat": 40.68, "lon": -74.15},
        "progress_pct": 100,
        "eta": "2026-12-08T15:20:00Z",
        "weight_kg": 11750,
        "volume_cbm": 54.0,
        "container_id": "VFLT-88012",
        "vessel_or_unit": "Vanguard L4 Linehaul · TRK-901",
        "temperature_c": 19.5,
        "milestones": [
            {"timestamp": "2026-12-07T07:00:00Z", "location": "Savannah Garden City", "event": "Picked up with zero-vibration air-ride trailer", "completed": True},
            {"timestamp": "2026-12-07T19:30:00Z", "location": "I-95 Virginia Relay", "event": "Battery swap & LiDAR calibration nominal", "completed": True},
            {"timestamp": "2026-12-08T15:14:00Z", "location": "Port Newark-Elizabeth", "event": "Delivered 6 minutes ahead of SLA — signed ePOD", "completed": True},
        ],
    },
]

# ---------------------------------------------------------------------------
# Runtime Telemetry & Metrics Store (Thread-Safe)
# ---------------------------------------------------------------------------
METRICS_LOCK = threading.Lock()
METRICS: dict[str, Any] = {
    "total_requests": 0,
    "quotes_generated": 142,
    "endpoint_hits": {
        "GET /api/shipments": 0,
        "GET /api/shipments/<tracking_id>": 0,
        "POST /api/quotes": 0,
        "GET /api/fleet/stats": 0,
        "GET /api/health": 0,
    },
    "recent_quotes": [],
}


def record_hit(endpoint_key: str) -> None:
    with METRICS_LOCK:
        METRICS["total_requests"] += 1
        if endpoint_key in METRICS["endpoint_hits"]:
            METRICS["endpoint_hits"][endpoint_key] += 1


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def resolve_hub(label: str) -> dict[str, Any] | None:
    cleaned = label.strip().lower()
    if cleaned in CITY_ALIAS_TO_CODE:
        code = CITY_ALIAS_TO_CODE[cleaned]
        return {"code": code, **HUBS[code]}
    for alias, code in CITY_ALIAS_TO_CODE.items():
        if alias in cleaned:
            return {"code": code, **HUBS[code]}
    return None


def compute_quote(payload: dict[str, Any]) -> dict[str, Any]:
    origin_raw = str(payload.get("origin", "")).strip()
    dest_raw = str(payload.get("destination", "")).strip()
    mode = str(payload.get("mode", "Ocean Freight")).strip()
    tier = str(payload.get("service_tier", "Standard")).strip()
    hazmat = bool(payload.get("hazmat", False))
    cold_chain = bool(payload.get("cold_chain", False))

    if not origin_raw or not dest_raw:
        raise ValueError("Both 'origin' and 'destination' are required.")

    try:
        weight_kg = float(payload.get("weight_kg", 0))
        volume_cbm = float(payload.get("volume_cbm", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError("'weight_kg' and 'volume_cbm' must be numeric.") from exc

    if weight_kg <= 0:
        raise ValueError("'weight_kg' must be greater than 0.")
    if volume_cbm <= 0:
        volume_cbm = round(max(1.0, weight_kg / 333.0), 2)

    origin_hub = resolve_hub(origin_raw)
    dest_hub = resolve_hub(dest_raw)

    if origin_hub and dest_hub and origin_hub["code"] != dest_hub["code"]:
        distance_km = round(
            haversine_km(origin_hub["lat"], origin_hub["lon"], dest_hub["lat"], dest_hub["lon"]),
            1,
        )
    elif origin_hub and dest_hub and origin_hub["code"] == dest_hub["code"]:
        distance_km = 180.0
    else:
        distance_km = 6400.0

    # Mode pricing parameters: rate per chargeable kg per 1000km, base fee, speed km/day, CO2 g/t-km
    mode_config: dict[str, dict[str, float]] = {
        "Air Express": {"rate": 0.62, "base": 420.0, "speed": 4800.0, "co2": 520.0, "vol_factor": 167.0},
        "Ocean Freight": {"rate": 0.085, "base": 680.0, "speed": 620.0, "co2": 14.0, "vol_factor": 1000.0},
        "Intermodal Rail": {"rate": 0.16, "base": 390.0, "speed": 1150.0, "co2": 26.0, "vol_factor": 333.0},
        "Autonomous Road": {"rate": 0.24, "base": 290.0, "speed": 1450.0, "co2": 58.0, "vol_factor": 300.0},
    }
    cfg = mode_config.get(mode, mode_config["Ocean Freight"])

    tier_multiplier = {"Economy": 0.86, "Standard": 1.0, "Priority Express": 1.34}.get(tier, 1.0)
    tier_speed_factor = {"Economy": 0.78, "Standard": 1.0, "Priority Express": 1.35}.get(tier, 1.0)

    volumetric_weight = volume_cbm * cfg["vol_factor"]
    chargeable_kg = max(weight_kg, volumetric_weight)
    dist_factor = max(0.5, distance_km / 1000.0)

    base_freight = round((cfg["base"] + chargeable_kg * cfg["rate"] * dist_factor) * tier_multiplier, 2)
    fuel_surcharge = round(base_freight * 0.145, 2)
    customs_brokerage = 195.0 if distance_km > 1500 else 85.0
    cold_chain_fee = round(base_freight * 0.18 + 140.0, 2) if cold_chain else 0.0
    hazmat_fee = round(base_freight * 0.12 + 210.0, 2) if hazmat else 0.0
    cargo_insurance = round(max(45.0, base_freight * 0.025), 2)

    total_usd = round(
        base_freight + fuel_surcharge + customs_brokerage + cold_chain_fee + hazmat_fee + cargo_insurance,
        2,
    )

    transit_days = max(1, math.ceil(distance_km / (cfg["speed"] * tier_speed_factor)))
    co2_kg = round((weight_kg / 1000.0) * distance_km * (cfg["co2"] / 1000.0), 1)

    quote_id = f"QTE-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    valid_until = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")

    result = {
        "quote_id": quote_id,
        "origin": origin_hub["city"] if origin_hub else origin_raw,
        "destination": dest_hub["city"] if dest_hub else dest_raw,
        "mode": mode if mode in mode_config else "Ocean Freight",
        "service_tier": tier if tier in {"Economy", "Standard", "Priority Express"} else "Standard",
        "distance_km": distance_km,
        "weight_kg": weight_kg,
        "volume_cbm": volume_cbm,
        "chargeable_weight_kg": round(chargeable_kg, 1),
        "estimated_transit_days": transit_days,
        "co2_emissions_kg": co2_kg,
        "currency": "USD",
        "breakdown": {
            "base_freight": base_freight,
            "fuel_surcharge_baf": fuel_surcharge,
            "customs_brokerage": customs_brokerage,
            "cold_chain_surcharge": cold_chain_fee,
            "hazmat_handling": hazmat_fee,
            "all_risk_insurance": cargo_insurance,
        },
        "total_usd": total_usd,
        "valid_until": valid_until,
        "tier_comparison": {
            "Economy": round(total_usd * (0.86 / tier_multiplier), 2),
            "Standard": round(total_usd * (1.0 / tier_multiplier), 2),
            "Priority Express": round(total_usd * (1.34 / tier_multiplier), 2),
        },
    }

    with METRICS_LOCK:
        METRICS["quotes_generated"] += 1
        METRICS["recent_quotes"].insert(
            0,
            {
                "quote_id": quote_id,
                "route": f"{result['origin']} → {result['destination']}",
                "mode": result["mode"],
                "total_usd": total_usd,
                "created_at": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
            },
        )
        METRICS["recent_quotes"] = METRICS["recent_quotes"][:6]

    return result


def build_fleet_stats() -> dict[str, Any]:
    uptime = round(time.time() - SERVER_START_TIME, 1)
    # Subtle deterministic-feeling live telemetry jitter so dashboard refreshes feel alive
    phase = math.sin(time.time() / 7.0)
    with METRICS_LOCK:
        hits_snapshot = dict(METRICS["endpoint_hits"])
        total_req = METRICS["total_requests"]
        quotes_count = METRICS["quotes_generated"]
        recent_quotes = list(METRICS["recent_quotes"])

    return {
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "server_uptime_seconds": uptime,
        "kpis": {
            "active_shipments": len([s for s in SHIPMENTS if s["status"] != "Delivered"]) + 1242,
            "on_time_delivery_pct": round(98.7 + phase * 0.15, 2),
            "active_vessels": 42,
            "cargo_aircraft": 19,
            "autonomous_trucks": 318,
            "cold_chain_compliance_pct": 99.94,
            "daily_teu_throughput": int(14820 + phase * 65),
            "quotes_processed_today": quotes_count,
        },
        "corridors": [
            {
                "id": "TRANS-PAC",
                "name": "Trans-Pacific Express",
                "from": "SHA",
                "to": "LAX",
                "mode": "Ocean / Air",
                "active_units": 38,
                "utilization_pct": 92,
                "avg_delay_min": 4,
                "status": "Optimal",
            },
            {
                "id": "ASIA-EU",
                "name": "Asia–Europe Suez Trunk",
                "from": "SIN",
                "to": "RTM",
                "mode": "Ocean Freight",
                "active_units": 54,
                "utilization_pct": 89,
                "avg_delay_min": 11,
                "status": "Optimal",
            },
            {
                "id": "TRANS-ATL",
                "name": "North Atlantic Bio-Bridge",
                "from": "HAM",
                "to": "NYC",
                "mode": "Air Express",
                "active_units": 21,
                "utilization_pct": 84,
                "avg_delay_min": 0,
                "status": "Optimal",
            },
            {
                "id": "US-RAIL",
                "name": "US Intermodal Spine",
                "from": "LAX",
                "to": "ORD",
                "mode": "Intermodal Rail",
                "active_units": 67,
                "utilization_pct": 78,
                "avg_delay_min": 7,
                "status": "Optimal",
            },
            {
                "id": "ME-HUB",
                "name": "Gulf–Malacca Solar Corridor",
                "from": "SIN",
                "to": "DXB",
                "mode": "Ocean Freight",
                "active_units": 29,
                "utilization_pct": 81,
                "avg_delay_min": 3,
                "status": "Optimal",
            },
        ],
        "hubs": [
            {"code": code, **info}
            for code, info in HUBS.items()
        ],
        "recent_quotes": recent_quotes,
        "architecture": {
            "service_name": "Vanguard Freight & Logistics Platform",
            "version": APP_VERSION,
            "runtime": f"Python {platform.python_version()} (ThreadingHTTPServer)",
            "port": 8095,
            "uptime_seconds": uptime,
            "total_api_requests": total_req,
            "frontend_modules": [
                {"file": "frontend/index.html", "role": "Semantic SPA Shell & SVG Telemetry Canvas"},
                {"file": "frontend/styles.css", "role": "Dark/Navy Aerospace Logistics Design System"},
                {"file": "frontend/app.js", "role": "Live Fetch Controller, Quote Engine & Architecture Probe"},
            ],
            "backend_endpoints": [
                {
                    "method": "GET",
                    "path": "/api/shipments",
                    "description": "List & filter active shipments by status, mode, or search query",
                    "hits": hits_snapshot.get("GET /api/shipments", 0),
                    "status": "UP",
                },
                {
                    "method": "GET",
                    "path": "/api/shipments/<tracking_id>",
                    "description": "Retrieve live telemetry, coordinates & milestone audit log",
                    "hits": hits_snapshot.get("GET /api/shipments/<tracking_id>", 0),
                    "status": "UP",
                },
                {
                    "method": "POST",
                    "path": "/api/quotes",
                    "description": "Instant multi-modal freight pricing, CO2e & transit SLA engine",
                    "hits": hits_snapshot.get("POST /api/quotes", 0),
                    "status": "UP",
                },
                {
                    "method": "GET",
                    "path": "/api/fleet/stats",
                    "description": "Global fleet KPIs, hub utilization, corridors & architecture health",
                    "hits": hits_snapshot.get("GET /api/fleet/stats", 0),
                    "status": "UP",
                },
                {
                    "method": "GET",
                    "path": "/api/health",
                    "description": "Lightweight liveness & latency heartbeat probe",
                    "hits": hits_snapshot.get("GET /api/health", 0),
                    "status": "UP",
                },
            ],
        },
    }


class VanguardRequestHandler(BaseHTTPRequestHandler):
    server_version = f"VanguardLogistics/{APP_VERSION}"

    def log_message(self, format: str, *args: Any) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        sys.stdout.write(f"[{timestamp}] {self.address_string()} - {format % args}\n")
        sys.stdout.flush()

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, data: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, raw_path: str) -> None:
        clean_path = unquote(raw_path).lstrip("/")
        if not clean_path or clean_path.endswith("/"):
            clean_path = "index.html"

        target = (FRONTEND_DIR / clean_path).resolve()
        try:
            target.relative_to(FRONTEND_DIR)
        except ValueError:
            self._send_json({"error": "Forbidden path"}, HTTPStatus.FORBIDDEN)
            return

        if not target.is_file():
            self._send_json({"error": f"Static asset not found: /{clean_path}"}, HTTPStatus.NOT_FOUND)
            return

        mime_type, _ = mimetypes.guess_type(str(target))
        if not mime_type:
            mime_type = "application/octet-stream"
        if mime_type.startswith("text/") or mime_type in {"application/javascript", "application/json"}:
            mime_type = f"{mime_type}; charset=utf-8"

        content = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)

        if path == "/api/health":
            record_hit("GET /api/health")
            self._send_json(
                {
                    "status": "healthy",
                    "service": "Vanguard Freight & Logistics API",
                    "version": APP_VERSION,
                    "uptime_seconds": round(time.time() - SERVER_START_TIME, 1),
                    "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            )
            return

        if path == "/api/shipments":
            record_hit("GET /api/shipments")
            status_filter = (query.get("status", [""])[0]).strip().lower()
            mode_filter = (query.get("mode", [""])[0]).strip().lower()
            q_filter = (query.get("q", [""])[0]).strip().lower()

            filtered = []
            for item in SHIPMENTS:
                if status_filter and status_filter != "all" and item["status"].lower() != status_filter:
                    continue
                if mode_filter and mode_filter != "all" and item["mode"].lower() != mode_filter:
                    continue
                if q_filter:
                    haystack = " ".join(
                        [
                            item["tracking_id"],
                            item["client"],
                            item["cargo"],
                            item["origin"]["city"],
                            item["destination"]["city"],
                            item["mode"],
                            item["status"],
                        ]
                    ).lower()
                    if q_filter not in haystack:
                        continue
                filtered.append(item)

            self._send_json(
                {
                    "count": len(filtered),
                    "server_time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "shipments": filtered,
                }
            )
            return

        if path.startswith("/api/shipments/"):
            record_hit("GET /api/shipments/<tracking_id>")
            tracking_id = unquote(path.split("/api/shipments/", 1)[1]).strip().upper()
            match = next((s for s in SHIPMENTS if s["tracking_id"].upper() == tracking_id), None)
            if not match:
                self._send_json(
                    {
                        "error": f"Shipment '{tracking_id}' was not found.",
                        "available_samples": [s["tracking_id"] for s in SHIPMENTS],
                    },
                    HTTPStatus.NOT_FOUND,
                )
                return
            self._send_json(
                {
                    "server_time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "shipment": match,
                }
            )
            return

        if path == "/api/fleet/stats":
            record_hit("GET /api/fleet/stats")
            self._send_json(build_fleet_stats())
            return

        if path.startswith("/api/"):
            self._send_json({"error": f"Unknown API endpoint: {path}"}, HTTPStatus.NOT_FOUND)
            return

        self._serve_static(parsed.path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path == "/api/quotes":
            record_hit("POST /api/quotes")
            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json({"error": "Invalid Content-Length header"}, HTTPStatus.BAD_REQUEST)
                return

            if content_length <= 0 or content_length > 100_000:
                self._send_json({"error": "Request body must be valid JSON (1–100KB)."}, HTTPStatus.BAD_REQUEST)
                return

            raw_body = self.rfile.read(content_length)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("JSON payload must be an object.")
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                self._send_json({"error": f"Malformed JSON payload: {exc}"}, HTTPStatus.BAD_REQUEST)
                return

            try:
                quote = compute_quote(payload)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            self._send_json({"status": "ok", "quote": quote}, HTTPStatus.CREATED)
            return

        self._send_json({"error": f"POST not supported on {path}"}, HTTPStatus.NOT_FOUND)


def run_server(host: str = "0.0.0.0", port: int = 8095) -> None:
    if not FRONTEND_DIR.is_dir():
        raise FileNotFoundError(f"Frontend directory not found at {FRONTEND_DIR}")

    server = ThreadingHTTPServer((host, port), VanguardRequestHandler)
    print(f"Vanguard Freight & Logistics server listening on http://127.0.0.1:{port}")
    print(f"Serving frontend from: {FRONTEND_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Vanguard Freight & Logistics server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Vanguard Freight & Logistics HTTP/JSON Server")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"), help="Bind host")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8095")), help="Bind port")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)
