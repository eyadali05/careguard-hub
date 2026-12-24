import time
from datetime import date, datetime
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import db

st.set_page_config(
    page_title="CareGuard | Clinical Telemetry Hub",
    page_icon="🩺",
    layout="wide",
    initial_sidebar_state="expanded",
)

db.init_db()

# ---------------- Clean Scientific Styling ----------------
st.markdown("""
<style>
    .metric-card {
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(148, 163, 184, 0.2);
        border-radius: 12px;
        padding: 14px 16px;
        margin-bottom: 10px;
    }
    .status-pill {
        display: inline-block;
        padding: 4px 10px;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 600;
    }
    .pill-ok { background: rgba(16, 185, 129, 0.18); color: #34d399; border: 1px solid #10b981; }
    .pill-warn { background: rgba(245, 158, 11, 0.18); color: #fbbf24; border: 1px solid #f59e0b; }
    .pill-err { background: rgba(239, 68, 68, 0.18); color: #f87171; border: 1px solid #ef4444; }
    .pill-muted { background: rgba(148, 163, 184, 0.15); color: #cbd5e1; border: 1px solid #64748b; }
</style>
""", unsafe_allow_html=True)


# ---------------- Helper: Scientific Plotly Chart ----------------
def make_vital_chart(df, col, title, unit, norm_low, norm_high, color, forecast_res=None, y_range=None):
    fig = go.Figure()

    # Normal physiological reference band
    fig.add_hrect(
        y0=norm_low, y1=norm_high,
        fillcolor="rgba(16, 185, 129, 0.10)",
        line_width=0,
        annotation_text="Normal Range",
        annotation_position="top left",
        annotation_font_size=10,
        annotation_font_color="#34d399",
    )

    plot_df = df.copy()
    if col in ("hr", "spo2"):
        plot_df = plot_df[(plot_df["finger"] == 1) & (plot_df[col] > 0)]
    elif col == "temp_c":
        plot_df = plot_df[plot_df[col] > 15.0]

    if not plot_df.empty:
        fig.add_trace(go.Scatter(
            x=plot_df["ts"], y=plot_df[col],
            mode="lines+markers",
            name="Measured",
            line=dict(color=color, width=2.4),
            marker=dict(size=4),
        ))

    if forecast_res is not None:
        fdf, _ = forecast_res
        fig.add_trace(go.Scatter(
            x=list(fdf["ts"]) + list(fdf["ts"])[::-1],
            y=list(fdf["upper"]) + list(fdf["lower"])[::-1],
            fill="toself",
            fillcolor="rgba(148, 163, 184, 0.16)",
            line=dict(color="rgba(255,255,255,0)"),
            hoverinfo="skip",
            name="95% Trend Band",
        ))
        fig.add_trace(go.Scatter(
            x=fdf["ts"], y=fdf["pred"],
            mode="lines",
            name="Short-Term Projection",
            line=dict(color=color, width=2, dash="dot"),
        ))

    fig.update_layout(
        title=dict(text=f"{title} ({unit})", font=dict(size=14)),
        height=290,
        margin=dict(l=10, r=10, t=38, b=10),
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(15, 23, 42, 0.35)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, font=dict(size=10)),
        yaxis=dict(range=y_range) if y_range else dict(),
    )
    return fig


