"""Flask REST API for hospital appointment scheduling and no-show analytics."""
import sqlite3
from datetime import date, datetime

from flask import Flask, jsonify, request

from db import get_conn, init_db

app = Flask(__name__)
init_db()

VALID_STATUS = {"Scheduled", "Completed", "Cancelled", "No-Show"}


# ---------- helpers ----------
def query(sql, params=()):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def valid_slot(d, t):
    try:
        datetime.strptime(d, "%Y-%m-%d")
        datetime.strptime(t, "%H:%M")
        return True
    except (ValueError, TypeError):
        return False


def error(message, code):
    return jsonify(error=message), code


def build_where(extra=None):
    """Build a WHERE clause from the dashboard filters (dept_id, start_date, end_date).
    Every analytics query uses these aliases: a = appointments, d = doctors."""
    clauses, params = list(extra or []), []
    if request.args.get("dept_id"):
        clauses.append("d.dept_id = ?")
        params.append(request.args["dept_id"])
    if request.args.get("start_date"):
        clauses.append("a.appointment_date >= ?")
        params.append(request.args["start_date"])
    if request.args.get("end_date"):
        clauses.append("a.appointment_date <= ?")
        params.append(request.args["end_date"])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


# ---------- basic ----------
@app.get("/health")
def health():
    return jsonify(status="ok")


@app.get("/departments")
def departments():
    return jsonify(query("SELECT dept_id, name FROM departments ORDER BY name"))


@app.get("/doctors")
def doctors():
    sql = ("SELECT d.doctor_id, d.name, d.dept_id, dep.name AS department "
           "FROM doctors d JOIN departments dep ON dep.dept_id = d.dept_id")
    params = ()
    if request.args.get("dept_id"):
        sql += " WHERE d.dept_id = ?"
        params = (request.args["dept_id"],)
    return jsonify(query(sql + " ORDER BY d.name", params))


@app.get("/patients")
def patients():
    limit = min(int(request.args.get("limit", 100)), 500)
    return jsonify(query("SELECT patient_id, name, age, gender FROM patients "
                         "ORDER BY name LIMIT ?", (limit,)))


@app.post("/patients")
def add_patient():
    data = request.get_json(silent=True) or {}
    if not data.get("name"):
        return error("name is required", 400)
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO patients (name, age, gender, phone) VALUES (?, ?, ?, ?)",
            (data["name"], data.get("age"), data.get("gender"), data.get("phone")))
    return jsonify(patient_id=cur.lastrowid), 201


# ---------- appointments ----------
@app.get("/appointments")
def list_appointments():
    sql = """
        SELECT a.appointment_id, a.appointment_date, a.appointment_time, a.status,
               a.wait_minutes, p.name AS patient, d.name AS doctor, dep.name AS department
        FROM appointments a
        JOIN patients p    ON p.patient_id = a.patient_id
        JOIN doctors d     ON d.doctor_id  = a.doctor_id
        JOIN departments dep ON dep.dept_id = d.dept_id
        WHERE 1 = 1"""
    params = []
    for arg, col in (("date", "a.appointment_date"), ("doctor_id", "a.doctor_id"),
                     ("status", "a.status"), ("dept_id", "d.dept_id")):
        if request.args.get(arg):
            sql += f" AND {col} = ?"
            params.append(request.args[arg])
    if request.args.get("start_date"):
        sql += " AND a.appointment_date >= ?"
        params.append(request.args["start_date"])
    if request.args.get("end_date"):
        sql += " AND a.appointment_date <= ?"
        params.append(request.args["end_date"])
    sql += " ORDER BY a.appointment_date DESC, a.appointment_time LIMIT ?"
    params.append(min(int(request.args.get("limit", 200)), 1000))
    return jsonify(query(sql, params))


@app.post("/appointments")
def book_appointment():
    data = request.get_json(silent=True) or {}
    required = ("patient_id", "doctor_id", "appointment_date", "appointment_time")
    missing = [k for k in required if not data.get(k)]
    if missing:
        return error(f"Missing fields: {', '.join(missing)}", 400)
    if not valid_slot(data["appointment_date"], data["appointment_time"]):
        return error("Use date YYYY-MM-DD and time HH:MM", 400)
    if data["appointment_date"] < date.today().isoformat():
        return error("Cannot book an appointment in the past", 400)
    try:
        with get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO appointments (patient_id, doctor_id, appointment_date, appointment_time) "
                "VALUES (?, ?, ?, ?)",
                (data["patient_id"], data["doctor_id"],
                 data["appointment_date"], data["appointment_time"]))
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" in str(exc):
            return error("This slot is already booked for the doctor", 409)
        return error("Invalid patient_id or doctor_id", 400)
    return jsonify(appointment_id=cur.lastrowid, message="Appointment booked"), 201


@app.put("/appointments/<int:appt_id>/reschedule")
def reschedule(appt_id):
    data = request.get_json(silent=True) or {}
    d, t = data.get("appointment_date"), data.get("appointment_time")
    if not valid_slot(d, t):
        return error("Use date YYYY-MM-DD and time HH:MM", 400)
    if d < date.today().isoformat():
        return error("Cannot reschedule to a past date", 400)
    try:
        with get_conn() as conn:
            cur = conn.execute(
                "UPDATE appointments SET appointment_date = ?, appointment_time = ? "
                "WHERE appointment_id = ? AND status = 'Scheduled'", (d, t, appt_id))
    except sqlite3.IntegrityError:
        return error("The new slot is already booked for the doctor", 409)
    if cur.rowcount == 0:
        return error("Appointment not found or not in 'Scheduled' status", 404)
    return jsonify(message="Appointment rescheduled")


