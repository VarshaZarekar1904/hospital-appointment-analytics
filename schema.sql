-- Hospital Appointment Scheduling & No-Show Analytics
-- SQLite syntax. For MySQL / SQL Server change AUTOINCREMENT -> AUTO_INCREMENT / IDENTITY.

CREATE TABLE IF NOT EXISTS departments (
    dept_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS doctors (
    doctor_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    dept_id   INTEGER NOT NULL REFERENCES departments(dept_id)
);

CREATE TABLE IF NOT EXISTS patients (
    patient_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    age        INTEGER CHECK (age BETWEEN 0 AND 120),
    gender     TEXT CHECK (gender IN ('F', 'M', 'O')),
    phone      TEXT
);

CREATE TABLE IF NOT EXISTS appointments (
    appointment_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id       INTEGER NOT NULL REFERENCES patients(patient_id),
    doctor_id        INTEGER NOT NULL REFERENCES doctors(doctor_id),
    appointment_date TEXT NOT NULL,              -- YYYY-MM-DD
    appointment_time TEXT NOT NULL,              -- HH:MM
    status           TEXT NOT NULL DEFAULT 'Scheduled'
                     CHECK (status IN ('Scheduled', 'Completed', 'Cancelled', 'No-Show')),
    wait_minutes     INTEGER,                    -- filled when the visit is completed
    created_at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Prevents double booking, but a cancelled slot can be booked again.
CREATE UNIQUE INDEX IF NOT EXISTS ux_active_slot
    ON appointments (doctor_id, appointment_date, appointment_time)
    WHERE status IN ('Scheduled', 'Completed', 'No-Show');

CREATE INDEX IF NOT EXISTS ix_appt_date   ON appointments (appointment_date);
CREATE INDEX IF NOT EXISTS ix_appt_doctor ON appointments (doctor_id);