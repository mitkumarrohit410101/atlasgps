"""
Atlas GPS Mileage Sync — Phase 1 (Local Script MVP)
====================================================
Connects to Atlas GPS API, retrieves vehicle mileage data,
stores results in SQLite, and exposes a FastAPI server for
manual trigger and data viewing.

Endpoints:
    POST /run-sync          — Trigger a mileage sync
    GET  /status            — Current sync status
    GET  /devices           — All stored devices
    GET  /mileage           — Latest mileage per vehicle
    GET  /mileage/history   — Full mileage history log
    GET  /export/csv        — Download CSV export
    GET  /export/json       — Download JSON export
    GET  /logs              — Recent log entries
"""

import requests
import sqlite3
import logging
import json
import csv
import os
import io
import traceback
from datetime import datetime, timezone
from contextlib import contextmanager

from pathlib import Path
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse, FileResponse
import threading

from config import (
    DEVICES_API,
    POSITIONS_API,
    POSITIONS_EXTENDED_API,
    DB_NAME,
    LOG_FILE,
    LOG_LEVEL,
    EXPORT_DIR,
)

# ==============================
# LOGGING SETUP
# ==============================

logger = logging.getLogger("atlas_gps")
logger.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))

# File handler
file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
file_handler.setFormatter(
    logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
)
logger.addHandler(file_handler)

# Console handler
console_handler = logging.StreamHandler()
console_handler.setFormatter(
    logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
)
logger.addHandler(console_handler)


# ==============================
# SYNC STATE (in-memory)
# ==============================

sync_state = {
    "running": False,
    "last_run": None,
    "last_status": "idle",
    "last_error": None,
    "devices_fetched": 0,
    "positions_fetched": 0,
    "records_synced": 0,
    "records_skipped": 0,
}


# ==============================
# DATABASE HELPERS
# ==============================

@contextmanager
def get_db():
    """Context manager for database connections."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    """Initialize database tables with full schema."""
    with get_db() as conn:
        cursor = conn.cursor()

        # Devices table — stores vehicle master data
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS devices (
                device_id TEXT PRIMARY KEY,
                registration TEXT,
                device_name TEXT,
                group_id TEXT,
                status TEXT,
                last_update TEXT,
                updated_at TEXT
            )
        """)

        # Mileage log — historical mileage snapshots
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS mileage_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT,
                registration TEXT,
                mileage_gps REAL,
                total_distance REAL,
                mileage_display REAL,
                latitude REAL,
                longitude REAL,
                speed REAL,
                speed_can REAL,
                course REAL,
                ignition_state TEXT,
                fuel_level_perc REAL,
                fuel_level_litres REAL,
                total_fuel REAL,
                engine_speed REAL,
                engine_total_hours REAL,
                fix_time TEXT,
                server_time TEXT,
                created_at TEXT,
                UNIQUE(device_id, fix_time)
            )
        """)

        # Add new columns if they don't exist (migration for existing DBs)
        new_columns = [
            ("speed_can", "REAL"),
            ("ignition_state", "TEXT"),
            ("fuel_level_perc", "REAL"),
            ("fuel_level_litres", "REAL"),
            ("total_fuel", "REAL"),
            ("engine_speed", "REAL"),
            ("engine_total_hours", "REAL"),
        ]
        for col_name, col_type in new_columns:
            try:
                cursor.execute(f"ALTER TABLE mileage_logs ADD COLUMN {col_name} {col_type}")
            except sqlite3.OperationalError:
                pass  # Column already exists

        # Sync log — records each sync execution
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sync_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT,
                completed_at TEXT,
                status TEXT,
                devices_count INTEGER,
                positions_count INTEGER,
                records_synced INTEGER,
                records_skipped INTEGER,
                error TEXT
            )
        """)

        conn.commit()
    logger.info("Database initialized successfully.")


# ==============================
# API FETCH FUNCTIONS
# ==============================

def fetch_devices():
    """Fetch vehicle list from Atlas Devices endpoint."""
    logger.info("Fetching devices from API...")
    res = requests.get(DEVICES_API, timeout=30)
    res.raise_for_status()
    data = res.json()

    # Handle dict response with 'deviceList' key (observed in recent API updates)
    if isinstance(data, dict) and "deviceList" in data:
        data = data["deviceList"]

    # Guard: API must eventually provide a list
    if not isinstance(data, list):
        logger.error(f"Unexpected devices response type: {type(data).__name__}. Expected list. Raw: {str(data)[:200]}")
        raise ValueError(f"Devices API returned {type(data).__name__}, expected list.")

    logger.info(f"Devices fetched: {len(data)}")
    return data


