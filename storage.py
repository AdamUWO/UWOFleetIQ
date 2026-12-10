"""CSV persistence, schema validation, auto-recovery, and batch export helpers."""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path

from queue_engine import (
    SERVICE_OIL_AND_TIRE,
    STATUS_DUE_SOON,
    STATUS_OVERDUE,
    FleetValidationError,
    OdometerEntry,
    QueueItem,
    ServiceRecord,
    Vehicle,
    VehicleServiceSummary,
    build_standard_vehicle_schedules,
    parse_date,
    parse_non_negative_int,
    parse_positive_int,
)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
EXPORTS_DIR = BASE_DIR / "exports"

DEFAULT_VEHICLES_PATH = DATA_DIR / "fleet_vehicles.csv"
DEFAULT_HISTORY_PATH = DATA_DIR / "service_history.csv"
DEFAULT_ODOMETER_PATH = DATA_DIR / "odometer_history.csv"

VEHICLE_FIELDNAMES = [
    "vehicle_id",
    "vehicle_name",
    "vehicle_type",
    "service_type",
    "current_odometer",
    "interval_miles",
    "interval_days",
    "last_service_date",
    "last_service_odometer",
    "next_due_miles",
    "next_due_date",
]

REQUIRED_VEHICLE_COLUMNS = {
    "vehicle_id",
    "vehicle_name",
    "service_type",
    "current_odometer",
    "interval_miles",
    "interval_days",
    "last_service_date",
    "last_service_odometer",
}

HISTORY_FIELDNAMES = [
    "log_id",
    "vehicle_id",
    "service_date",
    "service_odometer",
    "service_type",
    "notes",
]

REQUIRED_HISTORY_COLUMNS = {
    "log_id",
    "vehicle_id",
    "service_date",
    "service_odometer",
    "service_type",
}

ODOMETER_FIELDNAMES = [
    "entry_id",
    "vehicle_id",
    "reading_date",
    "odometer",
    "notes",
]

REQUIRED_ODOMETER_COLUMNS = {
    "entry_id",
    "vehicle_id",
    "reading_date",
    "odometer",
}


