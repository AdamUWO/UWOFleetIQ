"""Pure business logic for the Preventive Service & Mileage Reminder Queue.

This module is completely decoupled from tkinter and file I/O so all
classification, usage-rate estimation, triage sorting, and validation rules
can be unit tested directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable

STATUS_OVERDUE = "OVERDUE"
STATUS_DUE_SOON = "DUE SOON"
STATUS_OK = "OK"

DUE_SOON_MILES_THRESHOLD = 500
DUE_SOON_DAYS_THRESHOLD = 14
DEFAULT_DAILY_MILES = 45.0

SERVICE_OIL_AND_TIRE = "Oil Change & Tire Rotation"
SERVICE_NEW_TIRES = "New Tires"
SERVICE_BRAKE_REPLACEMENT = "Brake Replacement"
SERVICE_FLUID_FLUSHES = "Fluid Flushes"

STANDARD_SERVICE_INTERVALS: tuple[tuple[str, int, int], ...] = (
    (SERVICE_OIL_AND_TIRE, 5000, 90),
    (SERVICE_NEW_TIRES, 47000, 1095),
    (SERVICE_BRAKE_REPLACEMENT, 56000, 1095),
    (SERVICE_FLUID_FLUSHES, 76000, 1460),
)

STATUS_PRIORITY: dict[str, int] = {
    STATUS_OVERDUE: 0,
    STATUS_DUE_SOON: 1,
    STATUS_OK: 2,
}


class FleetValidationError(ValueError):
    """Raised when fleet input data violates business or format rules."""


class OdometerRollbackError(FleetValidationError):
    """Raised when a submitted odometer reading is lower than the recorded reading."""


class VehicleNotFoundError(FleetValidationError):
    """Raised when an operation references an unknown Vehicle ID."""


class DuplicateVehicleError(FleetValidationError):
    """Raised when attempting to add a Vehicle ID that already exists."""


@dataclass
class Vehicle:
    """Represents a fleet vehicle and its preventive maintenance schedule."""

    vehicle_id: str
    vehicle_name: str
    vehicle_type: str
    service_type: str
    current_odometer: int
    interval_miles: int
    interval_days: int
    last_service_date: date
    last_service_odometer: int
    next_due_miles: int
    next_due_date: date


@dataclass
class ServiceRecord:
    """Represents a historical completed maintenance event for a vehicle."""

    log_id: str
    vehicle_id: str
    service_date: date
    service_odometer: int
    service_type: str
    notes: str = ""


@dataclass
class OdometerEntry:
    """Represents a dated daily/periodic odometer reading logged for a vehicle."""

    entry_id: str
    vehicle_id: str
    reading_date: date
    odometer: int
    notes: str = ""


@dataclass
class QueueItem:
    """Evaluated maintenance triage entry for a single vehicle."""

    vehicle: Vehicle
    status: str
    reason: str
    remaining_miles: int
    days_until_date_due: int
    days_until_mileage_due: float
    avg_daily_miles: float
    est_days_left: float
    used_fallback_rate: bool
    rate_source: str = "fallback"


@dataclass
class VehicleServiceSummary:
    """Complete maintenance dossier for a single vehicle across schedules and logs."""

    vehicle_id: str
    vehicle_name: str
    vehicle_type: str
    current_odometer: int
    avg_daily_miles: float
    used_fallback_rate: bool
    rate_source: str
    schedule_items: list[QueueItem]
    service_logs: list[ServiceRecord]
    odometer_entries: list[OdometerEntry]


def parse_date(value: str | date, field_name: str = "date") -> date:
    """Parse a YYYY-MM-DD string or date object into a datetime.date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise FleetValidationError(f"Invalid {field_name}: expected YYYY-MM-DD text.")
    cleaned = value.strip()
    if not cleaned:
        raise FleetValidationError(f"Missing {field_name}: expected YYYY-MM-DD format.")
    try:
        return datetime.strptime(cleaned, "%Y-%m-%d").date()
    except ValueError as exc:
        raise FleetValidationError(
            f"Invalid {field_name} '{cleaned}': expected YYYY-MM-DD format."
        ) from exc