def fetch_positions():
    """Fetch latest positions/mileage from Atlas Positions endpoint."""
    logger.info("Fetching positions from API...")
    res = requests.get(POSITIONS_API, timeout=30)
    res.raise_for_status()
    data = res.json()

    # Handle dict response (similar to fetch_devices)
    if isinstance(data, dict):
        # Use first list found in dict if it's not a list already
        for key in ["positionList", "positions", "data"]:
            if key in data and isinstance(data[key], list):
                data = data[key]
                break

    # Guard: API must eventually provide a list
    if not isinstance(data, list):
        logger.error(f"Unexpected positions response type: {type(data).__name__}. Expected list. Raw: {str(data)[:200]}")
        # If it's still a dict, we might be iterating over keys in process_data, so let's wrap it or fail
        data = []

    logger.info(f"Positions fetched: {len(data)}")
    return data


def fetch_positions_extended():
    """Fetch extended positions with mileage/fuel data from Atlas positionsextended endpoint."""
    logger.info("Fetching extended positions (with mileage) from API...")
    res = requests.get(POSITIONS_EXTENDED_API, timeout=60)
    res.raise_for_status()
    data = res.json()

    # Handle dict response with 'positionList' key
    if isinstance(data, dict):
        for key in ["positionList", "positions", "data"]:
            if key in data and isinstance(data[key], list):
                logger.info(f"Extended positions extracted from key '{key}'")
                data = data[key]
                break

    if not isinstance(data, list):
        logger.error(f"Unexpected extended positions response type: {type(data).__name__}. Raw: {str(data)[:200]}")
        data = []

    logger.info(f"Extended positions fetched: {len(data)}")
    return data


# ==============================
# DATA STORAGE
# ==============================

def upsert_device(conn, device_id, registration, device_name, group_id, status):
    """Insert or update a device record."""
    conn.execute("""
        INSERT INTO devices (device_id, registration, device_name, group_id, status, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(device_id) DO UPDATE SET
            registration = excluded.registration,
            device_name = excluded.device_name,
            group_id = excluded.group_id,
            status = excluded.status,
            updated_at = excluded.updated_at
    """, (
        str(device_id),
        registration,
        device_name,
        str(group_id) if group_id else None,
        status,
        datetime.now(timezone.utc).isoformat(),
    ))