# ---------------- Phone-Style Setup Wizard ----------------
def render_onboarding_wizard():
    st.title("🩺 CareGuard Hub — Initial Setup")
    st.caption("Configure patient official credentials and pair your SmartBand-XIAO.")

    if "wiz_step" not in st.session_state:
        st.session_state.wiz_step = 1
    if "wiz_data" not in st.session_state:
        st.session_state.wiz_data = {}

    step = st.session_state.wiz_step
    st.progress(step / 4, text=f"Step {step} of 4")

    if step == 1:
        st.subheader("1. Welcome to CareGuard")
        st.write(
            "This local Raspberry Pi hub continuously monitors heart rate, SpO2, skin temperature, "
            "and motion/fall events from the SmartBand-XIAO over Bluetooth Low Energy."
        )
        col1, col2, col3 = st.columns(3)
        col1.info("**Live Scientific Telemetry**\n\n1 Hz BLE ingestion with clinical reference ranges & short-term trend projection.")
        col2.info("**Clinical Reporting**\n\nExportable doctor summaries and rule-based early warning alerts.")
        col3.info("**Modular Expansion**\n\nBuilt-in slots ready for the Arduino Pill Dispenser and Nurse Shifa AI.")
        if st.button("Get Started →", type="primary", use_container_width=True):
            st.session_state.wiz_step = 2
            st.rerun()

    elif step == 2:
        st.subheader("2. Official Patient Credentials")
        with st.form("wiz_credentials"):
            c1, c2 = st.columns(2)
            full_name = c1.text_input("Full Legal Name *", value=st.session_state.wiz_data.get("full_name", ""))
            national_id = c2.text_input("National ID / IC / Passport *", value=st.session_state.wiz_data.get("national_id", ""))
            c3, c4, c5 = st.columns(3)
            mrn = c3.text_input("Medical Record No. (MRN) *", value=st.session_state.wiz_data.get("mrn", f"CG-{int(time.time()) % 100000}"))
            dob = c4.date_input("Date of Birth", value=date(1975, 1, 1), min_value=date(1920, 1, 1), max_value=date.today())
            sex = c5.selectbox("Biological Sex", ["Male", "Female", "Other"])
            blood_type = st.selectbox("Blood Type", ["Unknown", "A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"])

            b1, b2 = st.columns(2)
            back = b1.form_submit_button("← Back", use_container_width=True)
            nxt = b2.form_submit_button("Continue →", type="primary", use_container_width=True)

            if back:
                st.session_state.wiz_step = 1
                st.rerun()
            if nxt:
                if not full_name.strip() or not national_id.strip() or not mrn.strip():
                    st.error("Please fill in Full Name, National ID/Passport, and MRN.")
                else:
                    st.session_state.wiz_data.update({
                        "full_name": full_name.strip(),
                        "national_id": national_id.strip(),
                        "mrn": mrn.strip(),
                        "dob": dob.isoformat(),
                        "sex": sex,
                        "blood_type": blood_type,
                    })
                    st.session_state.wiz_step = 3
                    st.rerun()

    elif step == 3:
        st.subheader("3. Medical Profile & Care Team")
        with st.form("wiz_medical"):
            c1, c2 = st.columns(2)
            height_cm = c1.number_input("Height (cm)", min_value=50.0, max_value=240.0, value=170.0)
            weight_kg = c2.number_input("Weight (kg)", min_value=10.0, max_value=250.0, value=70.0)
            conditions = st.text_area("Chronic Conditions / Diagnosis", placeholder="e.g., Hypertension, Type 2 Diabetes")
            allergies = st.text_input("Known Allergies", placeholder="e.g., Penicillin, None")
            medications = st.text_area("Current Prescribed Medications", placeholder="e.g., Metformin 500mg BD, Amlodipine 5mg OD")

            c3, c4 = st.columns(2)
            doctor_name = c3.text_input("Assigned Physician Name", placeholder="Dr. Amina Rahman")
            doctor_email = c4.text_input("Physician Email", placeholder="doctor@clinic.org")
            emergency_contact = st.text_input("Emergency Contact (Name & Phone)", placeholder="Family member +60...")

            b1, b2 = st.columns(2)
            back = b1.form_submit_button("← Back", use_container_width=True)
            nxt = b2.form_submit_button("Continue to Band Pairing →", type="primary", use_container_width=True)

            if back:
                st.session_state.wiz_step = 2
                st.rerun()
            if nxt:
                st.session_state.wiz_data.update({
                    "height_cm": height_cm,
                    "weight_kg": weight_kg,
                    "conditions": conditions.strip() or "None reported",
                    "allergies": allergies.strip() or "None reported",
                    "medications": medications.strip() or "None reported",
                    "doctor_name": doctor_name.strip() or "Unassigned",
                    "doctor_email": doctor_email.strip() or "N/A",
                    "emergency_contact": emergency_contact.strip() or "N/A",
                })
                st.session_state.wiz_step = 4
                st.rerun()

    elif step == 4:
        st.subheader("4. Pair SmartBand-XIAO (BLE)")
        ble = db.get_ble_state()
        st.write(f"**Current BLE Worker Status:** `{ble['status']}`")

        c1, c2 = st.columns([1, 1])
        if c1.button("🔍 Scan for Nearby BLE Devices", use_container_width=True):
            db.update_ble_state(scan_requested=1)
            st.toast("Scan requested — wait ~5 seconds then click Refresh.")
        if c2.button("🔄 Refresh Device List", use_container_width=True):
            st.rerun()

        if ble["scanned_devices"]:
            for dev in ble["scanned_devices"][:8]:
                dc1, dc2, dc3 = st.columns([3, 2, 2])
                dc1.write(f"**{dev['name']}** (`{dev['address']}`)")
                dc2.write(f"RSSI: `{dev['rssi']} dBm`")
                if dc3.button("Select", key=f"wiz_sel_{dev['address']}", use_container_width=True):
                    db.update_ble_state(target_name=dev["name"], target_address=dev["address"])
                    st.success(f"Selected {dev['name']} ({dev['address']}).")

        st.divider()
        b1, b2 = st.columns(2)
        if b1.button("← Back", use_container_width=True):
            st.session_state.wiz_step = 3
            st.rerun()
        if b2.button("✅ Finish Setup & Launch Dashboard", type="primary", use_container_width=True):
            try:
                db.register_patient(st.session_state.wiz_data)
                st.session_state.pop("wiz_step", None)
                st.session_state.pop("wiz_data", None)
                st.session_state.force_onboarding = False
                st.rerun()
            except Exception as exc:
                st.error(f"Could not register patient (check if MRN is unique): {exc}")


