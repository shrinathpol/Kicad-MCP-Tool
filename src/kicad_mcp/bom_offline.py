from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

from .settings import load_settings


def create_sample_offline_parts_db(db_path: Path) -> Path:
    """Create a small local SQLite LCSC/JLCPCB parts snapshot (for testing or bootstrapping)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS components (
                lcsc TEXT PRIMARY KEY,
                mpn TEXT NOT NULL,
                manufacturer TEXT NOT NULL,
                package TEXT NOT NULL,
                description TEXT NOT NULL,
                basic INTEGER NOT NULL DEFAULT 0,
                stock INTEGER NOT NULL DEFAULT 0,
                price_usd REAL NOT NULL DEFAULT 0.0
            )
            """
        )
        rows = [
            ("C25804", "0603WAF1002T5E", "UNI-ROYAL", "0603", "10k Ohm 1% 0.1W Thick Film Resistor", 1, 500000, 0.0012),
            ("C14663", "CL10B104KB8NNNC", "Samsung", "0603", "100nF 50V X7R 10% MLCC Capacitor", 1, 900000, 0.0021),
            ("C19702", "CL31A106KBHNNNE", "Samsung", "1206", "10uF 50V X5R 10% Bulk MLCC Capacitor", 1, 250000, 0.015),
            ("C8678", "SS34", "MDD", "SMA/SMB", "3A 40V Schottky Barrier Diode SMB", 1, 180000, 0.025),
            ("C7519", "USBLC6-2SC6", "STMicroelectronics", "SOT-23-6", "USB 2.0 ESD Protection Diode Array", 1, 120000, 0.095),
            ("C82899", "ESP32-WROOM-32E-N4", "Espressif", "Module", "2.4GHz Wi-Fi + BLE 4MB Flash MCU Module", 0, 45000, 2.35),
        ]
        conn.executemany(
            """
            INSERT OR REPLACE INTO components
            (lcsc, mpn, manufacturer, package, description, basic, stock, price_usd)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


def lookup_offline_part(
    query: str,
    *,
    db_path: str | None = None,
    basic_only: bool = False,
    max_results: int = 10,
) -> dict[str, Any]:
    """Search a local offline SQLite parts catalog (JLCPCB/LCSC snapshot) with zero network calls."""
    cleaned_query = query.strip()
    if not cleaned_query:
        raise ValueError("query must not be empty.")

    configured = (db_path or "").strip()
    if not configured:
        settings = load_settings()
        configured = str(settings.get("connectors", {}).get("lcsc_offline_db_path") or "").strip()

    if not configured:
        return {
            "ok": False,
            "offline": True,
            "configured": False,
            "results": [],
            "hint": (
                "No offline LCSC/JLCPCB SQLite database is configured. "
                "Set 'Offline LCSC/JLCPCB DB' in Settings -> BOM / Parts APIs."
            ),
        }

    path = Path(configured).expanduser().resolve()
    if not path.is_file():
        return {
            "ok": False,
            "offline": True,
            "configured": True,
            "db_path": str(path),
            "results": [],
            "error": f"Offline parts SQLite file not found: {path}",
        }

    limit = max(1, min(50, int(max_results)))
    like_pat = f"%{cleaned_query}%"
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        table = "components" if "components" in tables else ("parts" if "parts" in tables else None)
        if table is None:
            return {
                "ok": False,
                "offline": True,
                "db_path": str(path),
                "results": [],
                "error": f"No 'components' or 'parts' table found in {path}. Tables: {sorted(tables)}",
            }

        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        search_cols = [c for c in ("lcsc", "mpn", "manufacturer", "package", "description") if c in cols]
        if not search_cols:
            return {
                "ok": False,
                "offline": True,
                "db_path": str(path),
                "results": [],
                "error": f"Table '{table}' does not contain recognizable part columns.",
            }

        where_clauses = ["(" + " OR ".join(f"{c} LIKE ?" for c in search_cols) + ")"]
        params: list[Any] = [like_pat] * len(search_cols)
        if basic_only and "basic" in cols:
            where_clauses.append("basic = 1")

        order_by = "ORDER BY basic DESC, stock DESC" if {"basic", "stock"}.issubset(cols) else ""
        sql = f"SELECT * FROM {table} WHERE {' AND '.join(where_clauses)} {order_by} LIMIT ?"
        params.append(limit)
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()

    return {
        "ok": True,
        "offline": True,
        "db_path": str(path),
        "query": cleaned_query,
        "match_count": len(rows),
        "results": rows,
    }