def generate_default_sample_data(
    reference_date: date | None = None,
) -> tuple[list[Vehicle], list[ServiceRecord]]:
    """Build a realistic 16-vehicle commercial fleet dataset and service history.

    Each vehicle is tracked across all four preventive service intervals:
    - Oil Change & Tire Rotation (5,000 mi)
    - New Tires (47,000 mi)
    - Brake Replacement (56,000 mi)
    - Fluid Flushes (76,000 mi)
    """
    ref = reference_date or date.today()

    # Tuple layout:
    # (id, name, type, cur_odo, last_oil_date_offset_days, last_oil_odo, daily_rate_hint)
    specs = [
        # OVERDUE vehicles (across oil/tire, brakes, fluid flushes, new tires)
        ("TRK-204", "2021 Freightliner M2 106", "Box Truck", 112350, -96, 107100, 62),
        ("VAN-102", "2022 Ford Transit 250", "Cargo Van", 76410, -70, 71800, 65),
        ("VAN-107", "2023 Mercedes Sprinter 2500", "Cargo Van", 47290, -98, 44400, 48),
        ("SED-303", "2022 Toyota Camry Fleet", "Sedan", 41200, -100, 36600, 40),
        # DUE SOON vehicles (within 500 mi or 14 days)
        ("TRK-201", "2022 Isuzu NPR-HD", "Box Truck", 75740, -74, 70900, 66),
        ("VAN-105", "2023 Ram ProMaster 2500", "Cargo Van", 55680, -76, 51000, 61),
        ("VAN-109", "2024 Ford E-Transit", "Cargo Van", 46720, -82, 42000, 45),
        ("SED-301", "2024 Honda Accord Hybrid", "Sedan", 28450, -84, 24100, 38),
        ("TRK-206", "2020 Hino 268A", "Box Truck", 140620, -78, 136500, 54),
        # OK vehicles across all 4 schedules
        ("VAN-101", "2023 Ford Transit 150", "Cargo Van", 33100, -35, 31400, 49),
        ("VAN-103", "2022 Chevrolet Express 2500", "Cargo Van", 71900, -40, 69800, 52),
        ("TRK-202", "2023 Freightliner M2 106", "Box Truck", 61250, -28, 59400, 66),
        ("TRK-203", "2021 International MV607", "Box Truck", 96800, -50, 93200, 60),
        ("SED-302", "2023 Subaru Legacy", "Sedan", 22950, -45, 21200, 39),
        ("SED-304", "2024 Ford Maverick Hybrid", "Sedan", 9840, -30, 8500, 45),
        ("VAN-110", "2024 Ram ProMaster 1500", "Cargo Van", 6200, -20, 5000, 45),
    ]

    vehicles: list[Vehicle] = []
    history: list[ServiceRecord] = []
    log_counter = 1

    for (
        vid,
        name,
        vtype,
        cur_odo,
        last_offset,
        last_oil_odo,
        rate_hint,
    ) in specs:
        last_date = ref + timedelta(days=last_offset)
        schedules = build_standard_vehicle_schedules(
            vehicle_id=vid,
            vehicle_name=name,
            vehicle_type=vtype,
            current_odometer=cur_odo,
            last_oil_date=last_date,
            last_oil_odometer=last_oil_odo,
            primary_service_type=SERVICE_OIL_AND_TIRE,
            primary_interval_miles=5000,
            primary_interval_days=90,
        )
        # Keep a realistic mix of overdue major-interval tasks on launch.
        overdue_overrides = {
            ("TRK-204", "Brake Replacement"): 56000,
            ("VAN-102", "Fluid Flushes"): 0,
            ("VAN-107", "New Tires"): 0,
        }
        for sched in schedules:
            key = (sched.vehicle_id, sched.service_type)
            if key in overdue_overrides:
                sched.last_service_odometer = overdue_overrides[key]
                sched.next_due_miles = sched.last_service_odometer + sched.interval_miles

        vehicles.extend(schedules)

        # Leave SED-304 (1 point) and VAN-110 (0 points) below 2 records so the
        # 45 mi/day fallback logic is demonstrated naturally on launch.
        if vid == "VAN-110":
            continue

        if vid == "SED-304":
            history.append(
                ServiceRecord(
                    log_id=f"LOG-{log_counter:04d}",
                    vehicle_id=vid,
                    service_date=last_date,
                    service_odometer=last_oil_odo,
                    service_type=SERVICE_OIL_AND_TIRE,
                    notes="Initial break-in oil change & tire rotation.",
                )
            )
            log_counter += 1
            continue

        older_date_1 = last_date - timedelta(days=180)
        older_odo_1 = max(500, last_oil_odo - int(rate_hint * 180))
        older_date_2 = last_date - timedelta(days=90)
        older_odo_2 = max(older_odo_1 + 500, last_oil_odo - int(rate_hint * 90))

        history.append(
            ServiceRecord(
                log_id=f"LOG-{log_counter:04d}",
                vehicle_id=vid,
                service_date=older_date_1,
                service_odometer=older_odo_1,
                service_type=SERVICE_OIL_AND_TIRE,
                notes="Routine 5,000 mi oil change & tire rotation completed.",
            )
        )
        log_counter += 1
        history.append(
            ServiceRecord(
                log_id=f"LOG-{log_counter:04d}",
                vehicle_id=vid,
                service_date=older_date_2,
                service_odometer=older_odo_2,
                service_type=SERVICE_OIL_AND_TIRE,
                notes="Multi-point inspection passed; oil and tire rotation logged.",
            )
        )
        log_counter += 1
        history.append(
            ServiceRecord(
                log_id=f"LOG-{log_counter:04d}",
                vehicle_id=vid,
                service_date=last_date,
                service_odometer=last_oil_odo,
                service_type=SERVICE_OIL_AND_TIRE,
                notes="Completed on schedule at fleet bay.",
            )
        )
        log_counter += 1

    return vehicles, history