@app.put("/appointments/<int:appt_id>/status")
def update_status(appt_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in VALID_STATUS:
        return error(f"status must be one of {sorted(VALID_STATUS)}", 400)
    wait = data.get("wait_minutes") if status == "Completed" else None
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE appointments SET status = ?, wait_minutes = ? WHERE appointment_id = ?",
            (status, wait, appt_id))
    if cur.rowcount == 0:
        return error("Appointment not found", 404)
    return jsonify(message=f"Status updated to {status}")


# ---------- analytics (SQL does the heavy lifting) ----------
# Every endpoint accepts optional filters: ?dept_id=1&start_date=2026-06-01&end_date=2026-12-15
@app.get("/analytics/summary")
def summary():
    where, params = build_where()
    sql = f"""
        SELECT COUNT(*)                                          AS total_appointments,
               COALESCE(SUM(a.status = 'Completed'), 0)          AS completed,
               COALESCE(SUM(a.status = 'No-Show'), 0)            AS no_shows,
               COALESCE(SUM(a.status = 'Cancelled'), 0)          AS cancelled,
               COALESCE(SUM(a.status = 'Scheduled'), 0)          AS upcoming,
               ROUND(100.0 * SUM(a.status = 'No-Show')
                     / NULLIF(SUM(a.status IN ('Completed', 'No-Show')), 0), 2) AS no_show_rate,
               ROUND(AVG(a.wait_minutes), 1)                     AS avg_wait_minutes
        FROM appointments a
        JOIN doctors d ON d.doctor_id = a.doctor_id
        {where}"""
    return jsonify(query(sql, params)[0])


@app.get("/analytics/no-show-by-department")
def no_show_by_department():
    where, params = build_where()
    sql = f"""
        SELECT dep.name AS department,
               COUNT(*) AS total,
               SUM(a.status = 'No-Show') AS no_shows,
               ROUND(100.0 * SUM(a.status = 'No-Show')
                     / NULLIF(SUM(a.status IN ('Completed', 'No-Show')), 0), 2) AS no_show_rate,
               ROUND(AVG(a.wait_minutes), 1) AS avg_wait_minutes
        FROM appointments a
        JOIN doctors d       ON d.doctor_id = a.doctor_id
        JOIN departments dep ON dep.dept_id = d.dept_id
        {where}
        GROUP BY dep.dept_id
        ORDER BY no_show_rate DESC"""
    return jsonify(query(sql, params))


@app.get("/analytics/doctor-utilisation")
def doctor_utilisation():
    where, params = build_where(["a.status <> 'Cancelled'"])
    sql = f"""
        WITH doc_stats AS (
            SELECT d.doctor_id, d.name AS doctor, dep.name AS department,
                   COUNT(*) AS booked,
                   SUM(a.status = 'Completed') AS completed,
                   SUM(a.status = 'No-Show') AS no_shows,
                   ROUND(AVG(a.wait_minutes), 1) AS avg_wait_minutes
            FROM appointments a
            JOIN doctors d       ON d.doctor_id = a.doctor_id
            JOIN departments dep ON dep.dept_id = d.dept_id
            {where}
            GROUP BY d.doctor_id
        )
        SELECT *, RANK() OVER (PARTITION BY department ORDER BY booked DESC) AS rank_in_dept
        FROM doc_stats
        ORDER BY department, rank_in_dept"""
    return jsonify(query(sql, params))


@app.get("/analytics/monthly-trend")
def monthly_trend():
    where, params = build_where(["a.status IN ('Completed', 'No-Show')"])
    sql = f"""
        WITH monthly AS (
            SELECT strftime('%Y-%m', a.appointment_date) AS month,
                   COUNT(*) AS visits_due,
                   SUM(a.status = 'No-Show') AS no_shows,
                   ROUND(100.0 * SUM(a.status = 'No-Show') / COUNT(*), 2) AS no_show_rate
            FROM appointments a
            JOIN doctors d ON d.doctor_id = a.doctor_id
            {where}
            GROUP BY month
        )
        SELECT *, ROUND(no_show_rate - LAG(no_show_rate) OVER (ORDER BY month), 2) AS change_vs_prev_month
        FROM monthly
        ORDER BY month"""
    return jsonify(query(sql, params))


@app.get("/analytics/no-show-by-weekday")
def no_show_by_weekday():
    where, params = build_where(["a.status IN ('Completed', 'No-Show')"])
    sql = f"""
        SELECT strftime('%w', a.appointment_date) AS weekday_num,
               CASE strftime('%w', a.appointment_date)
                    WHEN '0' THEN 'Sun' WHEN '1' THEN 'Mon' WHEN '2' THEN 'Tue'
                    WHEN '3' THEN 'Wed' WHEN '4' THEN 'Thu' WHEN '5' THEN 'Fri'
                    ELSE 'Sat' END AS weekday,
               COUNT(*) AS visits_due,
               ROUND(100.0 * SUM(a.status = 'No-Show') / COUNT(*), 2) AS no_show_rate
        FROM appointments a
        JOIN doctors d ON d.doctor_id = a.doctor_id
        {where}
        GROUP BY weekday_num
        ORDER BY weekday_num"""
    return jsonify(query(sql, params))


if __name__ == "__main__":
    app.run(debug=True, port=5000)