def parse_non_negative_int(value: str | int, field_name: str = "value") -> int:
    """Parse a non-negative integer, rejecting floats, blanks, and non-numeric text."""
    if isinstance(value, bool):
        raise FleetValidationError(f"Invalid {field_name}: expected a whole number.")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            raise FleetValidationError(f"Missing {field_name}: please enter a number.")
        try:
            parsed = int(cleaned)
        except ValueError as exc:
            raise FleetValidationError(
                f"Invalid {field_name} '{value.strip()}': must be a whole number."
            ) from exc
    else:
        raise FleetValidationError(f"Invalid {field_name}: must be a whole number.")

    if parsed < 0:
        raise FleetValidationError(f"Invalid {field_name} ({parsed}): cannot be negative.")
    return parsed


def parse_positive_int(value: str | int, field_name: str = "value") -> int:
    """Parse a strictly positive integer (> 0)."""
    parsed = parse_non_negative_int(value, field_name=field_name)
    if parsed <= 0:
        raise FleetValidationError(
            f"Invalid {field_name} ({parsed}): must be greater than zero."
        )
    return parsed


def _compute_span_rate(points: list[tuple[date, int]]) -> float | None:
    """Compute miles/day between the earliest and latest (date, odometer) points."""
    if len(points) < 2:
        return None
    ordered = sorted(points, key=lambda p: (p[0], p[1]))
    delta_days = (ordered[-1][0] - ordered[0][0]).days
    delta_miles = ordered[-1][1] - ordered[0][1]
    if delta_days <= 0 or delta_miles <= 0:
        return None
    return round(delta_miles / delta_days, 2)


def calculate_avg_daily_miles_with_source(
    records: Iterable[ServiceRecord] = (),
    fallback_daily_miles: float = DEFAULT_DAILY_MILES,
    odometer_entries: Iterable[OdometerEntry] = (),
) -> tuple[float, bool, str]:
    """Calculate average daily mileage burn rate prioritizing daily mileage entries.

    Returns (avg_daily_miles, used_fallback, source), where `source` is one of
    'daily_entries', 'service_history', 'combined', or 'fallback'.
    """
    if fallback_daily_miles <= 0:
        raise FleetValidationError("Fallback daily miles must be greater than zero.")

    daily_points = [(e.reading_date, e.odometer) for e in odometer_entries]
    daily_rate = _compute_span_rate(daily_points)
    if daily_rate is not None:
        return (daily_rate, False, "daily_entries")

    service_points = [(r.service_date, r.service_odometer) for r in records]
    combined_rate = _compute_span_rate(daily_points + service_points)
    if combined_rate is not None:
        source = "combined" if daily_points else "service_history"
        return (combined_rate, False, source)

    return (float(fallback_daily_miles), True, "fallback")


def calculate_avg_daily_miles(
    records: Iterable[ServiceRecord] = (),
    fallback_daily_miles: float = DEFAULT_DAILY_MILES,
    odometer_entries: Iterable[OdometerEntry] = (),
) -> tuple[float, bool]:
    """Calculate average daily mileage burn rate, returning (avg_daily_miles, used_fallback)."""
    rate, used_fallback, _source = calculate_avg_daily_miles_with_source(
        records=records,
        fallback_daily_miles=fallback_daily_miles,
        odometer_entries=odometer_entries,
    )
    return (rate, used_fallback)


def _pluralize_days(count: int) -> str:
    return "1 day" if abs(count) == 1 else f"{count} days"