def generate_default_odometer_history(
    reference_date: date | None = None,
) -> list[OdometerEntry]:
    """Build realistic daily mileage entries for the default 16-vehicle sample fleet."""
    ref = reference_date or date.today()
    specs = [
        ("TRK-204", 112350, 62),
        ("VAN-102", 76410, 65),
        ("VAN-107", 47290, 48),
        ("SED-303", 41200, 40),
        ("TRK-201", 75740, 66),
        ("VAN-105", 55680, 61),
        ("VAN-109", 46720, 45),
        ("SED-301", 28450, 38),
        ("TRK-206", 140620, 54),
        ("VAN-101", 33100, 49),
        ("VAN-103", 71900, 52),
        ("TRK-202", 61250, 66),
        ("TRK-203", 96800, 60),
        ("SED-302", 22950, 39),
        ("SED-304", 9840, 45),
        ("VAN-110", 6200, 45),
    ]

    entries: list[OdometerEntry] = []
    counter = 1
    for vid, cur_odo, rate_hint in specs:
        if vid == "VAN-110":
            continue
        if vid == "SED-304":
            entries.append(
                OdometerEntry(
                    entry_id=f"ODO-{counter:04d}",
                    vehicle_id=vid,
                    reading_date=ref,
                    odometer=cur_odo,
                    notes="Initial daily check-in reading.",
                )
            )
            counter += 1
            continue

        # Generate 5 daily mileage entries ending on `ref` at `cur_odo`.
        for days_ago in (4, 3, 2, 1, 0):
            reading_date = ref - timedelta(days=days_ago)
            odo_val = max(0, cur_odo - (days_ago * rate_hint))
            entries.append(
                OdometerEntry(
                    entry_id=f"ODO-{counter:04d}",
                    vehicle_id=vid,
                    reading_date=reading_date,
                    odometer=odo_val,
                    notes="Daily route check-in." if days_ago > 0 else "End-of-shift odometer log.",
                )
            )
            counter += 1

    return entries


def ensure_sample_data(
    vehicles_path: Path = DEFAULT_VEHICLES_PATH,
    history_path: Path = DEFAULT_HISTORY_PATH,
    odometer_path: Path = DEFAULT_ODOMETER_PATH,
    reference_date: date | None = None,
) -> list[str]:
    """Recreate missing sample CSV files so the application can recover cleanly."""
    notices: list[str] = []
    need_vehicles = not vehicles_path.exists()
    need_history = not history_path.exists()
    need_odometer = not odometer_path.exists()
    if not need_vehicles and not need_history and not need_odometer:
        return notices

    sample_vehicles, sample_history = generate_default_sample_data(reference_date=reference_date)
    if need_vehicles:
        save_vehicles(sample_vehicles, vehicles_path)
        notices.append(f"Auto-recovered missing fleet file at {vehicles_path.name}.")
    if need_history:
        save_service_history(sample_history, history_path)
        notices.append(f"Auto-recovered missing history file at {history_path.name}.")
    if need_odometer:
        sample_odo = generate_default_odometer_history(reference_date=reference_date)
        save_odometer_history(sample_odo, odometer_path)
        notices.append(f"Auto-recovered missing odometer file at {odometer_path.name}.")
    return notices


