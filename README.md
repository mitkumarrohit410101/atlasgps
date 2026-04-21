# Atlas GPS Mileage Sync — Phase 1 (Local Script MVP)

## Overview

Local script that connects to the Atlas GPS API, retrieves vehicle mileage data on demand, and stores/logs results in SQLite. Manual trigger via dashboard button or API endpoint.

---

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Start the Server

```bash
python run.py
```

### 3. Open the Dashboard

Navigate to **http://localhost:8000** and open `index.html` in your browser.

Or trigger via the API:

```bash
curl -X POST http://localhost:8000/run-sync
```

---

## Project Structure

```
atlas_gps/
├── main.py             # Core application (API, DB, sync logic)
├── config.py           # Configuration (API URLs, credentials)
├── run.py              # Server runner
├── index.html          # Dashboard UI
├── requirements.txt    # Python dependencies
├── mileage.db          # SQLite database (auto-created)
├── app.log             # Execution log file
└── README.md           # This file
```

---

## API Endpoints

| Method | Endpoint           | Description                        |
|--------|--------------------|------------------------------------|
| POST   | `/run-sync`        | Trigger a mileage sync             |
| GET    | `/status`          | Current sync status                |
| GET    | `/devices`         | All stored devices                 |
| GET    | `/mileage`         | Latest mileage per vehicle         |
| GET    | `/mileage/history` | Full mileage history log           |
| GET    | `/export/csv`      | Download CSV export                |
| GET    | `/export/json`     | Download JSON export               |
| GET    | `/sync-history`    | Sync execution history             |
| GET    | `/logs`            | Recent log entries                 |
| GET    | `/docs`            | Interactive API documentation      |

---

## Data Fields Captured

### Priority Fields
- **Registration Plate** — Primary business connector
- **Vehicle ID** — Atlas device identifier
- **Mileage (km)** — Converted from totalDistance / mileageGPS

### Additional Fields
- Latitude / Longitude
- Speed
- Course (heading)
- Fix Time (GPS timestamp)
- Server Time
- Device Status

---

## Configuration

Edit `config.py` or set environment variables:

| Variable              | Description           | Default                    |
|-----------------------|-----------------------|----------------------------|
| `ATLAS_API_BASE`      | API base URL          | `https://gps2.logisat.pl/atlas/interlogis2` |
| `ATLAS_API_PASSWORD`  | API password          | `time2025`                 |
| `ATLAS_DB_NAME`       | SQLite database file  | `mileage.db`               |
| `ATLAS_LOG_LEVEL`     | Logging level         | `INFO`                     |
| `ATLAS_EXPORT_DIR`    | Export directory      | `exports`                  |

---

## Database Schema

### `devices` — Vehicle master data
| Column       | Type | Description              |
|--------------|------|--------------------------|
| device_id    | TEXT | Primary key              |
| registration | TEXT | Registration plate       |
| device_name  | TEXT | Vehicle name             |
| group_id     | TEXT | Group identifier         |
| status       | TEXT | Device status            |
| updated_at   | TEXT | Last update timestamp    |

### `mileage_logs` — Mileage history
| Column          | Type    | Description              |
|-----------------|---------|--------------------------|
| device_id       | TEXT    | Foreign key to devices   |
| registration    | TEXT    | Registration plate       |
| mileage_gps     | REAL    | Raw GPS mileage          |
| total_distance  | REAL    | Total distance (meters)  |
| mileage_display | REAL    | Converted mileage (km)   |
| latitude        | REAL    | GPS latitude             |
| longitude       | REAL    | GPS longitude            |
| speed           | REAL    | Current speed            |
| fix_time        | TEXT    | GPS timestamp            |
| created_at      | TEXT    | Record creation time     |

### `sync_log` — Execution history
| Column          | Type    | Description              |
|-----------------|---------|--------------------------|
| started_at      | TEXT    | Sync start time          |
| completed_at    | TEXT    | Sync end time            |
| status          | TEXT    | success / error          |
| records_synced  | INTEGER | Records inserted         |
| records_skipped | INTEGER | Duplicates skipped       |
| error           | TEXT    | Error message if failed  |

---

## Success Criteria ✅

- [x] Script connects to Atlas GPS API
- [x] Vehicle list retrieved
- [x] Mileage data retrieved accurately
- [x] Registration + Vehicle ID matched correctly
- [x] Output saved locally (SQLite)
- [x] Execution logs maintained
- [x] Manual run on click/command
- [x] CSV / JSON export available
- [x] Ready for Phase 2 automation / Jira integration

---

## Phase 2 (Future)

- Scheduled automatic sync (cron / task scheduler)
- Jira field updates
- Service triggers / automations
- Full production deployment
