# Preventive Service & Mileage Reminder Queue

A modular Python desktop application for fleet coordinators and service managers to track preventive maintenance (oil changes, tire rotations, brake inspections) across commercial vehicles using dual mileage-and-calendar urgency triggers and historical burn-rate estimation.

Built exclusively with the Python 3.10+ standard library (`tkinter`, `csv`, `datetime`, `pathlib`, `dataclasses`, `unittest`)—no external package installation required.

---

## Project Structure

```text
Capstone/
├── main.py                    # Tkinter desktop GUI (triage queue, actions, dialogs)
├── queue_engine.py            # Pure business logic, classification, burn-rate & validation
├── storage.py                 # CSV persistence, schema validation, auto-recovery, exporter
├── test_queue.py              # Automated unittest suite
├── README.md                  # Project overview, rules, and usage instructions
├── data/
│   ├── fleet_vehicles.csv     # 16-vehicle sample dataset (4 preventive intervals each)
│   ├── service_history.csv    # Historical maintenance logs
│   └── odometer_history.csv   # Dated daily mileage entries for burn-rate estimation
└── exports/                   # Created automatically when exporting batches/records
```

---

## Core Business Rules

### 0. Multi-Interval Fleet Preventive Schedule
Every vehicle is tracked across four recurring preventive maintenance intervals simultaneously:
- **Oil Change & Tire Rotation**: Every **5,000 miles** (90-day calendar backstop)
- **New Tires**: Every **47,000 miles**
- **Brake Replacement**: Every **56,000 miles**
- **Fluid Flushes**: Every **76,000 miles**

Updating a vehicle's odometer updates all four intervals together; completing a specific service advances only that service's next due milestone while keeping the odometer synchronized across all intervals.

### 1. Dual-Trigger Urgency Classification (Whichever Comes First)
Each vehicle is evaluated against both its mileage threshold and its calendar date threshold:
- **`OVERDUE`**: `current_odometer >= next_due_miles` **OR** `reference_date > next_due_date`
- **`DUE SOON`**: Not overdue, **AND** (`next_due_miles - current_odometer <= 500` **OR** `(next_due_date - reference_date).days <= 14`)
- **`OK`**: All other vehicles within normal operating intervals.

### 2. Estimated Days Left (Usage-Rate Logic)
- Calculates each vehicle's average daily mileage burn rate prioritizing dated **daily mileage entries** (`data/odometer_history.csv`), falling back to combined odometer + service logs (`data/service_history.csv`), and finally **45 miles/day** when fewer than 2 valid historical points exist.
- Computes `days_until_mileage_due = remaining_miles / avg_daily_miles` and takes `min(days_until_mileage_due, days_until_date_due)` to report a single clear **Est. Days Left** figure.

### 3. Priority Triage Sorting & Human-Readable Reasons
- The queue always orders **`OVERDUE`** first (most miles/days past due at the top), followed by **`DUE SOON`** (fewest estimated days left first), followed by **`OK`**.
- Every row includes a concise **Reason** explanation (e.g., `Overdue by 420 mi & 15 days`, `Due in 6 days (date)`, `Due in ~2 days (est. mileage rate)`).

### 4. Safeguards & Error Recovery
- **Odometer Rollback Guard**: Rejects odometer or service updates where `new_odometer < current_odometer`, displaying the last recorded mileage to prevent digit-drop typos (e.g., `4200` vs. `42000`).
- **Input & CSV Resilience**: Validates whole numbers, `YYYY-MM-DD` dates, and duplicate/unknown Vehicle IDs. Corrupted CSV rows are skipped with warnings instead of crashing, and missing `data/` CSV files auto-recover with the 16-vehicle sample fleet.

---

## How to Run

All paths resolve dynamically via `pathlib.Path(__file__).parent`, so commands work from any working directory on Windows, macOS, or Linux.

### 1. Launch the Desktop Application
From the project folder:
```bash
python main.py
```
On Windows if `python` is mapped to the Microsoft Store alias, use:
```bash
py main.py
```

### 2. Key GUI Workflows
- **Filter Toggle & Service Cycles**: Switch between **All Vehicles** and **Actionable Only**, or filter by `5k`, `47k`, `56k`, or `76k` intervals from the sidebar.
- **Complete Service Record & Export**: Click **Service Record** (or double-click any row) to inspect all 4 schedule statuses, completed service logs, and daily mileage entries for a vehicle, and export its full dossier to `exports/vehicle_record_<ID>_YYYY-MM-DD.csv` & `.txt`.
- **Log Odometer Reading**: Log a dated daily odometer entry; appends to `data/odometer_history.csv`, updates `data/fleet_vehicles.csv`, and recalculates daily burn-rate estimates.
- **Record Completed Service**: Log service date, odometer, service type, and technician notes; appends to `data/service_history.csv` and advances `next_due_miles` and `next_due_date`.
- **Add / Remove Vehicle**: Onboard a new vehicle with default or custom intervals, or click **Remove Vehicle** to retire a sold vehicle (with optional historical log cleanup).
- **Customize Vehicle Intervals**: Click **Edit Intervals** (or **Customize Vehicle Intervals**) to tailor mileage and calendar intervals for a specific vehicle's workload, or reset back to defaults.
- **Add Additional Service to Vehicle**: Click **+ Add Service to Vehicle** (in the right inspector panel, Service Record, or Edit Intervals dialog) to attach specialized services (e.g., `DOT Annual Inspection`, `Liftgate Hydraulic Service`, `DPF Cleaning`) with their own mileage and calendar intervals.
- **Export Reminder Batch**: Generates `exports/reminder_queue_YYYY-MM-DD.csv` and `exports/dispatch_notices_YYYY-MM-DD.txt`.

### 3. Run the Automated Test Suite
```bash
python -m unittest test_queue.py -v
```