def load_vehicles(
    csv_path: Path = DEFAULT_VEHICLES_PATH,
    auto_recover: bool = True,
) -> tuple[list[Vehicle], list[str]]:
    """Load and validate fleet vehicles from CSV, skipping corrupted rows safely."""
    warnings: list[str] = []
    if not csv_path.exists():
        if auto_recover:
            sample_vehicles, _ = generate_default_sample_data()
            save_vehicles(sample_vehicles, csv_path)
            warnings.append(f"Missing {csv_path.name}; auto-recovered default 16-vehicle dataset.")
        else:
            return [], [f"Vehicles CSV not found: {csv_path}"]

    vehicles: list[Vehicle] = []
    seen_keys: set[tuple[str, str]] = set()

    try:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fieldnames = set(reader.fieldnames or [])
            missing_cols = REQUIRED_VEHICLE_COLUMNS - fieldnames
            if missing_cols:
                cols_str = ", ".join(sorted(missing_cols))
                warnings.append(
                    f"Schema error in {csv_path.name}: missing required columns ({cols_str})."
                )
                return [], warnings

            for row_num, row in enumerate(reader, start=2):
                try:
                    raw_id = (row.get("vehicle_id") or "").strip().upper()
                    if not raw_id:
                        raise FleetValidationError("missing vehicle_id")

                    name = (row.get("vehicle_name") or "").strip()
                    if not name:
                        raise FleetValidationError("missing vehicle_name")

                    vtype = (row.get("vehicle_type") or "").strip() or "Commercial Vehicle"
                    stype = (row.get("service_type") or "").strip()
                    if not stype:
                        raise FleetValidationError("missing service_type")

                    schedule_key = (raw_id, stype.lower())
                    if schedule_key in seen_keys:
                        raise FleetValidationError(
                            f"duplicate schedule '{raw_id} / {stype}'"
                        )

                    current_odo = parse_non_negative_int(
                        row.get("current_odometer", ""), field_name="current_odometer"
                    )
                    interval_miles = parse_positive_int(
                        row.get("interval_miles", ""), field_name="interval_miles"
                    )
                    interval_days = parse_positive_int(
                        row.get("interval_days", ""), field_name="interval_days"
                    )
                    last_date = parse_date(
                        row.get("last_service_date", ""), field_name="last_service_date"
                    )
                    last_odo = parse_non_negative_int(
                        row.get("last_service_odometer", ""), field_name="last_service_odometer"
                    )

                    raw_next_miles = (row.get("next_due_miles") or "").strip()
                    next_due_miles = (
                        parse_non_negative_int(raw_next_miles, field_name="next_due_miles")
                        if raw_next_miles
                        else last_odo + interval_miles
                    )

                    raw_next_date = (row.get("next_due_date") or "").strip()
                    next_due_date = (
                        parse_date(raw_next_date, field_name="next_due_date")
                        if raw_next_date
                        else last_date + timedelta(days=interval_days)
                    )

                    seen_keys.add(schedule_key)
                    vehicles.append(
                        Vehicle(
                            vehicle_id=raw_id,
                            vehicle_name=name,
                            vehicle_type=vtype,
                            service_type=stype,
                            current_odometer=current_odo,
                            interval_miles=interval_miles,
                            interval_days=interval_days,
                            last_service_date=last_date,
                            last_service_odometer=last_odo,
                            next_due_miles=next_due_miles,
                            next_due_date=next_due_date,
                        )
                    )
                except FleetValidationError as exc:
                    warnings.append(f"{csv_path.name} row {row_num} skipped: {exc}")
    except OSError as exc:
        warnings.append(f"Could not read {csv_path.name}: {exc}")

    return vehicles, warnings