def _build_reason(
    status: str,
    remaining_miles: int,
    days_until_date_due: int,
    days_until_mileage_due: float,
    due_soon_miles: int,
    due_soon_days: int,
) -> str:
    """Generate a concise human-readable triage reason for a vehicle."""
    if status == STATUS_OVERDUE:
        overdue_miles = max(0, -remaining_miles)
        overdue_days = max(0, -days_until_date_due)
        at_mile_limit = remaining_miles == 0

        if (overdue_miles > 0 or at_mile_limit) and overdue_days > 0:
            mile_part = f"{overdue_miles:,} mi" if overdue_miles > 0 else "0 mi (at limit)"
            return f"Overdue by {mile_part} & {_pluralize_days(overdue_days)}"
        if overdue_miles > 0:
            return f"Overdue by {overdue_miles:,} mi"
        if at_mile_limit:
            return "Overdue (mileage limit reached)"
        return f"Overdue by {_pluralize_days(overdue_days)}"

    if status == STATUS_DUE_SOON:
        mileage_trigger = remaining_miles <= due_soon_miles
        date_trigger = days_until_date_due <= due_soon_days

        if date_trigger and (not mileage_trigger or days_until_date_due <= days_until_mileage_due):
            if days_until_date_due == 0:
                return "Due today (date)"
            return f"Due in {_pluralize_days(days_until_date_due)} (date)"

        est_mile_days = max(0, round(days_until_mileage_due))
        return f"Due in ~{_pluralize_days(est_mile_days)} (est. mileage rate)"

    return f"OK ({remaining_miles:,} mi / {_pluralize_days(days_until_date_due)} left)"


def classify_vehicle(
    vehicle: Vehicle,
    history: Iterable[ServiceRecord] = (),
    reference_date: date | None = None,
    fallback_daily_miles: float = DEFAULT_DAILY_MILES,
    due_soon_miles: int = DUE_SOON_MILES_THRESHOLD,
    due_soon_days: int = DUE_SOON_DAYS_THRESHOLD,
    odometer_entries: Iterable[OdometerEntry] = (),
) -> QueueItem:
    """Evaluate a single vehicle against dual-trigger urgency and usage-rate rules."""
    ref_date = reference_date or date.today()
    avg_daily_miles, used_fallback, rate_source = calculate_avg_daily_miles_with_source(
        history,
        fallback_daily_miles=fallback_daily_miles,
        odometer_entries=odometer_entries,
    )

    remaining_miles = vehicle.next_due_miles - vehicle.current_odometer
    days_until_date_due = (vehicle.next_due_date - ref_date).days
    days_until_mileage_due = remaining_miles / avg_daily_miles
    est_days_left = min(days_until_mileage_due, float(days_until_date_due))

    if vehicle.current_odometer >= vehicle.next_due_miles or ref_date > vehicle.next_due_date:
        status = STATUS_OVERDUE
    elif remaining_miles <= due_soon_miles or days_until_date_due <= due_soon_days:
        status = STATUS_DUE_SOON
    else:
        status = STATUS_OK

    reason = _build_reason(
        status=status,
        remaining_miles=remaining_miles,
        days_until_date_due=days_until_date_due,
        days_until_mileage_due=days_until_mileage_due,
        due_soon_miles=due_soon_miles,
        due_soon_days=due_soon_days,
    )

    return QueueItem(
        vehicle=vehicle,
        status=status,
        reason=reason,
        remaining_miles=remaining_miles,
        days_until_date_due=days_until_date_due,
        days_until_mileage_due=round(days_until_mileage_due, 1),
        avg_daily_miles=avg_daily_miles,
        est_days_left=round(est_days_left, 1),
        used_fallback_rate=used_fallback,
        rate_source=rate_source,
    )


