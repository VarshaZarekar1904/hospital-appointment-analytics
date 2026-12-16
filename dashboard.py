"""Streamlit dashboard for appointment analytics. Talks to the Flask API."""
import os
from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

st.set_page_config(page_title="Appointment Analytics", page_icon="🏥", layout="wide")
st.title("🏥 Hospital Appointment & No-Show Analytics")
st.caption("Synthetic data only. No real patient information.")

API = st.sidebar.text_input("Flask API URL", os.getenv("API_URL", "http://127.0.0.1:5000"))


def call(method, path, **kwargs):
    return requests.request(method, f"{API}{path}", timeout=10, **kwargs)


@st.cache_data(ttl=30)
def fetch(path, params=None):
    r = requests.get(f"{API}{path}", params=params, timeout=10)
    r.raise_for_status()
    return r.json()


try:
    fetch("/health")
except requests.RequestException:
    st.error(f"Cannot reach the API at {API}. Start it with: python app.py")
    st.stop()

depts = fetch("/departments")

# ---------------- Sidebar filters (apply to Analytics and Appointments tabs) ----------------
st.sidebar.header("Filters")
dept_choice = st.sidebar.selectbox(
    "Department", [None] + depts,
    format_func=lambda d: "All departments" if d is None else d["name"])
date_range = st.sidebar.date_input(
    "Date range", value=(date.today() - timedelta(days=180), date.today()))

filters = {}
if dept_choice:
    filters["dept_id"] = dept_choice["dept_id"]
if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    filters["start_date"] = date_range[0].isoformat()
    filters["end_date"] = date_range[1].isoformat()
else:
    st.sidebar.info("Pick both a start date and an end date.")

tab_analytics, tab_list, tab_book = st.tabs(["📊 Analytics", "📋 Appointments", "➕ Book / Update"])

# ---------------- Analytics ----------------
with tab_analytics:
    s = fetch("/analytics/summary", filters)
    if not s["total_appointments"]:
        st.warning("No appointments match these filters. Try a wider date range.")
    else:
        rate = s["no_show_rate"]
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Total appointments", f"{s['total_appointments']:,}")
        c2.metric("Completed", f"{s['completed']:,}")
        c3.metric("No-shows", f"{s['no_shows']:,}")
        c4.metric("No-show rate", f"{rate}%" if rate is not None else "N/A")
        c5.metric("Avg wait (min)", s["avg_wait_minutes"] if s["avg_wait_minutes"] is not None else "N/A")

        left, right = st.columns(2)
        dept = pd.DataFrame(fetch("/analytics/no-show-by-department", filters))
        left.plotly_chart(px.bar(dept, x="department", y="no_show_rate", text="no_show_rate",
                                 title="No-show rate by department (%)"), use_container_width=True)
        trend = pd.DataFrame(fetch("/analytics/monthly-trend", filters))
        if trend.empty:
            right.info("No completed or no-show visits in this range.")
        else:
            right.plotly_chart(px.line(trend, x="month", y="no_show_rate", markers=True,
                                       title="Monthly no-show rate (%)"), use_container_width=True)

        left2, right2 = st.columns(2)
        wk = pd.DataFrame(fetch("/analytics/no-show-by-weekday", filters))
        if not wk.empty:
            left2.plotly_chart(px.bar(wk, x="weekday", y="no_show_rate",
                                      title="No-show rate by weekday (%)"), use_container_width=True)
        right2.plotly_chart(px.bar(dept, x="department", y="avg_wait_minutes",
                                   title="Average wait time (minutes)"), use_container_width=True)

        st.subheader("Doctor utilisation")
        util = pd.DataFrame(fetch("/analytics/doctor-utilisation", filters))
        st.dataframe(util, use_container_width=True, hide_index=True)

# ---------------- Appointment list ----------------
with tab_list:
    status_choice = st.selectbox("Status", ["All", "Scheduled", "Completed", "Cancelled", "No-Show"])
    params = {**filters, "limit": 500}
    if status_choice != "All":
        params["status"] = status_choice
    appts = pd.DataFrame(fetch("/appointments", params))
    st.write(f"{len(appts)} appointments (department and date range come from the sidebar)")
    st.dataframe(appts, use_container_width=True, hide_index=True)

# ---------------- Book / update ----------------
with tab_book:
    col_a, col_b = st.columns(2)

    with col_a:
        st.subheader("Book an appointment")
        patients = fetch("/patients", {"limit": 500})
        dept_b = st.selectbox("Department", depts, format_func=lambda d: d["name"], key="dept_b")
        docs = fetch("/doctors", {"dept_id": dept_b["dept_id"]})
        doc = st.selectbox("Doctor", docs, format_func=lambda d: d["name"])
        pat = st.selectbox("Patient", patients, format_func=lambda p: f"{p['name']} (#{p['patient_id']})")
        appt_date = st.date_input("Date", key="book_date")
        slots = [f"{h:02d}:{m:02d}" for h in range(9, 17) for m in (0, 30)]
        appt_time = st.selectbox("Time", slots)
        if st.button("Book appointment", type="primary"):
            r = call("POST", "/appointments", json={
                "patient_id": pat["patient_id"], "doctor_id": doc["doctor_id"],
                "appointment_date": appt_date.isoformat(), "appointment_time": appt_time})
            if r.status_code == 201:
                st.success(f"Booked. Appointment ID: {r.json()['appointment_id']}")
                st.cache_data.clear()
            else:
                st.error(r.json().get("error", "Booking failed"))

    with col_b:
        st.subheader("Update status")
        appt_id = st.number_input("Appointment ID", min_value=1, step=1)
        new_status = st.selectbox("New status", ["Completed", "No-Show", "Cancelled", "Scheduled"])
        wait = st.number_input("Wait minutes (for Completed)", min_value=0, value=15)
        if st.button("Update status"):
            r = call("PUT", f"/appointments/{int(appt_id)}/status",
                     json={"status": new_status, "wait_minutes": int(wait)})
            (st.success if r.ok else st.error)(r.json().get("message") or r.json().get("error"))
            st.cache_data.clear()
