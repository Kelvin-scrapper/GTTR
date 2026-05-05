"""
GTTR mapper — India ICEGATE Gold Tariff Rate (Basic Customs Duty)
Frequency: Daily (weekdays)

Output format (AfricaAI 2-header-row):
  Row 0: codes        ["GTTR.BASCUSTDUTY.B"]
  Row 1: descriptions ["Basic Customs Duty"]
  Row 2+: data       YYYY-MM-DD | rate_value

Daily-append model: loads existing history, inserts/updates today's row,
returns sorted DataFrame. Values are percentages (e.g. 10 = 10% BCD).
"""

import os
import sys

import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

COLUMN_HEADERS = {
    "codes":        [None, "GTTR.BASCUSTDUTY.B"],
    "descriptions": [None, "Basic Customs Duty"],
}

_N_COLS = len(COLUMN_HEADERS["codes"])  # 2 (None + 1 series)


def parse_value(raw) -> float | None:
    """Convert a cell value to float, or None."""
    if raw is None:
        return None
    try:
        s = str(raw).replace("%", "").replace(",", "").strip()
        if s in ("nan", "None", ""):
            return None
        return float(s)
    except (ValueError, TypeError):
        return None


def map_to_output(scraped: dict, existing_path: str = None) -> pd.DataFrame:
    """
    Append today's scraped BCD rate to existing history.

    scraped       : {"date": "YYYY-MM-DD", "bcd_rate": float}
    existing_path : path to most recent GTTR_DATA_*.xlsx (optional)

    Returns AfricaAI 2-header-row DataFrame.
    """
    # ── Load existing data ───────────────────────────────────────────────────
    existing_rows: dict[str, list] = {}  # date_str → [bcd_rate]

    if existing_path and os.path.exists(existing_path):
        ex = pd.read_excel(existing_path, header=None)
        for i in range(2, len(ex)):
            row = ex.iloc[i]
            d = str(row[0]).strip()
            if "00:00:00" in d:
                d = d.replace(" 00:00:00", "")
            if d in ("nan", "None", ""):
                continue
            val = parse_value(row[1] if len(row) > 1 else None)
            existing_rows[d] = [val]
        print(f"[mapper] Loaded {len(existing_rows)} existing rows")
    else:
        print("[mapper] No existing data — starting fresh")

    # ── Merge scraped value ──────────────────────────────────────────────────
    if scraped and "date" in scraped and "bcd_rate" in scraped:
        eff_date = scraped["date"]
        bcd_rate = scraped["bcd_rate"]
        if eff_date in existing_rows:
            print(f"[mapper] Updating existing row for {eff_date}: {bcd_rate}")
        else:
            print(f"[mapper] Appending new row for {eff_date}: {bcd_rate}")
        existing_rows[eff_date] = [bcd_rate]
    else:
        print("[mapper] No new data to merge")

    # ── Build output DataFrame ───────────────────────────────────────────────
    sorted_dates = sorted(existing_rows.keys())
    data_rows = [[d] + existing_rows[d] for d in sorted_dates]

    output_rows = [COLUMN_HEADERS["codes"], COLUMN_HEADERS["descriptions"]] + data_rows
    return pd.DataFrame(output_rows)


def build_metadata_rows() -> list[dict]:
    """Return metadata rows for the META xlsx file."""
    return [
        {
            "CODE": "GTTR.BASCUSTDUTY.B",
            "DESCRIPTION": "Basic Customs Duty",
            "DATASET": "GTTR",
            "SOURCE": "Indian Customs EDI System (ICEGATE) — CBIC",
            "FREQUENCY": "Weekdaily",
            "UNIT": "%",
            "NEXT_RELEASE_DATE": "",
        }
    ]