def build_reminder_queue(
    vehicles: Iterable[Vehicle],
    history: Iterable[ServiceRecord] = (),
    reference_date: date | None = None,
    actionable_only: bool = False,
    fallback_daily_miles: float = DEFAULT_DAILY_MILES,
    odometer_entries: Iterable[OdometerEntry] = (),
) -> list[QueueItem]:
    """Classify and triage-sort all fleet vehicles into a prioritized reminder queue."""
    ref_date = reference_date or date.today()
    history_by_vehicle: dict[str, list[ServiceRecord]] = {}
    for record in history:
        key = record.vehicle_id.strip().upper()
        history_by_vehicle.setdefault(key, []).append(record)

    entries_by_vehicle: dict[str, list[OdometerEntry]] = {}
    for entry in odometer_entries:
        key = entry.vehicle_id.strip().upper()
        entries_by_vehicle.setdefault(key, []).append(entry)

    items = [
        classify_vehicle(
            vehicle=vehicle,
            history=history_by_vehicle.get(vehicle.vehicle_id.strip().upper(), ()),
            reference_date=ref_date,
            fallback_daily_miles=fallback_daily_miles,
            odometer_entries=entries_by_vehicle.get(vehicle.vehicle_id.strip().upper(), ()),
        )
        for vehicle in vehicles
    ]

    items.sort(
        key=lambda item: (
            STATUS_PRIORITY[item.status],
            item.est_days_left,
            item.remaining_miles,
            item.days_until_date_due,
            item.vehicle.vehicle_id,
            item.vehicle.service_type,
        )
    )

    if actionable_only:
        return [item for item in items if item.status in (STATUS_OVERDUE, STATUS_DUE_SOON)]
    return items


def summarize_queue(items: Iterable[QueueItem]) -> dict[str, int]:
    """Return KPI counts across evaluated queue items and distinct vehicles."""
    counts = {"total": 0, "vehicles": 0, "overdue": 0, "due_soon": 0, "ok": 0, "actionable": 0}
    vehicle_ids: set[str] = set()
    for item in items:
        counts["total"] += 1
        vehicle_ids.add(item.vehicle.vehicle_id.strip().upper())
        if item.status == STATUS_OVERDUE:
            counts["overdue"] += 1
            counts["actionable"] += 1
        elif item.status == STATUS_DUE_SOON:
            counts["due_soon"] += 1
            counts["actionable"] += 1
        else:
            counts["ok"] += 1
    counts["vehicles"] = len(vehicle_ids)
    return counts


def find_vehicle_schedules(vehicles: Iterable[Vehicle], vehicle_id: str) -> list[Vehicle]:
    """Return all preventive maintenance schedule rows for a Vehicle ID."""
    normalized = vehicle_id.strip().upper() if isinstance(vehicle_id, str) else ""
    if not normalized:
        raise VehicleNotFoundError("Vehicle ID cannot be empty.")
    matches = [v for v in vehicles if v.vehicle_id.strip().upper() == normalized]
    if not matches:
        raise VehicleNotFoundError(f"Vehicle ID '{vehicle_id.strip()}' was not found in the fleet.")
    return matches


def find_vehicle(
    vehicles: Iterable[Vehicle],
    vehicle_id: str,
    service_type: str | None = None,
) -> Vehicle:
    """Locate a vehicle schedule by ID (and optional service type) or raise VehicleNotFoundError."""
    matches = find_vehicle_schedules(vehicles, vehicle_id)
    if service_type is None:
        return matches[0]
    norm_service = service_type.strip().lower()
    for vehicle in matches:
        if vehicle.service_type.strip().lower() == norm_service:
            return vehicle
    raise VehicleNotFoundError(
        f"Service schedule '{service_type.strip()}' was not found for '{matches[0].vehicle_id}'."
    )


def get_vehicle_service_record(
    vehicles: Iterable[Vehicle],
    history: Iterable[ServiceRecord],
    vehicle_id: str,
    reference_date: date | None = None,
    fallback_daily_miles: float = DEFAULT_DAILY_MILES,
    odometer_entries: Iterable[OdometerEntry] = (),
) -> VehicleServiceSummary:
    """Assemble the complete preventive schedule statuses, daily mileage entries, and service logs."""
    matches = find_vehicle_schedules(vehicles, vehicle_id)
    normalized_id = matches[0].vehicle_id.strip().upper()
    ref_date = reference_date or date.today()

    vehicle_logs = sorted(
        (r for r in history if r.vehicle_id.strip().upper() == normalized_id),
        key=lambda r: (r.service_date, r.service_odometer, r.log_id),
        reverse=True,
    )
    vehicle_entries = sorted(
        (e for e in odometer_entries if e.vehicle_id.strip().upper() == normalized_id),
        key=lambda e: (e.reading_date, e.odometer, e.entry_id),
        reverse=True,
    )
    avg_daily_miles, used_fallback, rate_source = calculate_avg_daily_miles_with_source(
        vehicle_logs,
        fallback_daily_miles=fallback_daily_miles,
        odometer_entries=vehicle_entries,
    )
    schedule_items = build_reminder_queue(
        matches,
        vehicle_logs,
        reference_date=ref_date,
        actionable_only=False,
        fallback_daily_miles=fallback_daily_miles,
        odometer_entries=vehicle_entries,
    )

    primary = matches[0]
    return VehicleServiceSummary(
        vehicle_id=primary.vehicle_id,
        vehicle_name=primary.vehicle_name,
        vehicle_type=primary.vehicle_type,
        current_odometer=max(v.current_odometer for v in matches),
        avg_daily_miles=avg_daily_miles,
        used_fallback_rate=used_fallback,
        rate_source=rate_source,
        schedule_items=schedule_items,
        service_logs=vehicle_logs,
        odometer_entries=vehicle_entries,
    )