def load_service_history(
    csv_path: Path = DEFAULT_HISTORY_PATH,
    auto_recover: bool = True,
) -> tuple[list[ServiceRecord], list[str]]:
    """Load and validate historical service records from CSV."""
    warnings: list[str] = []
    if not csv_path.exists():
        if auto_recover:
            _, sample_history = generate_default_sample_data()
            save_service_history(sample_history, csv_path)
            warnings.append(f"Missing {csv_path.name}; auto-recovered default service history.")
        else:
            return [], [f"Service history CSV not found: {csv_path}"]

    records: list[ServiceRecord] = []
    try:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fieldnames = set(reader.fieldnames or [])
            missing_cols = REQUIRED_HISTORY_COLUMNS - fieldnames
            if missing_cols:
                cols_str = ", ".join(sorted(missing_cols))
                warnings.append(
                    f"Schema error in {csv_path.name}: missing required columns ({cols_str})."
                )
                return [], warnings

            for row_num, row in enumerate(reader, start=2):
                try:
                    log_id = (row.get("log_id") or "").strip()
                    vehicle_id = (row.get("vehicle_id") or "").strip().upper()
                    service_type = (row.get("service_type") or "").strip()
                    if not log_id:
                        raise FleetValidationError("missing log_id")
                    if not vehicle_id:
                        raise FleetValidationError("missing vehicle_id")
                    if not service_type:
                        raise FleetValidationError("missing service_type")

                    sdate = parse_date(row.get("service_date", ""), field_name="service_date")
                    sodo = parse_non_negative_int(
                        row.get("service_odometer", ""), field_name="service_odometer"
                    )
                    notes = (row.get("notes") or "").strip()

                    records.append(
                        ServiceRecord(
                            log_id=log_id,
                            vehicle_id=vehicle_id,
                            service_date=sdate,
                            service_odometer=sodo,
                            service_type=service_type,
                            notes=notes,
                        )
                    )
                except FleetValidationError as exc:
                    warnings.append(f"{csv_path.name} row {row_num} skipped: {exc}")
    except OSError as exc:
        warnings.append(f"Could not read {csv_path.name}: {exc}")

    return records, warnings


def load_odometer_history(
    csv_path: Path = DEFAULT_ODOMETER_PATH,
    auto_recover: bool = True,
) -> tuple[list[OdometerEntry], list[str]]:
    """Load and validate daily/periodic odometer entries from CSV."""
    warnings: list[str] = []
    if not csv_path.exists():
        if auto_recover:
            sample_entries = generate_default_odometer_history()
            save_odometer_history(sample_entries, csv_path)
            warnings.append(f"Missing {csv_path.name}; auto-recovered default daily mileage logs.")
        else:
            return [], [f"Odometer history CSV not found: {csv_path}"]

    entries: list[OdometerEntry] = []
    try:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fieldnames = set(reader.fieldnames or [])
            missing_cols = REQUIRED_ODOMETER_COLUMNS - fieldnames
            if missing_cols:
                cols_str = ", ".join(sorted(missing_cols))
                warnings.append(
                    f"Schema error in {csv_path.name}: missing required columns ({cols_str})."
                )
                return [], warnings

            for row_num, row in enumerate(reader, start=2):
                try:
                    entry_id = (row.get("entry_id") or "").strip()
                    vehicle_id = (row.get("vehicle_id") or "").strip().upper()
                    if not entry_id:
                        raise FleetValidationError("missing entry_id")
                    if not vehicle_id:
                        raise FleetValidationError("missing vehicle_id")

                    rdate = parse_date(row.get("reading_date", ""), field_name="reading_date")
                    odo = parse_non_negative_int(row.get("odometer", ""), field_name="odometer")
                    notes = (row.get("notes") or "").strip()

                    entries.append(
                        OdometerEntry(
                            entry_id=entry_id,
                            vehicle_id=vehicle_id,
                            reading_date=rdate,
                            odometer=odo,
                            notes=notes,
                        )
                    )
                except FleetValidationError as exc:
                    warnings.append(f"{csv_path.name} row {row_num} skipped: {exc}")
    except OSError as exc:
        warnings.append(f"Could not read {csv_path.name}: {exc}")

    return entries, warnings


def save_odometer_history(
    entries: list[OdometerEntry], csv_path: Path = DEFAULT_ODOMETER_PATH
) -> Path:
    """Persist daily/periodic odometer entries to CSV."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=ODOMETER_FIELDNAMES)
        writer.writeheader()
        for entry in entries:
            writer.writerow(
                {
                    "entry_id": entry.entry_id,
                    "vehicle_id": entry.vehicle_id,
                    "reading_date": entry.reading_date.isoformat(),
                    "odometer": entry.odometer,
                    "notes": entry.notes,
                }
            )
    return csv_path


def save_vehicles(vehicles: list[Vehicle], csv_path: Path = DEFAULT_VEHICLES_PATH) -> Path:
    """Persist all fleet vehicles to CSV."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=VEHICLE_FIELDNAMES)
        writer.writeheader()
        for v in vehicles:
            writer.writerow(
                {
                    "vehicle_id": v.vehicle_id,
                    "vehicle_name": v.vehicle_name,
                    "vehicle_type": v.vehicle_type,
                    "service_type": v.service_type,
                    "current_odometer": v.current_odometer,
                    "interval_miles": v.interval_miles,
                    "interval_days": v.interval_days,
                    "last_service_date": v.last_service_date.isoformat(),
                    "last_service_odometer": v.last_service_odometer,
                    "next_due_miles": v.next_due_miles,
                    "next_due_date": v.next_due_date.isoformat(),
                }
            )
    return csv_path


