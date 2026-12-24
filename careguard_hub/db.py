import json
import sqlite3
from datetime import datetime
from pathlib import Path
import numpy as np
import pandas as pd

DB_PATH = Path(__file__).parent / "careguard.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mrn TEXT UNIQUE NOT NULL,
            national_id TEXT NOT NULL,
            full_name TEXT NOT NULL,
            dob TEXT,
            sex TEXT,
            blood_type TEXT,
            height_cm REAL,
            weight_kg REAL,
            conditions TEXT,
            allergies TEXT,
            medications TEXT,
            doctor_name TEXT,
            doctor_email TEXT,
            emergency_contact TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS telemetry (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER,
            ts TEXT NOT NULL,
            hr INTEGER,
            spo2 REAL,
            temp_c REAL,
            acc_g REAL,
            finger INTEGER,
            fall INTEGER,
            risk_score INTEGER,
            FOREIGN KEY (patient_id) REFERENCES patients(id)
        );

        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER,
            ts TEXT NOT NULL,
            severity TEXT NOT NULL,
            metric TEXT NOT NULL,
            message TEXT NOT NULL,
            acknowledged INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS ble_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            target_name TEXT DEFAULT 'SmartBand-XIAO',
            target_address TEXT DEFAULT '',
            status TEXT DEFAULT 'Disconnected',
            last_seen TEXT DEFAULT '',
            scan_requested INTEGER DEFAULT 0,
            disconnect_requested INTEGER DEFAULT 0,
            scanned_devices TEXT DEFAULT '[]',
            active_patient_id INTEGER
        );

        -- Team Slot: Arduino Pill Dispenser (ready for integration)
        CREATE TABLE IF NOT EXISTS pill_slots (
            slot_number INTEGER PRIMARY KEY,
            medication_name TEXT DEFAULT 'Unassigned',
            dosage TEXT DEFAULT '-',
            pills_remaining INTEGER DEFAULT 0,
            schedule_times TEXT DEFAULT '08:00, 20:00',
            enabled INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS pill_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER,
            slot_number INTEGER,
            medication_name TEXT,
            quantity INTEGER,
            status TEXT,
            ts TEXT NOT NULL
        );
        """)
        conn.execute("INSERT OR IGNORE INTO ble_state (id) VALUES (1);")
        for slot in (1, 2, 3):
            conn.execute(
                "INSERT OR IGNORE INTO pill_slots (slot_number) VALUES (?);",
                (slot,),
            )


# ---------------- Patient Helpers ----------------
def register_patient(data: dict) -> int:
    now = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO patients (
                mrn, national_id, full_name, dob, sex, blood_type,
                height_cm, weight_kg, conditions, allergies, medications,
                doctor_name, doctor_email, emergency_contact, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["mrn"], data["national_id"], data["full_name"],
                data["dob"], data["sex"], data["blood_type"],
                data["height_cm"], data["weight_kg"], data["conditions"],
                data["allergies"], data["medications"], data["doctor_name"],
                data["doctor_email"], data["emergency_contact"], now,
            ),
        )
        pid = cur.lastrowid
        conn.execute("UPDATE ble_state SET active_patient_id = ? WHERE id = 1;", (pid,))
        return pid


def get_patients() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM patients ORDER BY id DESC;").fetchall()
        return [dict(r) for r in rows]


def set_active_patient(patient_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE ble_state SET active_patient_id = ? WHERE id = 1;", (patient_id,))


def get_active_patient() -> dict | None:
    with get_conn() as conn:
        st = conn.execute("SELECT active_patient_id FROM ble_state WHERE id = 1;").fetchone()
        if st and st["active_patient_id"]:
            row = conn.execute("SELECT * FROM patients WHERE id = ?;", (st["active_patient_id"],)).fetchone()
            if row:
                return dict(row)
        row = conn.execute("SELECT * FROM patients ORDER BY id DESC LIMIT 1;").fetchone()
        return dict(row) if row else None


# ---------------- BLE State Helpers ----------------
def get_ble_state() -> dict:
    with get_conn() as conn:
        row = dict(conn.execute("SELECT * FROM ble_state WHERE id = 1;").fetchone())
        row["scanned_devices"] = json.loads(row["scanned_devices"] or "[]")
        return row


def update_ble_state(**kwargs):
    if "scanned_devices" in kwargs and not isinstance(kwargs["scanned_devices"], str):
        kwargs["scanned_devices"] = json.dumps(kwargs["scanned_devices"])
    cols = ", ".join(f"{k} = ?" for k in kwargs)
    vals = list(kwargs.values())
    with get_conn() as conn:
        conn.execute(f"UPDATE ble_state SET {cols} WHERE id = 1;", vals)


# ---------------- Clinical Rules & Telemetry ----------------
def evaluate_clinical_risk(hr: int, spo2: float, temp_c: float, finger: bool, fall: bool):
    score = 0
    alerts = []

    if fall:
        score += 3
        alerts.append(("CRITICAL", "Motion/IMU", "High-G impact / potential fall detected (>2.5g)."))

    if finger and hr > 0:
        if hr < 50 or hr > 120:
            score += 2
            alerts.append(("HIGH", "Heart Rate", f"Abnormal pulse detected: {hr} BPM."))
        elif hr < 55 or hr > 105:
            score += 1

    if finger and spo2 > 0:
        if spo2 < 92.0:
            score += 3
            alerts.append(("CRITICAL", "SpO2", f"Low blood oxygen saturation: {spo2:.1f}%."))
        elif spo2 < 95.0:
            score += 1
            alerts.append(("MODERATE", "SpO2", f"Borderline SpO2 reading: {spo2:.1f}%."))

    if temp_c > 15.0:  # Ignore uncalibrated/disconnected sentinel values
        if temp_c >= 37.8:
            score += 2
            alerts.append(("HIGH", "Temperature", f"Elevated skin temperature: {temp_c:.2f} °C."))
        elif temp_c <= 31.0:
            score += 1

    return score, alerts


def insert_telemetry(hr: int, spo2: float, temp_c: float, acc_g: float, finger: bool, fall: bool):
    now = datetime.now().isoformat(timespec="seconds")
    patient = get_active_patient()
    pid = patient["id"] if patient else None
    risk_score, alerts = evaluate_clinical_risk(hr, spo2, temp_c, finger, fall)

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO telemetry (patient_id, ts, hr, spo2, temp_c, acc_g, finger, fall, risk_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (pid, now, hr, spo2, temp_c, acc_g, int(finger), int(fall), risk_score),
        )
        for sev, metric, msg in alerts:
            # Avoid spamming identical alerts every second (cooldown: 30s)
            recent = conn.execute(
                """
                SELECT id FROM alerts
                WHERE metric = ? AND ts >= datetime('now', 'localtime', '-30 seconds')
                LIMIT 1
                """,
                (metric,),
            ).fetchone()
            if not recent:
                conn.execute(
                    "INSERT INTO alerts (patient_id, ts, severity, metric, message) VALUES (?, ?, ?, ?, ?)",
                    (pid, now, sev, metric, msg),
                )


def get_telemetry_df(patient_id: int | None, limit: int = 300) -> pd.DataFrame:
    with get_conn() as conn:
        if patient_id is not None:
            df = pd.read_sql_query(
                "SELECT * FROM telemetry WHERE patient_id = ? ORDER BY id DESC LIMIT ?",
                conn,
                params=(patient_id, limit),
            )
        else:
            df = pd.read_sql_query(
                "SELECT * FROM telemetry ORDER BY id DESC LIMIT ?",
                conn,
                params=(limit,),
            )
    if not df.empty:
        df["ts"] = pd.to_datetime(df["ts"])
        df = df.sort_values("ts").reset_index(drop=True)
    return df


def get_recent_alerts(patient_id: int | None, limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        if patient_id is not None:
            rows = conn.execute(
                "SELECT * FROM alerts WHERE patient_id = ? ORDER BY id DESC LIMIT ?",
                (patient_id, limit),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def acknowledge_alerts():
    with get_conn() as conn:
        conn.execute("UPDATE alerts SET acknowledged = 1 WHERE acknowledged = 0;")


# ---------------- Scientific Short-Term Forecaster ----------------
def forecast_metric(df: pd.DataFrame, col: str, horizon_points: int = 20, step_seconds: int = 30):
    """Damped linear trend + 95% confidence band over recent valid samples."""
    valid = df.copy()
    if col in ("hr", "spo2"):
        valid = valid[(valid["finger"] == 1) & (valid[col] > 0)]
    elif col == "temp_c":
        valid = valid[valid[col] > 15.0]

    if len(valid) < 10:
        return None

    tail = valid.tail(60)
    y = tail[col].astype(float).values
    x = np.arange(len(y), dtype=float)

    # Exponentially weighted linear fit (recent values carry slightly more weight)
    weights = np.exp(np.linspace(-1.0, 0.0, len(y)))
    slope, intercept = np.polyfit(x, y, 1, w=weights)
    fitted = slope * x + intercept
    resid_std = max(float(np.std(y - fitted)), 0.15)

    # Damped projection so trends don't explode linearly over the horizon
    last_val = float(pd.Series(y).ewm(span=8).mean().iloc[-1])
    last_ts = tail["ts"].iloc[-1]
    future_ts = [last_ts + pd.Timedelta(seconds=step_seconds * (i + 1)) for i in range(horizon_points)]

    preds, upper, lower = [], [], []
    damping = 0.88
    cum_slope = 0.0
    for i in range(horizon_points):
        cum_slope += slope * (damping ** i)
        p = last_val + cum_slope
        if col == "spo2":
            p = float(np.clip(p, 70.0, 100.0))
        elif col == "hr":
            p = float(np.clip(p, 35.0, 210.0))
        spread = 1.96 * resid_std * np.sqrt(1 + (i + 1) / 10.0)
        preds.append(p)
        upper.append(min(100.0, p + spread) if col == "spo2" else p + spread)
        lower.append(max(0.0, p - spread))

    return pd.DataFrame({"ts": future_ts, "pred": preds, "upper": upper, "lower": lower}), slope


# ---------------- Team Dispenser API (For Teammates) ----------------
def get_pill_slots() -> list[dict]:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM pill_slots ORDER BY slot_number;").fetchall()]


def log_pill_event(patient_id: int, slot_number: int, medication_name: str, quantity: int, status: str = "DISPENSED"):
    """Call this function from the Arduino serial handler when the pill dispenser is ready."""
    now = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO pill_logs (patient_id, slot_number, medication_name, quantity, status, ts) VALUES (?, ?, ?, ?, ?, ?)",
            (patient_id, slot_number, medication_name, quantity, status, now),
        )
        conn.execute(
            "UPDATE pill_slots SET pills_remaining = MAX(0, pills_remaining - ?) WHERE slot_number = ?",
            (quantity, slot_number),
        )
