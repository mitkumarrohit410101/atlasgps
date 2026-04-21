"""
Atlas GPS Mileage Sync — Server Runner
=======================================
Start with: python run.py
Dashboard: http://localhost:8000
Trigger sync: http://localhost:8000/run-sync (POST)
"""

import uvicorn

if __name__ == "__main__":
    print("\n" + "=" * 50)
    print("  Atlas GPS Mileage Sync — Phase 1 MVP")
    print("=" * 50)
    print("  Dashboard :  http://localhost:8080")
    print("  API Docs  :  http://localhost:8080/docs")
    print("=" * 50 + "\n")

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8090,
        reload=True,
    )