def insert_mileage(conn, record):
    """Insert a mileage log entry. Returns True if inserted, False if duplicate."""
    try:
        conn.execute("""
            INSERT INTO mileage_logs
            (device_id, registration, mileage_gps, total_distance, mileage_display,
             latitude, longitude, speed, speed_can, course,
             ignition_state, fuel_level_perc, fuel_level_litres, total_fuel,
             engine_speed, engine_total_hours,
             fix_time, server_time, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            record["device_id"],
            record["registration"],
            record.get("mileage_gps"),
            record.get("total_distance"),
            record.get("mileage_display"),
            record.get("latitude"),
            record.get("longitude"),
            record.get("speed"),
            record.get("speed_can"),
            record.get("course"),
            record.get("ignition_state"),
            record.get("fuel_level_perc"),
            record.get("fuel_level_litres"),
            record.get("total_fuel"),
            record.get("engine_speed"),
            record.get("engine_total_hours"),
            record.get("fix_time"),
            record.get("server_time"),
            datetime.now(timezone.utc).isoformat(),
        ))
        return True
    except sqlite3.IntegrityError:
        return False


def extract_registration_plate(device_name):
    """Extract the registration plate from a device name.
    
    Device names follow the pattern: '{description} - {plate}'
    e.g., 'Master - WE7J513' → 'WE7J513'
          'IVECO/IGLOPOL 70C18 - WND3988F' → 'WND3988F'
          ' - WU9476R' → 'WU9476R'
    """
    if not device_name:
        return "Unknown"
    if " - " in device_name:
        plate = device_name.rsplit(" - ", 1)[-1].strip()
        return plate if plate else device_name.strip()
    return device_name.strip()


# ==============================
# CORE PROCESSING LOGIC
# ==============================

def process_data(devices, positions):
    """Process devices and extended position data, storing mileage and telemetry."""
    logger.info("Processing and matching data...")

    # Build device lookup: id → device info
    device_map = {}
    for d in devices:
        if not isinstance(d, dict):
            logger.warning(f"Skipping non-dict device item: {type(d).__name__} = {str(d)[:100]}")
            continue
        
        # Support both 'id' and 'deviceId' field names
        did = d.get("id") or d.get("deviceId")
        if did is not None:
            full_name = d.get("name") or d.get("deviceName") or "Unknown"
            plate = extract_registration_plate(full_name)
            device_map[str(did)] = {
                "name": full_name,
                "plate": plate,
                "groupId": d.get("groupId"),
                "status": d.get("status"),
                "lastUpdate": d.get("lastUpdate"),
            }

    synced = 0
    skipped = 0

    with get_db() as conn:
        # First, upsert all devices
        for did, info in device_map.items():
            upsert_device(
                conn,
                device_id=did,
                registration=info["plate"],
                device_name=info["name"],
                group_id=info.get("groupId"),
                status=info.get("status"),
            )

        # Then process extended positions and insert mileage
        for pos in positions:
            try:
                device_id = pos.get("deviceId")
                
                # Handle new dateTime dict or old fixTime string
                dt = pos.get("dateTime")
                if isinstance(dt, dict):
                    # Convert {year, month, day, hour, minute, seconds, timezone} to ISO string
                    try:
                        fix_time = f"{dt.get('year')}-{dt.get('month'):02d}-{dt.get('day'):02d}T{dt.get('hour'):02d}:{dt.get('minute'):02d}:{dt.get('seconds'):02d}Z"
                    except (TypeError, ValueError):
                        fix_time = str(dt)
                    server_time = fix_time  # Fallback
                else:
                    fix_time = pos.get("fixTime") or pos.get("dateTime")
                    server_time = pos.get("serverTime") or fix_time

                if not device_id or not fix_time:
                    logger.debug(f"Skipping position: Missing deviceId ({device_id}) or fixTime ({fix_time})")
                    skipped += 1
                    continue

                # Handle coordinate nesting
                lat = pos.get("latitude")
                lon = pos.get("longitude")
                if "coordinate" in pos and isinstance(pos["coordinate"], dict):
                    lat = pos["coordinate"].get("latitude")
                    lon = pos["coordinate"].get("longitude")

                # --- Extended fields from positionsextended endpoint ---
                # totaldistance is in meters from the extended API
                total_distance = pos.get("totaldistance")
                # mileagegps is in km from the extended API
                mileage_gps = pos.get("mileagegps")

                # Fallback: check nested attributes (for compatibility)
                if total_distance is None and mileage_gps is None:
                    attrs = pos.get("attributes", {})
                    mileage_gps = attrs.get("mileageGPS") or attrs.get("mileagegps")
                    total_distance = attrs.get("totalDistance") or attrs.get("totaldistance")

                # Use best available mileage value (convert meters → km)
                mileage_display = None
                if total_distance is not None:
                    mileage_display = round(float(total_distance) / 1000.0, 2)
                elif mileage_gps is not None:
                    mileage_display = round(float(mileage_gps), 2)

                # Fuel and engine data from extended endpoint
                fuel_level_perc = pos.get("fuellevelperc")
                fuel_level_litres = pos.get("fuellevellitres")
                total_fuel = pos.get("totalfuel")
                engine_speed = pos.get("enginespeed")
                engine_total_hours = pos.get("enginetotalhours")
                speed_can = pos.get("speedcan")
                ignition_state = pos.get("ignitionState")

                device_info = device_map.get(str(device_id), {})
                registration = device_info.get("plate", "Unknown")

                record = {
                    "device_id": str(device_id),
                    "registration": registration,
                    "mileage_gps": float(mileage_gps) if mileage_gps is not None else None,
                    "total_distance": float(total_distance) if total_distance is not None else None,
                    "mileage_display": mileage_display,
                    "latitude": lat,
                    "longitude": lon,
                    "speed": pos.get("speed"),
                    "speed_can": float(speed_can) if speed_can is not None else None,
                    "course": pos.get("course") or pos.get("heading"),
                    "ignition_state": ignition_state,
                    "fuel_level_perc": float(fuel_level_perc) if fuel_level_perc is not None else None,
                    "fuel_level_litres": float(fuel_level_litres) if fuel_level_litres is not None else None,
                    "total_fuel": float(total_fuel) if total_fuel is not None else None,
                    "engine_speed": float(engine_speed) if engine_speed is not None else None,
                    "engine_total_hours": float(engine_total_hours) if engine_total_hours is not None else None,
                    "fix_time": fix_time,
                    "server_time": server_time,
                }

                inserted = insert_mileage(conn, record)
                if inserted:
                    synced += 1
                    mileage_str = f"{mileage_display} km" if mileage_display is not None else "no mileage"
                    fuel_str = f", fuel: {fuel_level_perc}%" if fuel_level_perc is not None else ""
                    fuel_str += f" ({fuel_level_litres}L)" if fuel_level_litres is not None else ""
                    logger.info(
                        f"SYNCED: {registration} (ID:{device_id}) → {mileage_str}{fuel_str}"
                    )
                else:
                    skipped += 1
                    logger.debug(
                        f"SKIPPED (duplicate): {registration} at {fix_time}"
                    )

            except Exception as e:
                skipped += 1
                logger.error(f"Processing error for position {pos.get('deviceId', '?')}: {e}")
                logger.debug(traceback.format_exc())

        conn.commit()

    logger.info(f"Processing complete — Synced: {synced}, Skipped: {skipped}")
    return synced, skipped


# ==============================
# MAIN SYNC FUNCTION
# ==============================

def run_sync():
    """Execute a full mileage sync cycle."""
    global sync_state

    if sync_state["running"]:
        logger.warning("Sync already running, skipping.")
        return

    sync_state["running"] = True
    sync_state["last_status"] = "running"
    sync_state["last_error"] = None
    started_at = datetime.now(timezone.utc).isoformat()

    try:
        logger.info("=" * 50)
        logger.info("MILEAGE SYNC STARTED")
        logger.info("=" * 50)

        init_db()

        # Fetch data from API
        devices = fetch_devices()
        sync_state["devices_fetched"] = len(devices)

        # Use extended positions endpoint for mileage/fuel data
        positions = fetch_positions_extended()
        sync_state["positions_fetched"] = len(positions)

        # Process and store
        synced, skipped = process_data(devices, positions)
        sync_state["records_synced"] = synced
        sync_state["records_skipped"] = skipped

        completed_at = datetime.now(timezone.utc).isoformat()

        # Log sync to database
        with get_db() as conn:
            conn.execute("""
                INSERT INTO sync_log
                (started_at, completed_at, status, devices_count,
                 positions_count, records_synced, records_skipped)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                started_at, completed_at, "success",
                len(devices), len(positions), synced, skipped,
            ))
            conn.commit()

        sync_state["last_status"] = "success"
        sync_state["last_run"] = completed_at
        logger.info("MILEAGE SYNC COMPLETED SUCCESSFULLY")
        logger.info("=" * 50 + "\n")

    except Exception as e:
        error_msg = f"{type(e).__name__}: {str(e)}"
        sync_state["last_status"] = "error"
        sync_state["last_error"] = error_msg
        sync_state["last_run"] = datetime.now(timezone.utc).isoformat()
        logger.error(f"SYNC FAILED: {error_msg}")
        logger.error(traceback.format_exc())

        # Log failed sync
        try:
            with get_db() as conn:
                conn.execute("""
                    INSERT INTO sync_log
                    (started_at, completed_at, status, error)
                    VALUES (?, ?, ?, ?)
                """, (
                    started_at,
                    datetime.now(timezone.utc).isoformat(),
                    "error",
                    error_msg,
                ))
                conn.commit()
        except Exception:
            pass

    finally:
        sync_state["running"] = False