# ---------------- Page 1: Live Scientific Telemetry ----------------
def page_telemetry():
    patient = db.get_active_patient()
    st.header("📡 Live Scientific Telemetry")
    if patient:
        st.caption(f"Patient: **{patient['full_name']}** | MRN: `{patient['mrn']}` | Physician: {patient['doctor_name']}")

    show_forecast = st.toggle("Show Short-Term Trend Projection (10-min damped EWMA + 95% CI)", value=True)
    window_size = st.select_slider("Live Chart Window (samples)", options=[60, 120, 300, 600], value=120)

    @st.fragment(run_every=2)
    def live_stream_panel():
        ble = db.get_ble_state()
        df = db.get_telemetry_df(patient["id"] if patient else None, limit=window_size)
        alerts = db.get_recent_alerts(patient["id"] if patient else None, limit=5)

        # Top connection & contact banner
        conn_ok = ble["status"].startswith("Connected")
        c_stat, c_contact, c_risk = st.columns(3)
        c_stat.markdown(
            f"<span class='status-pill {'pill-ok' if conn_ok else 'pill-warn'}'>BLE: {ble['status']}</span>",
            unsafe_allow_html=True,
        )

        if df.empty:
            st.info("Waiting for first telemetry packet from **SmartBand-XIAO**. Make sure `ble_worker.py` is running and the XIAO is powered on.")
            return

        latest = df.iloc[-1]
        finger_on = bool(latest["finger"])
        fall_flag = bool(latest["fall"])
        risk = int(latest["risk_score"])

        c_contact.markdown(
            f"<span class='status-pill {'pill-ok' if finger_on else 'pill-muted'}'>"
            f"{'Optical Contact: Locked' if finger_on else 'Optical Contact: Place Finger/Band'}</span>",
            unsafe_allow_html=True,
        )
        risk_cls = "pill-ok" if risk == 0 else ("pill-warn" if risk <= 2 else "pill-err")
        risk_lbl = "Stable" if risk == 0 else ("Watch" if risk <= 2 else "Alert")
        c_risk.markdown(
            f"<span class='status-pill {risk_cls}'>Early Warning Score: {risk} ({risk_lbl})</span>",
            unsafe_allow_html=True,
        )

        # KPI Row
        k1, k2, k3, k4 = st.columns(4)
        hr_display = f"{int(latest['hr'])} BPM" if (finger_on and latest["hr"] > 0) else "--"
        spo2_display = f"{latest['spo2']:.1f} %" if (finger_on and latest["spo2"] > 0) else "--"
        temp_display = f"{latest['temp_c']:.2f} °C" if latest["temp_c"] > 15.0 else "Sensor Fault"
        acc_display = f"{latest['acc_g']:.2f} g"

        k1.metric("Heart Rate (PPG)", hr_display, delta="Normal 60–100" if finger_on else "No contact", delta_color="off")
        k2.metric("Blood Oxygen (SpO2)", spo2_display, delta="Normal ≥95%" if finger_on else "No contact", delta_color="off")
        k3.metric("Skin Temperature", temp_display, delta="MAX30205 ±0.1°C", delta_color="off")
        k4.metric("Motion Peak (IMU)", acc_display, delta="FALL SPIKE" if fall_flag else "Normal <2.5g", delta_color="inverse" if fall_flag else "off")

        # Charts + Forecasts
        f_hr = db.forecast_metric(df, "hr") if show_forecast else None
        f_spo2 = db.forecast_metric(df, "spo2") if show_forecast else None
        f_temp = db.forecast_metric(df, "temp_c") if show_forecast else None

        col_l, col_r = st.columns(2)
        with col_l:
            st.plotly_chart(
                make_vital_chart(df, "hr", "Heart Rate", "BPM", 60, 100, "#f43f5e", f_hr, y_range=[40, 150]),
                use_container_width=True,
            )
            st.plotly_chart(
                make_vital_chart(df, "temp_c", "Skin Temperature", "°C", 32.0, 36.5, "#f59e0b", f_temp),
                use_container_width=True,
            )
        with col_r:
            st.plotly_chart(
                make_vital_chart(df, "spo2", "Oxygen Saturation (SpO2)", "%", 95, 100, "#38bdf8", f_spo2, y_range=[80, 101]),
                use_container_width=True,
            )
            acc_fig = make_vital_chart(df, "acc_g", "3-Axis Acceleration Magnitude", "g", 0.8, 1.3, "#a78bfa", None, y_range=[0, 4.0])
            acc_fig.add_hline(y=2.5, line_dash="dash", line_color="#ef4444", annotation_text="Fall Threshold (2.5g)")
            st.plotly_chart(acc_fig, use_container_width=True)

        # Active Alerts Feed
        unacked = [a for a in alerts if not a["acknowledged"]]
        if unacked:
            st.subheader("⚠️ Active Clinical Alerts")
            for a in unacked:
                st.error(f"**[{a['severity']}] {a['metric']}** ({a['ts']}): {a['message']}")
            if st.button("Acknowledge Alerts"):
                db.acknowledge_alerts()
                st.rerun(scope="fragment")

    live_stream_panel()