def _next_odometer_entry_id(entries: Iterable[OdometerEntry]) -> str:
    """Generate the next sequential ODO-XXXX identifier."""
    max_num = 0
    for entry in entries:
        if entry.entry_id.startswith("ODO-"):
            suffix = entry.entry_id[4:]
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
    return f"ODO-{max_num + 1:04d}"


def log_odometer_reading(
    vehicles: list[Vehicle],
    vehicle_id: str,
    new_odometer: int | str,
    reading_date: date | str | None = None,
    odometer_history: list[OdometerEntry] | None = None,
    notes: str = "",
) -> Vehicle:
    """Validate and apply a new odometer reading across all schedules for a vehicle.

    Rejects readings below the vehicle's last recorded odometer to prevent
    accidental rollbacks or digit-drop typos. When `odometer_history` is passed,
    records a dated OdometerEntry for future burn-rate estimation.
    """
    matches = find_vehicle_schedules(vehicles, vehicle_id)
    parsed_odometer = parse_non_negative_int(new_odometer, field_name="new odometer")
    parsed_date = parse_date(reading_date, field_name="reading date") if reading_date else date.today()
    last_recorded = max(v.current_odometer for v in matches)

    if parsed_odometer < last_recorded:
        raise OdometerRollbackError(
            f"Odometer rollback rejected for {matches[0].vehicle_id}: "
            f"entered {parsed_odometer:,} mi, which is less than the last "
            f"recorded odometer of {last_recorded:,} mi."
        )

    for v in matches:
        v.current_odometer = parsed_odometer

    if odometer_history is not None:
        odometer_history.append(
            OdometerEntry(
                entry_id=_next_odometer_entry_id(odometer_history),
                vehicle_id=matches[0].vehicle_id,
                reading_date=parsed_date,
                odometer=parsed_odometer,
                notes=notes.strip() if isinstance(notes, str) else "",
            )
        )
    return matches[0]


def remove_vehicle(
    vehicles: list[Vehicle],
    vehicle_id: str,
    history: list[ServiceRecord] | None = None,
    odometer_history: list[OdometerEntry] | None = None,
    remove_logs: bool = False,
) -> int:
    """Remove a sold or retired vehicle (all its schedules) from the active fleet.

    Optionally purges matching entries from `history` and `odometer_history` when
    `remove_logs=True`. Returns the number of removed schedule rows.
    """
    matches = find_vehicle_schedules(vehicles, vehicle_id)
    normalized_id = matches[0].vehicle_id.strip().upper()

    vehicles[:] = [v for v in vehicles if v.vehicle_id.strip().upper() != normalized_id]
    if remove_logs:
        if history is not None:
            history[:] = [r for r in history if r.vehicle_id.strip().upper() != normalized_id]
        if odometer_history is not None:
            odometer_history[:] = [
                e for e in odometer_history if e.vehicle_id.strip().upper() != normalized_id
            ]
    return len(matches)


def _next_log_id(history: Iterable[ServiceRecord]) -> str:
    """Generate the next sequential LOG-XXXX identifier."""
    max_num = 0
    for record in history:
        if record.log_id.startswith("LOG-"):
            suffix = record.log_id[4:]
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
    return f"LOG-{max_num + 1:04d}"