# ==============================
# FASTAPI APPLICATION
# ==============================

app = FastAPI(
    title="Atlas GPS Mileage Sync",
    description="Phase 1 MVP — Manual mileage sync from Atlas GPS API",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Sync Trigger ---

@app.post("/run-sync")
def trigger_sync():
    """Trigger a mileage sync in the background."""
    if sync_state["running"]:
        return JSONResponse(
            status_code=409,
            content={"status": "error", "message": "Sync already in progress"},
        )
    threading.Thread(target=run_sync, daemon=True).start()
    return {"status": "started", "message": "Mileage sync started"}


# --- Sync Status ---

@app.get("/status")
def get_status():
    """Get current sync status and last run info."""
    return sync_state


# --- Device List ---

@app.get("/devices")
def get_devices():
    """Get all stored devices with registration plates."""
    init_db()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM devices ORDER BY registration"
        ).fetchall()
        return [dict(r) for r in rows]


# --- Latest Mileage Per Vehicle ---

@app.get("/mileage")
def get_latest_mileage():
    """Get the latest mileage reading for each vehicle."""
    init_db()
    with get_db() as conn:
        rows = conn.execute("""
            SELECT
                m.device_id,
                m.registration,
                m.mileage_display AS mileage_km,
                m.mileage_gps,
                m.total_distance,
                m.latitude,
                m.longitude,
                m.speed,
                m.fix_time,
                m.created_at
            FROM mileage_logs m
            INNER JOIN (
                SELECT device_id, MAX(fix_time) AS max_fix
                FROM mileage_logs
                GROUP BY device_id
            ) latest ON m.device_id = latest.device_id
                    AND m.fix_time = latest.max_fix
            ORDER BY m.registration
        """).fetchall()
        return [dict(r) for r in rows]