# ---------------- Page 2: Analytics & Doctor Report ----------------
def page_analytics():
    patient = db.get_active_patient()
    st.header("📊 Historical Analytics & Physician Report")
    if not patient:
        st.warning("Register a patient first.")
        return

    df = db.get_telemetry_df(patient["id"], limit=5000)
    if df.empty:
        st.info("No historical telemetry recorded yet for this patient.")
        return

    # Summary Statistics Table
    valid_hr = df[(df["finger"] == 1) & (df["hr"] > 0)]["hr"]
    valid_spo2 = df[(df["finger"] == 1) & (df["spo2"] > 0)]["spo2"]
    valid_temp = df[df["temp_c"] > 15.0]["temp_c"]

    def stats_row(name, s, unit, ref):
        if s.empty:
            return {"Metric": name, "Mean": "-", "SD": "-", "Min": "-", "Max": "-", "Ref Range": ref, "Samples": 0}
        return {
            "Metric": f"{name} ({unit})",
            "Mean": f"{s.mean():.2f}",
            "SD": f"{s.std(ddof=0):.2f}",
            "Min": f"{s.min():.2f}",
            "Max": f"{s.max():.2f}",
            "Ref Range": ref,
            "Samples": int(len(s)),
        }

    summary_df = pd.DataFrame([
        stats_row("Heart Rate", valid_hr, "BPM", "60–100"),
        stats_row("SpO2", valid_spo2, "%", "95–100"),
        stats_row("Skin Temp", valid_temp, "°C", "32.0–36.5"),
        stats_row("Accel Peak", df["acc_g"], "g", "< 2.5"),
    ])
    st.subheader("Descriptive Statistics")
    st.dataframe(summary_df, use_container_width=True, hide_index=True)

    alerts = db.get_recent_alerts(patient["id"], limit=30)
    st.subheader("Alert History")
    if alerts:
        st.dataframe(pd.DataFrame(alerts)[["ts", "severity", "metric", "message"]], use_container_width=True, hide_index=True)
    else:
        st.success("No clinical threshold breaches recorded.")

    # Exportable Clinical Report (Printable HTML -> PDF + CSV)
    st.divider()
    st.subheader("📄 Generate Physician Report")
    report_html = f"""
    <html><head><meta charset='utf-8'><title>Clinical Report - {patient['full_name']}</title>
    <style>body{{font-family:Arial,sans-serif;max-width:800px;margin:32px auto;color:#111;}}
    table{{width:100%;border-collapse:collapse;margin:16px 0;}} th,td{{border:1px solid #ccc;padding:8px;text-align:left;}}
    th{{background:#f1f5f9;}} .note{{font-size:12px;color:#555;}}</style></head><body>
    <h1>CareGuard Home Monitoring — Clinical Summary</h1>
    <p><b>Generated:</b> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | <b>Prepared For:</b> {patient['doctor_name']} ({patient['doctor_email']})</p>
    <h2>Patient Credentials</h2>
    <p><b>Name:</b> {patient['full_name']} | <b>MRN:</b> {patient['mrn']} | <b>National ID:</b> {patient['national_id']}<br>
    <b>DOB:</b> {patient['dob']} | <b>Sex:</b> {patient['sex']} | <b>Blood Type:</b> {patient['blood_type']}<br>
    <b>Conditions:</b> {patient['conditions']} | <b>Allergies:</b> {patient['allergies']}<br>
    <b>Medications:</b> {patient['medications']}</p>
    <h2>Telemetry Statistics</h2>
    {summary_df.to_html(index=False)}
    <h2>Recorded Alerts ({len(alerts)})</h2>
    <ul>{''.join(f"<li><b>[{a['severity']}]</b> {a['ts']} — {a['metric']}: {a['message']}</li>" for a in alerts) or '<li>No alerts recorded.</li>'}</ul>
    <p class='note'>Prototype home-monitoring summary. Non-diagnostic; verify readings with certified medical instruments.</p>
    </body></html>
    """

    c1, c2 = st.columns(2)
    c1.download_button(
        "⬇️ Download Clinical Report (HTML / Print to PDF)",
        data=report_html,
        file_name=f"CareGuard_Report_{patient['mrn']}.html",
        mime="text/html",
        type="primary",
        use_container_width=True,
    )
    c2.download_button(
        "⬇️ Export Raw Telemetry (CSV)",
        data=df.to_csv(index=False),
        file_name=f"CareGuard_Telemetry_{patient['mrn']}.csv",
        mime="text/csv",
        use_container_width=True,
    )


