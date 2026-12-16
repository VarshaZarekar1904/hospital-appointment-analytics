"""Generate SYNTHETIC data (no real patient information) for the project."""
import os
import random
import sqlite3
from datetime import date, timedelta

from db import DB_PATH, get_conn, init_db

random.seed(42)

DEPARTMENTS = {
    # name: (no_show_prob, avg_wait_minutes)
    "General Medicine": (0.15, 30),
    "Cardiology": (0.08, 40),
    "Orthopedics": (0.12, 35),
    "Dermatology": (0.20, 20),
    "Pediatrics": (0.10, 25),
    "ENT": (0.18, 22),
}
FIRST = ["Aarav", "Diya", "Rohan", "Sneha", "Vikram", "Priya", "Arjun", "Isha", "Kabir", "Meera",
         "Rahul", "Anaya", "Sanjay", "Neha", "Aditya", "Pooja", "Manish", "Kavya", "Nikhil", "Riya"]
LAST = ["Patil", "Sharma", "Joshi", "Deshmukh", "Kulkarni", "Iyer", "Singh", "Khan", "More", "Shinde"]
SLOTS = [f"{h:02d}:{m:02d}" for h in range(9, 17) for m in (0, 30)]


def main(n_patients=200, days_back=180, days_forward=14):
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    init_db()
    today = date.today()

    with get_conn() as conn:
        for name in DEPARTMENTS:
            conn.execute("INSERT INTO departments (name) VALUES (?)", (name,))
        dept_ids = {r["name"]: r["dept_id"] for r in conn.execute("SELECT * FROM departments")}

        doctors = []
        for dept, dept_id in dept_ids.items():
            for _ in range(2):
                dname = f"Dr. {random.choice(FIRST)} {random.choice(LAST)}"
                cur = conn.execute("INSERT INTO doctors (name, dept_id) VALUES (?, ?)", (dname, dept_id))
                doctors.append((cur.lastrowid, dept))

        for _ in range(n_patients):
            conn.execute(
                "INSERT INTO patients (name, age, gender, phone) VALUES (?, ?, ?, ?)",
                (f"{random.choice(FIRST)} {random.choice(LAST)}", random.randint(1, 85),
                 random.choice("FMO"), "98" + "".join(random.choices("0123456789", k=8))),
            )

        used, rows = set(), []
        for day_offset in range(-days_back, days_forward + 1):
            d = today + timedelta(days=day_offset)
            if d.weekday() == 6:  # no Sunday clinics
                continue
            for doc_id, dept in doctors:
                no_show_p, avg_wait = DEPARTMENTS[dept]
                for slot in random.sample(SLOTS, k=random.randint(6, 12)):
                    key = (doc_id, d.isoformat(), slot)
                    if key in used:
                        continue
                    used.add(key)
                    patient_id = random.randint(1, n_patients)
                    wait = None
                    if d > today:
                        status = "Cancelled" if random.random() < 0.05 else "Scheduled"
                    else:
                        r = random.random()
                        if r < 0.08:
                            status = "Cancelled"
                        elif r < 0.08 + no_show_p:
                            status = "No-Show"
                        else:
                            status = "Completed"
                            wait = max(2, int(random.gauss(avg_wait, 10)))
                    rows.append((patient_id, doc_id, d.isoformat(), slot, status, wait))

        conn.executemany(
            "INSERT INTO appointments (patient_id, doctor_id, appointment_date, appointment_time, "
            "status, wait_minutes) VALUES (?, ?, ?, ?, ?, ?)", rows)
    print(f"Seeded {len(DEPARTMENTS)} departments, {len(doctors)} doctors, "
          f"{n_patients} patients, {len(rows)} appointments -> {DB_PATH}")


if __name__ == "__main__":
    main()