def record_completed_service(
    vehicles: list[Vehicle],
    history: list[ServiceRecord],
    vehicle_id: str,
    service_date: date | str,
    service_odometer: int | str,
    service_type: str,
    notes: str = "",
) -> tuple[Vehicle, ServiceRecord]:
    """Record a completed preventive service and advance that service's due thresholds.

    Appends a new ServiceRecord to `history`, updates the matching service schedule's
    last and next due milestones, and synchronizes `current_odometer` across all
    schedules belonging to the vehicle.
    """
    matches = find_vehicle_schedules(vehicles, vehicle_id)
    parsed_date = parse_date(service_date, field_name="service date")
    parsed_odometer = parse_non_negative_int(service_odometer, field_name="service odometer")

    cleaned_service_type = service_type.strip() if isinstance(service_type, str) else ""
    if not cleaned_service_type:
        raise FleetValidationError("Service type cannot be empty.")

    last_recorded = max(v.current_odometer for v in matches)
    if parsed_odometer < last_recorded:
        raise OdometerRollbackError(
            f"Service odometer rollback rejected for {matches[0].vehicle_id}: "
            f"entered {parsed_odometer:,} mi, which is less than the last "
            f"recorded odometer of {last_recorded:,} mi."
        )

    target = next(
        (v for v in matches if v.service_type.strip().lower() == cleaned_service_type.lower()),
        None,
    )
    if target is None:
        if len(matches) == 1:
            target = matches[0]
            target.service_type = cleaned_service_type
        else:
            available = ", ".join(v.service_type for v in matches)
            raise FleetValidationError(
                f"Service type '{cleaned_service_type}' is not tracked for {matches[0].vehicle_id}. "
                f"Choose one of: {available}."
            )

    for v in matches:
        v.current_odometer = max(v.current_odometer, parsed_odometer)

    target.last_service_date = parsed_date
    target.last_service_odometer = parsed_odometer
    target.next_due_miles = parsed_odometer + target.interval_miles
    target.next_due_date = parsed_date + timedelta(days=target.interval_days)

    record = ServiceRecord(
        log_id=_next_log_id(history),
        vehicle_id=target.vehicle_id,
        service_date=parsed_date,
        service_odometer=parsed_odometer,
        service_type=target.service_type,
        notes=notes.strip() if isinstance(notes, str) else "",
    )
    history.append(record)
    return target, record