# ---------------- Page 3: BLE SmartBand Manager ----------------
def page_ble():
    st.header("🔵 SmartBand BLE Device Manager")
    ble = db.get_ble_state()

    c1, c2, c3 = st.columns(3)
    c1.metric("Connection State", ble["status"])
    c2.metric("Target Device", ble["target_name"] or "SmartBand-XIAO")
    c3.metric("Last Packet", ble["last_seen"] or "Never")

    b1, b2, b3 = st.columns(3)
    if b1.button("🔍 Scan Nearby BLE Devices", type="primary", use_container_width=True):
        db.update_ble_state(scan_requested=1)
        st.toast("Scanning for 5 seconds... click Refresh shortly.")
    if b2.button("🔄 Refresh Status", use_container_width=True):
        st.rerun()
    if b3.button("🔌 Disconnect / Re-pair", use_container_width=True):
        db.update_ble_state(disconnect_requested=1, target_address="")
        st.toast("Disconnect requested.")

    st.subheader("Discovered Devices")
    if not ble["scanned_devices"]:
        st.caption("No scan results cached yet. Click **Scan Nearby BLE Devices**.")
    else:
        for dev in ble["scanned_devices"]:
            col_a, col_b, col_c = st.columns([3, 2, 2])
            highlight = " ⭐" if "SmartBand" in dev["name"] else ""
            col_a.write(f"**{dev['name']}{highlight}** (`{dev['address']}`)")
            col_b.write(f"Signal: `{dev['rssi']} dBm`")
            if col_c.button("Connect", key=f"ble_conn_{dev['address']}", use_container_width=True):
                db.update_ble_state(
                    target_name=dev["name"],
                    target_address=dev["address"],
                    disconnect_requested=1,
                )
                st.success(f"Switching target to {dev['name']} ({dev['address']}).")