# --- Mileage History ---

@app.get("/mileage/history")
def get_mileage_history(
    device_id: str = Query(None, description="Filter by device ID"),
    limit: int = Query(200, description="Max records to return"),
):
    """Get mileage history log, optionally filtered by device."""
    init_db()
    with get_db() as conn:
        if device_id:
            rows = conn.execute(
                "SELECT * FROM mileage_logs WHERE device_id = ? "
                "ORDER BY fix_time DESC LIMIT ?",
                (device_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM mileage_logs ORDER BY fix_time DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]


# --- CSV Export ---

@app.get("/export/csv")
def export_csv():
    """Download latest mileage data as CSV."""
    init_db()
    with get_db() as conn:
        rows = conn.execute("""
            SELECT
                m.registration,
                m.device_id,
                m.mileage_display AS mileage_km,
                m.total_distance AS total_distance_m,
                m.latitude,
                m.longitude,
                m.speed,
                m.fix_time,
                m.created_at
            FROM mileage_logs m
            INNER JOIN (
                SELECT device_id, MAX(fix_time) AS max_fix
                FROM mileage_logs
                GROUP BY device_id
            ) latest ON m.device_id = latest.device_id
                    AND m.fix_time = latest.max_fix
            ORDER BY m.registration
        """).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    if rows:
        writer.writerow(rows[0].keys())
        for row in rows:
            writer.writerow(tuple(row))
    output.seek(0)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"mileage_export_{timestamp}.csv"

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# --- JSON Export ---

@app.get("/export/json")
def export_json():
    """Download latest mileage data as JSON."""
    init_db()
    with get_db() as conn:
        rows = conn.execute("""
            SELECT
                m.registration,
                m.device_id,
                m.mileage_display AS mileage_km,
                m.total_distance AS total_distance_m,
                m.latitude,
                m.longitude,
                m.speed,
                m.fix_time,
                m.created_at
            FROM mileage_logs m
            INNER JOIN (
                SELECT device_id, MAX(fix_time) AS max_fix
                FROM mileage_logs
                GROUP BY device_id
            ) latest ON m.device_id = latest.device_id
                    AND m.fix_time = latest.max_fix
            ORDER BY m.registration
        """).fetchall()

    data = [dict(r) for r in rows]
    content = json.dumps(data, indent=2)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"mileage_export_{timestamp}.json"

    return StreamingResponse(
        iter([content]),
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# --- Sync History Log ---

@app.get("/sync-history")
def get_sync_history(limit: int = Query(20)):
    """Get recent sync execution history."""
    init_db()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM sync_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


# --- Recent Logs ---

@app.get("/logs")
def get_logs(lines: int = Query(50, description="Number of recent log lines")):
    """Get recent log file entries."""
    try:
        if not os.path.exists(LOG_FILE):
            return {"logs": []}
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            all_lines = f.readlines()
        return {"logs": all_lines[-lines:]}
    except Exception as e:
        return {"logs": [], "error": str(e)}


# ==============================
# DASHBOARD (Serve index.html)
# ==============================

@app.get("/", include_in_schema=False)
def serve_dashboard():
    """Serve the dashboard UI."""
    html_path = Path(__file__).parent / "index.html"
    return FileResponse(html_path, media_type="text/html")


# ==============================
# STARTUP
# ==============================

@app.on_event("startup")
def on_startup():
    """Initialize database on server start."""
    init_db()
    logger.info("Atlas GPS Mileage Sync server started.")
    logger.info("Dashboard: http://localhost:8090")
    logger.info("API Docs:  http://localhost:8090/docs")