def save_service_history(
    history: list[ServiceRecord], csv_path: Path = DEFAULT_HISTORY_PATH
) -> Path:
    """Persist historical service records to CSV."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=HISTORY_FIELDNAMES)
        writer.writeheader()
        for rec in history:
            writer.writerow(
                {
                    "log_id": rec.log_id,
                    "vehicle_id": rec.vehicle_id,
                    "service_date": rec.service_date.isoformat(),
                    "service_odometer": rec.service_odometer,
                    "service_type": rec.service_type,
                    "notes": rec.notes,
                }
            )
    return csv_path


def export_reminder_batch(
    queue_items: list[QueueItem],
    export_dir: Path = EXPORTS_DIR,
    export_date: date | None = None,
) -> tuple[Path, Path]:
    """Export actionable (OVERDUE and DUE SOON) vehicles to CSV and dispatch TXT files.

    Returns (csv_path, txt_path).
    """
    ref_date = export_date or date.today()
    date_stamp = ref_date.isoformat()
    export_dir.mkdir(parents=True, exist_ok=True)

    actionable = [
        item for item in queue_items if item.status in (STATUS_OVERDUE, STATUS_DUE_SOON)
    ]
    overdue_items = [item for item in actionable if item.status == STATUS_OVERDUE]
    due_soon_items = [item for item in actionable if item.status == STATUS_DUE_SOON]

    csv_path = export_dir / f"reminder_queue_{date_stamp}.csv"
    txt_path = export_dir / f"dispatch_notices_{date_stamp}.txt"

    export_fields = [
        "vehicle_id",
        "vehicle_name",
        "vehicle_type",
        "service_type",
        "status",
        "reason",
        "current_odometer",
        "next_due_miles",
        "remaining_miles",
        "next_due_date",
        "days_until_date_due",
        "avg_daily_miles",
        "est_days_left",
    ]

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=export_fields)
        writer.writeheader()
        for item in actionable:
            v = item.vehicle
            writer.writerow(
                {
                    "vehicle_id": v.vehicle_id,
                    "vehicle_name": v.vehicle_name,
                    "vehicle_type": v.vehicle_type,
                    "service_type": v.service_type,
                    "status": item.status,
                    "reason": item.reason,
                    "current_odometer": v.current_odometer,
                    "next_due_miles": v.next_due_miles,
                    "remaining_miles": item.remaining_miles,
                    "next_due_date": v.next_due_date.isoformat(),
                    "days_until_date_due": item.days_until_date_due,
                    "avg_daily_miles": f"{item.avg_daily_miles:.1f}",
                    "est_days_left": f"{item.est_days_left:.1f}",
                }
            )

    lines: list[str] = [
        "=" * 72,
        "PREVENTIVE SERVICE & MILEAGE REMINDER DISPATCH",
        f"Generated Date : {date_stamp}",
        f"Actionable Fleet Items: {len(actionable)} "
        f"({len(overdue_items)} OVERDUE, {len(due_soon_items)} DUE SOON)",
        "=" * 72,
        "",
    ]

    if not actionable:
        lines.append("All fleet vehicles are currently within preventive service thresholds (OK).")
    else:
        if overdue_items:
            lines.extend(
                [
                    "-" * 72,
                    f"SECTION 1: OVERDUE — IMMEDIATE SHOP DISPATCH ({len(overdue_items)})",
                    "-" * 72,
                ]
            )
            for item in overdue_items:
                v = item.vehicle
                lines.extend(
                    [
                        f"[{v.vehicle_id}] {v.vehicle_name} ({v.vehicle_type})",
                        f"  Service Required : {v.service_type}",
                        f"  Urgency / Reason : {item.status} — {item.reason}",
                        f"  Odometer Status  : {v.current_odometer:,} mi (Due at {v.next_due_miles:,} mi)",
                        f"  Date Threshold   : {v.next_due_date.isoformat()} | Burn Rate: {item.avg_daily_miles:.1f} mi/day",
                        "  Action           : Pull from active route or schedule immediate bay slot.",
                        "",
                    ]
                )

        if due_soon_items:
            lines.extend(
                [
                    "-" * 72,
                    f"SECTION 2: DUE SOON — SCHEDULE PREVENTIVE SERVICE ({len(due_soon_items)})",
                    "-" * 72,
                ]
            )
            for item in due_soon_items:
                v = item.vehicle
                lines.extend(
                    [
                        f"[{v.vehicle_id}] {v.vehicle_name} ({v.vehicle_type})",
                        f"  Service Required : {v.service_type}",
                        f"  Urgency / Reason : {item.status} — {item.reason}",
                        f"  Odometer Status  : {v.current_odometer:,} mi (Due at {v.next_due_miles:,} mi, {item.remaining_miles:,} mi left)",
                        f"  Date Threshold   : {v.next_due_date.isoformat()} | Est. Days Left: {item.est_days_left:.1f} days ({item.avg_daily_miles:.1f} mi/day)",
                        "  Action           : Assign upcoming maintenance window before threshold is crossed.",
                        "",
                    ]
                )

    txt_path.write_text("\n".join(lines), encoding="utf-8")
    return csv_path, txt_path


def export_vehicle_record_txt(
    summary: VehicleServiceSummary,
    export_dir: Path = EXPORTS_DIR,
    export_date: date | None = None,
) -> Path:
    """Export a single vehicle's complete schedule statuses and service log history."""
    ref_date = export_date or date.today()
    date_stamp = ref_date.isoformat()
    export_dir.mkdir(parents=True, exist_ok=True)
    safe_id = summary.vehicle_id.strip().upper().replace(" ", "_")
    txt_path = export_dir / f"vehicle_record_{safe_id}_{date_stamp}.txt"

    rate_label = (
        f"{summary.avg_daily_miles:.1f} mi/day (45 mi/day fallback)"
        if summary.used_fallback_rate
        else f"{summary.avg_daily_miles:.1f} mi/day ({summary.rate_source.replace('_', ' ')})"
    )

    lines: list[str] = [
        "=" * 72,
        f"COMPLETE VEHICLE SERVICE RECORD — {summary.vehicle_id}",
        f"Generated Date   : {date_stamp}",
        f"Vehicle          : {summary.vehicle_name} ({summary.vehicle_type})",
        f"Current Odometer : {summary.current_odometer:,} mi",
        f"Avg Burn Rate    : {rate_label}",
        "=" * 72,
        "",
        "PREVENTIVE MAINTENANCE SCHEDULES",
        "-" * 72,
    ]

    for item in summary.schedule_items:
        v = item.vehicle
        lines.extend(
            [
                f"• {v.service_type} [{item.status}] — {item.reason}",
                f"  Interval: Every {v.interval_miles:,} mi / {v.interval_days} days  |  "
                f"Last: {v.last_service_date.isoformat()} @ {v.last_service_odometer:,} mi  |  "
                f"Next Due: {v.next_due_miles:,} mi or {v.next_due_date.isoformat()}",
            ]
        )

    lines.extend(["", f"HISTORICAL SERVICE LOGS ({len(summary.service_logs)})", "-" * 72])
    if not summary.service_logs:
        lines.append("No historical maintenance events logged yet.")
    else:
        for rec in summary.service_logs:
            note_text = rec.notes or "No technician notes."
            lines.append(
                f"[{rec.log_id}] {rec.service_date.isoformat()}  |  {rec.service_odometer:,} mi  |  "
                f"{rec.service_type}  |  {note_text}"
            )

    lines.extend(["", f"DAILY MILEAGE ENTRIES ({len(summary.odometer_entries)})", "-" * 72])
    if not summary.odometer_entries:
        lines.append("No daily mileage entries logged yet.")
    else:
        for entry in summary.odometer_entries:
            note_text = entry.notes or "No notes."
            lines.append(
                f"[{entry.entry_id}] {entry.reading_date.isoformat()}  |  {entry.odometer:,} mi  |  {note_text}"
            )

    txt_path.write_text("\n".join(lines), encoding="utf-8")
    return txt_path