def build_standard_vehicle_schedules(
    vehicle_id: str,
    vehicle_name: str,
    vehicle_type: str,
    current_odometer: int,
    last_oil_date: date,
    last_oil_odometer: int,
    primary_service_type: str = SERVICE_OIL_AND_TIRE,
    primary_interval_miles: int = 5000,
    primary_interval_days: int = 90,
    custom_intervals: dict[str, tuple[int | str, int | str]] | None = None,
) -> list[Vehicle]:
    """Create the four preventive maintenance schedules for one vehicle with optional overrides."""
    normalized_custom: dict[str, tuple[int, int]] = {}
    if custom_intervals:
        for svc_name, (raw_m, raw_d) in custom_intervals.items():
            cleaned_svc = svc_name.strip().lower()
            normalized_custom[cleaned_svc] = (
                parse_positive_int(raw_m, field_name=f"{svc_name} interval miles"),
                parse_positive_int(raw_d, field_name=f"{svc_name} interval days"),
            )

    schedules: list[Vehicle] = []
    for std_name, std_miles, std_days in STANDARD_SERVICE_INTERVALS:
        custom_pair = normalized_custom.get(std_name.lower())
        if custom_pair is not None:
            use_name = std_name
            use_miles, use_days = custom_pair
            if std_name == SERVICE_OIL_AND_TIRE or std_name == primary_service_type:
                use_last_odo = last_oil_odometer
            else:
                use_last_odo = (current_odometer // use_miles) * use_miles
            use_last_date = last_oil_date
        elif std_name == primary_service_type or (
            std_name == SERVICE_OIL_AND_TIRE
            and primary_service_type.lower() in {"oil change", "oil change & tire rotation"}
        ):
            use_name = std_name
            use_miles = primary_interval_miles
            use_days = primary_interval_days
            use_last_odo = last_oil_odometer
            use_last_date = last_oil_date
        else:
            use_name = std_name
            use_miles = std_miles
            use_days = std_days
            use_last_odo = (current_odometer // std_miles) * std_miles
            use_last_date = last_oil_date

        schedules.append(
            Vehicle(
                vehicle_id=vehicle_id,
                vehicle_name=vehicle_name,
                vehicle_type=vehicle_type,
                service_type=use_name,
                current_odometer=current_odometer,
                interval_miles=use_miles,
                interval_days=use_days,
                last_service_date=use_last_date,
                last_service_odometer=use_last_odo,
                next_due_miles=use_last_odo + use_miles,
                next_due_date=use_last_date + timedelta(days=use_days),
            )
        )
    return schedules


def update_vehicle_intervals(
    vehicles: list[Vehicle],
    vehicle_id: str,
    interval_updates: dict[str, tuple[int | str, int | str]],
) -> list[Vehicle]:
    """Customize mileage/day intervals for a specific vehicle and recalculate due thresholds.

    `interval_updates` maps `service_type` -> `(interval_miles, interval_days)`.
    """
    matches = find_vehicle_schedules(vehicles, vehicle_id)
    if not interval_updates:
        raise FleetValidationError("No interval updates provided.")

    parsed_updates: dict[str, tuple[int, int]] = {}
    for stype, (raw_miles, raw_days) in interval_updates.items():
        key = stype.strip().lower()
        parsed_miles = parse_positive_int(raw_miles, field_name=f"{stype} interval miles")
        parsed_days = parse_positive_int(raw_days, field_name=f"{stype} interval days")
        parsed_updates[key] = (parsed_miles, parsed_days)

    updated: list[Vehicle] = []
    for sched in matches:
        key = sched.service_type.strip().lower()
        if key in parsed_updates:
            new_miles, new_days = parsed_updates[key]
            sched.interval_miles = new_miles
            sched.interval_days = new_days
            sched.next_due_miles = sched.last_service_odometer + new_miles
            sched.next_due_date = sched.last_service_date + timedelta(days=new_days)
            updated.append(sched)

    if not updated:
        raise FleetValidationError(
            f"None of the specified service types matched schedules for {matches[0].vehicle_id}."
        )
    return updated


def add_vehicle_service(
    vehicles: list[Vehicle],
    vehicle_id: str,
    service_type: str,
    interval_miles: int | str,
    interval_days: int | str = 365,
    last_service_date: date | str | None = None,
    last_service_odometer: int | str | None = None,
) -> Vehicle:
    """Attach an additional preventive maintenance service schedule to an existing vehicle."""
    matches = find_vehicle_schedules(vehicles, vehicle_id)
    primary = matches[0]
    current_odo = max(v.current_odometer for v in matches)

    cleaned_service = service_type.strip() if isinstance(service_type, str) else ""
    if not cleaned_service:
        raise FleetValidationError("Service name cannot be empty.")

    if any(v.service_type.strip().lower() == cleaned_service.lower() for v in matches):
        raise DuplicateVehicleError(
            f"Service '{cleaned_service}' already exists for {primary.vehicle_id}."
        )

    parsed_miles = parse_positive_int(interval_miles, field_name="interval miles")
    parsed_days = parse_positive_int(interval_days, field_name="interval days")
    parsed_last_date = (
        parse_date(last_service_date, field_name="last service date")
        if last_service_date is not None
        else date.today()
    )
    parsed_last_odo = (
        parse_non_negative_int(last_service_odometer, field_name="last service odometer")
        if last_service_odometer is not None
        else current_odo
    )
    if parsed_last_odo > current_odo:
        raise FleetValidationError(
            f"Last service odometer ({parsed_last_odo:,} mi) cannot exceed "
            f"the vehicle's current odometer ({current_odo:,} mi)."
        )

    new_schedule = Vehicle(
        vehicle_id=primary.vehicle_id,
        vehicle_name=primary.vehicle_name,
        vehicle_type=primary.vehicle_type,
        service_type=cleaned_service,
        current_odometer=current_odo,
        interval_miles=parsed_miles,
        interval_days=parsed_days,
        last_service_date=parsed_last_date,
        last_service_odometer=parsed_last_odo,
        next_due_miles=parsed_last_odo + parsed_miles,
        next_due_date=parsed_last_date + timedelta(days=parsed_days),
    )
    vehicles.append(new_schedule)
    return new_schedule


def create_vehicle(
    vehicles: list[Vehicle],
    vehicle_id: str,
    vehicle_name: str,
    service_type: str,
    current_odometer: int | str,
    interval_miles: int | str,
    interval_days: int | str,
    last_service_date: date | str,
    last_service_odometer: int | str,
    vehicle_type: str = "Commercial Vehicle",
    include_standard_schedules: bool = True,
    custom_intervals: dict[str, tuple[int | str, int | str]] | None = None,
) -> Vehicle:
    """Validate and onboard a new vehicle with standard or customized service schedules."""
    cleaned_id = vehicle_id.strip().upper() if isinstance(vehicle_id, str) else ""
    if not cleaned_id:
        raise FleetValidationError("Vehicle ID cannot be empty.")

    if any(v.vehicle_id.strip().upper() == cleaned_id for v in vehicles):
        raise DuplicateVehicleError(f"Vehicle ID '{cleaned_id}' already exists in the fleet.")

    cleaned_name = vehicle_name.strip() if isinstance(vehicle_name, str) else ""
    if not cleaned_name:
        raise FleetValidationError("Vehicle name cannot be empty.")

    cleaned_type = vehicle_type.strip() if isinstance(vehicle_type, str) else ""
    if not cleaned_type:
        cleaned_type = "Commercial Vehicle"

    cleaned_service = service_type.strip() if isinstance(service_type, str) else ""
    if not cleaned_service:
        raise FleetValidationError("Service type cannot be empty.")

    parsed_current_odo = parse_non_negative_int(current_odometer, field_name="current odometer")
    parsed_last_odo = parse_non_negative_int(
        last_service_odometer, field_name="last service odometer"
    )
    if parsed_current_odo < parsed_last_odo:
        raise OdometerRollbackError(
            f"Current odometer ({parsed_current_odo:,} mi) cannot be less than "
            f"last service odometer ({parsed_last_odo:,} mi)."
        )

    parsed_interval_miles = parse_positive_int(interval_miles, field_name="interval miles")
    parsed_interval_days = parse_positive_int(interval_days, field_name="interval days")
    parsed_last_date = parse_date(last_service_date, field_name="last service date")

    if include_standard_schedules:
        created_schedules = build_standard_vehicle_schedules(
            vehicle_id=cleaned_id,
            vehicle_name=cleaned_name,
            vehicle_type=cleaned_type,
            current_odometer=parsed_current_odo,
            last_oil_date=parsed_last_date,
            last_oil_odometer=parsed_last_odo,
            primary_service_type=cleaned_service,
            primary_interval_miles=parsed_interval_miles,
            primary_interval_days=parsed_interval_days,
            custom_intervals=custom_intervals,
        )
        vehicles.extend(created_schedules)
        return created_schedules[0]

    new_vehicle = Vehicle(
        vehicle_id=cleaned_id,
        vehicle_name=cleaned_name,
        vehicle_type=cleaned_type,
        service_type=cleaned_service,
        current_odometer=parsed_current_odo,
        interval_miles=parsed_interval_miles,
        interval_days=parsed_interval_days,
        last_service_date=parsed_last_date,
        last_service_odometer=parsed_last_odo,
        next_due_miles=parsed_last_odo + parsed_interval_miles,
        next_due_date=parsed_last_date + timedelta(days=parsed_interval_days),
    )
    vehicles.append(new_vehicle)
    return new_vehicle
