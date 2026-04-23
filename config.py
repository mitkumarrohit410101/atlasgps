# ==============================
# ATLAS GPS — Configuration
# ==============================
# Centralized configuration for API endpoints, credentials, and settings.
# In production, replace hardcoded values with environment variables.

import os

# --- API Configuration ---
API_BASE_URL = os.getenv("ATLAS_API_BASE", "https://gps2.logisat.pl/atlas/interlogis2")
API_PASSWORD = os.getenv("ATLAS_API_PASSWORD", "time2025")

DEVICES_API = f"{API_BASE_URL}/devices?password={API_PASSWORD}"
POSITIONS_API = f"{API_BASE_URL}/positions?password={API_PASSWORD}"
POSITIONS_EXTENDED_API = f"{API_BASE_URL}/positionsextended?password={API_PASSWORD}&generator=1"

# --- Database ---
DB_NAME = os.getenv("ATLAS_DB_NAME", "mileage.db")

# --- Logging ---
LOG_FILE = "app.log"
LOG_LEVEL = os.getenv("ATLAS_LOG_LEVEL", "INFO")

# --- Export ---
EXPORT_DIR = os.getenv("ATLAS_EXPORT_DIR", "exports")