# ---------------- Page 4: Pill Dispenser (Team Integration Slot) ----------------
def page_dispenser():
    st.header("💊 Smart Pill Dispenser (Hardware Slot)")
    st.warning(
        "**Module Currently Disabled (Offline):** Waiting for Arduino dispenser hardware integration. "
        "Database tables (`pill_slots`, `pill_logs`) and helper API (`db.log_pill_event`) are pre-configured."
    )

    slots = db.get_pill_slots()
    cols = st.columns(3)
    for col, s in zip(cols, slots):
        with col:
            st.markdown(f"### Level {s['slot_number']}")
            st.text_input("Medication", value=s["medication_name"], disabled=True, key=f"med_{s['slot_number']}")
            st.text_input("Schedule", value=s["schedule_times"], disabled=True, key=f"sch_{s['slot_number']}")
            st.metric("Pills Remaining", s["pills_remaining"])
            st.button(f"Dispense Level {s['slot_number']}", disabled=True, use_container_width=True, key=f"disp_{s['slot_number']}")

    with st.expander("👨‍💻 Team Integration Contract (For Arduino Serial Script)"):
        st.code(
            """# Once Arduino is wired to Raspberry Pi (/dev/ttyUSB0 or /dev/ttyACM0):
import db
patient = db.get_active_patient()
db.log_pill_event(
    patient_id=patient["id"],
    slot_number=1,
    medication_name="Metformin 500mg",
    quantity=1,
    status="DISPENSED",
)""",
            language="python",
        )


# ---------------- Page 5: Patient Registry ----------------
def page_patients():
    st.header("👤 Patient Registry")
    if st.button("➕ Register New Patient (Setup Wizard)", type="primary"):
        st.session_state.force_onboarding = True
        st.session_state.wiz_step = 2
        st.rerun()

    patients = db.get_patients()
    active = db.get_active_patient()
    for p in patients:
        is_active = active and p["id"] == active["id"]
        with st.expander(f"{'🟢 [ACTIVE] ' if is_active else ''}{p['full_name']} — MRN: {p['mrn']}", expanded=is_active):
            c1, c2 = st.columns(2)
            c1.write(f"**National ID:** {p['national_id']}\n\n**DOB / Sex:** {p['dob']} ({p['sex']})\n\n**Blood Type:** {p['blood_type']}\n\n**Height / Weight:** {p['height_cm']} cm / {p['weight_kg']} kg")
            c2.write(f"**Conditions:** {p['conditions']}\n\n**Allergies:** {p['allergies']}\n\n**Medications:** {p['medications']}\n\n**Doctor:** {p['doctor_name']} ({p['doctor_email']})")
            if not is_active and st.button("Set as Active Patient", key=f"act_{p['id']}"):
                db.set_active_patient(p["id"])
                st.rerun()


# ---------------- Page 6: Nurse Shifa (Next Phase Slot) ----------------
def page_shifa():
    st.header("🤖 Nurse Shifa — Virtual Care Assistant (Next Phase)")
    st.info(
        "**Ready for Phase 2:** This page is reserved for **Qwen2.5-0.5B** (via local Ollama), "
        "grounded on live SQLite telemetry + motivational mental-health documents, with browser Web Speech API "
        "for voice input/TTS and an animated SVG/Lottie avatar."
    )
    st.chat_input("Nurse Shifa will come online in Phase 2...", disabled=True)


# ---------------- Main App Router ----------------
patients = db.get_patients()
if not patients or st.session_state.get("force_onboarding", False):
    render_onboarding_wizard()
else:
    active = db.get_active_patient()
    with st.sidebar:
        st.title("🩺 CareGuard Hub")
        options = {f"{p['full_name']} ({p['mrn']})": p["id"] for p in patients}
        cur_idx = list(options.values()).index(active["id"]) if active else 0
        chosen_label = st.selectbox("Active Patient", list(options.keys()), index=cur_idx)
        if options[chosen_label] != active["id"]:
            db.set_active_patient(options[chosen_label])
            st.rerun()

        ble = db.get_ble_state()
        st.caption(f"BLE: `{ble['status']}`")
        st.caption(f"Doctor: {active['doctor_name']}")

    nav = st.navigation({
        "Monitoring": [
            st.Page(page_telemetry, title="Live Telemetry", icon="📡", default=True),
            st.Page(page_analytics, title="Analytics & Report", icon="📊"),
        ],
        "Hardware & Modules": [
            st.Page(page_ble, title="SmartBand BLE", icon="🔵"),
            st.Page(page_dispenser, title="Pill Dispenser (Slot)", icon="💊"),
            st.Page(page_shifa, title="Nurse Shifa AI (Next)", icon="🤖"),
        ],
        "Administration": [
            st.Page(page_patients, title="Patient Registry", icon="👤"),
        ],
    })
    nav.run()