def export_vehicle_record_csv(
    summary: VehicleServiceSummary,
    export_dir: Path = EXPORTS_DIR,
    export_date: date | None = None,
) -> Path:
    """Export a single vehicle's service logs and schedules as a structured CSV."""
    ref_date = export_date or date.today()
    date_stamp = ref_date.isoformat()
    export_dir.mkdir(parents=True, exist_ok=True)
    safe_id = summary.vehicle_id.strip().upper().replace(" ", "_")
    csv_path = export_dir / f"vehicle_record_{safe_id}_{date_stamp}.csv"

    fields = [
        "record_kind",
        "vehicle_id",
        "vehicle_name",
        "entry_or_log_id",
        "date",
        "odometer",
        "service_type",
        "status_or_cycle",
        "next_due_miles",
        "next_due_date",
        "details_or_notes",
    ]

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for item in summary.schedule_items:
            v = item.vehicle
            writer.writerow(
                {
                    "record_kind": "SCHEDULE",
                    "vehicle_id": v.vehicle_id,
                    "vehicle_name": v.vehicle_name,
                    "entry_or_log_id": "-",
                    "date": v.last_service_date.isoformat(),
                    "odometer": v.current_odometer,
                    "service_type": v.service_type,
                    "status_or_cycle": item.status,
                    "next_due_miles": v.next_due_miles,
                    "next_due_date": v.next_due_date.isoformat(),
                    "details_or_notes": item.reason,
                }
            )
        for rec in summary.service_logs:
            writer.writerow(
                {
                    "record_kind": "SERVICE_LOG",
                    "vehicle_id": rec.vehicle_id,
                    "vehicle_name": summary.vehicle_name,
                    "entry_or_log_id": rec.log_id,
                    "date": rec.service_date.isoformat(),
                    "odometer": rec.service_odometer,
                    "service_type": rec.service_type,
                    "status_or_cycle": "COMPLETED",
                    "next_due_miles": "",
                    "next_due_date": "",
                    "details_or_notes": rec.notes,
                }
            )
        for entry in summary.odometer_entries:
            writer.writerow(
                {
                    "record_kind": "DAILY_MILEAGE",
                    "vehicle_id": entry.vehicle_id,
                    "vehicle_name": summary.vehicle_name,
                    "entry_or_log_id": entry.entry_id,
                    "date": entry.reading_date.isoformat(),
                    "odometer": entry.odometer,
                    "service_type": "Odometer Check-In",
                    "status_or_cycle": "LOGGED",
                    "next_due_miles": "",
                    "next_due_date": "",
                    "details_or_notes": entry.notes,
                }
            )
    return csv_path


def export_vehicle_record_batch(
    summary: VehicleServiceSummary,
    export_dir: Path = EXPORTS_DIR,
    export_date: date | None = None,
) -> tuple[Path, Path]:
    """Export both TXT dossier and CSV spreadsheet for a single vehicle's service record."""
    csv_path = export_vehicle_record_csv(summary, export_dir=export_dir, export_date=export_date)
    txt_path = export_vehicle_record_txt(summary, export_dir=export_dir, export_date=export_date)
    return csv_path, txt_path
