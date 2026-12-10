"""Automated unittest suite for Preventive Service & Mileage Reminder Queue."""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest

from queue_engine import (
    DEFAULT_DAILY_MILES,
    SERVICE_BRAKE_REPLACEMENT,
    SERVICE_FLUID_FLUSHES,
    SERVICE_NEW_TIRES,
    SERVICE_OIL_AND_TIRE,
    STATUS_DUE_SOON,
    STATUS_OK,
    STATUS_OVERDUE,
    DuplicateVehicleError,
    FleetValidationError,
    OdometerEntry,
    OdometerRollbackError,
    ServiceRecord,
    Vehicle,
    VehicleNotFoundError,
    add_vehicle_service,
    build_reminder_queue,
    calculate_avg_daily_miles,
    classify_vehicle,
    create_vehicle,
    get_vehicle_service_record,
    log_odometer_reading,
    record_completed_service,
    remove_vehicle,
    update_vehicle_intervals,
)
import storage


def _make_vehicle(
    vehicle_id: str,
    current_odometer: int,
    next_due_miles: int,
    next_due_date: date,
    interval_miles: int = 5000,
    interval_days: int = 90,
    last_service_odometer: int = 10000,
    last_service_date: date | None = None,
) -> Vehicle:
    """Create a Vehicle fixture with sensible defaults for unit testing."""
    return Vehicle(
        vehicle_id=vehicle_id,
        vehicle_name=f"Test Vehicle {vehicle_id}",
        vehicle_type="Cargo Van",
        service_type="Oil Change",
        current_odometer=current_odometer,
        interval_miles=interval_miles,
        interval_days=interval_days,
        last_service_date=last_service_date or (next_due_date - timedelta(days=interval_days)),
        last_service_odometer=last_service_odometer,
        next_due_miles=next_due_miles,
        next_due_date=next_due_date,
    )


class TestNormalQueueAndExport(unittest.TestCase):
    """Covers normal classification, usage-rate estimation, triage sorting, and batch export."""

    def setUp(self) -> None:
        self.ref_date = date(2026, 6, 15)

    def test_classification_sorting_and_usage_rate(self) -> None:
        vehicles = [
            # OK: plenty of miles & days remaining
            _make_vehicle("VAN-OK", 21000, 25000, date(2026, 8, 20)),
            # DUE SOON by date (6 days left, > 500 mi left)
            _make_vehicle("SED-DATE", 18000, 20000, date(2026, 6, 21)),
            # DUE SOON by mileage (200 mi left, > 14 days left; at 50 mi/day -> ~4 days)
            _make_vehicle("TRK-MILE", 49800, 50000, date(2026, 7, 30)),
            # OVERDUE by 100 mi
            _make_vehicle("VAN-OD1", 30100, 30000, date(2026, 7, 15)),
            # OVERDUE by 500 mi and 10 days (should sort before VAN-OD1)
            _make_vehicle("TRK-OD2", 60500, 60000, date(2026, 6, 5)),
        ]
        history = [
            # TRK-MILE: 5000 miles over 100 days = 50.0 mi/day
            ServiceRecord("LOG-0001", "TRK-MILE", date(2026, 1, 1), 40000, "Oil Change"),
            ServiceRecord("LOG-0002", "TRK-MILE", date(2026, 4, 11), 45000, "Oil Change"),
            # TRK-OD2: 5000 miles over 100 days = 50.0 mi/day
            ServiceRecord("LOG-0003", "TRK-OD2", date(2026, 1, 1), 50000, "Oil Change"),
            ServiceRecord("LOG-0004", "TRK-OD2", date(2026, 4, 11), 55000, "Oil Change"),
            # VAN-OD1: only 1 historical point -> fallback 45 mi/day
            ServiceRecord("LOG-0005", "VAN-OD1", date(2026, 4, 1), 25000, "Oil Change"),
        ]

        queue = build_reminder_queue(vehicles, history, reference_date=self.ref_date)
        ordered_ids = [item.vehicle.vehicle_id for item in queue]
        self.assertEqual(
            ordered_ids,
            ["TRK-OD2", "VAN-OD1", "TRK-MILE", "SED-DATE", "VAN-OK"],
        )

        by_id = {item.vehicle.vehicle_id: item for item in queue}
        self.assertEqual(by_id["TRK-OD2"].status, STATUS_OVERDUE)
        self.assertIn("Overdue by 500 mi & 10 days", by_id["TRK-OD2"].reason)

        self.assertEqual(by_id["VAN-OD1"].status, STATUS_OVERDUE)
        self.assertTrue(by_id["VAN-OD1"].used_fallback_rate)
        self.assertEqual(by_id["VAN-OD1"].avg_daily_miles, DEFAULT_DAILY_MILES)
        self.assertIn("Overdue by 100 mi", by_id["VAN-OD1"].reason)

        self.assertEqual(by_id["TRK-MILE"].status, STATUS_DUE_SOON)
        self.assertFalse(by_id["TRK-MILE"].used_fallback_rate)
        self.assertEqual(by_id["TRK-MILE"].avg_daily_miles, 50.0)
        self.assertEqual(by_id["TRK-MILE"].est_days_left, 4.0)
        self.assertIn("est. mileage rate", by_id["TRK-MILE"].reason)

        self.assertEqual(by_id["SED-DATE"].status, STATUS_DUE_SOON)
        self.assertEqual(by_id["SED-DATE"].reason, "Due in 6 days (date)")

        self.assertEqual(by_id["VAN-OK"].status, STATUS_OK)

        # Actionable-only filter excludes OK vehicles
        actionable = build_reminder_queue(
            vehicles, history, reference_date=self.ref_date, actionable_only=True
        )
        self.assertEqual(len(actionable), 4)
        self.assertNotIn("VAN-OK", [item.vehicle.vehicle_id for item in actionable])

    def test_export_reminder_batch_creates_non_empty_files(self) -> None:
        vehicles = [
            _make_vehicle("TRK-204", 118420, 118000, date(2026, 6, 1)),
            _make_vehicle("VAN-105", 52860, 53200, date(2026, 7, 15)),
            _make_vehicle("VAN-101", 33100, 36400, date(2026, 8, 10)),
        ]
        queue = build_reminder_queue(vehicles, [], reference_date=self.ref_date)

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path, txt_path = storage.export_reminder_batch(
                queue, export_dir=Path(tmpdir), export_date=self.ref_date
            )
            self.assertTrue(csv_path.exists())
            self.assertTrue(txt_path.exists())
            self.assertEqual(csv_path.name, "reminder_queue_2026-06-15.csv")
            self.assertEqual(txt_path.name, "dispatch_notices_2026-06-15.txt")

            with csv_path.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            # Only OVERDUE and DUE SOON are exported (2 of 3)
            self.assertEqual(len(rows), 2)
            self.assertEqual([r["vehicle_id"] for r in rows], ["TRK-204", "VAN-105"])

            txt_content = txt_path.read_text(encoding="utf-8")
            self.assertIn("TRK-204", txt_content)
            self.assertIn("VAN-105", txt_content)
            self.assertNotIn("VAN-101", txt_content)


class TestServiceCompletionScenario(unittest.TestCase):
    """Verifies completing service advances thresholds and resets OVERDUE -> OK."""

    def test_record_completed_service_resets_overdue_vehicle(self) -> None:
        ref_date = date(2026, 6, 15)
        overdue_vehicle = _make_vehicle(
            vehicle_id="VAN-107",
            current_odometer=49500,
            next_due_miles=49000,
            next_due_date=date(2026, 6, 1),
            interval_miles=5000,
            interval_days=90,
            last_service_odometer=44000,
            last_service_date=date(2026, 3, 3),
        )
        vehicles = [overdue_vehicle]
        history = [
            ServiceRecord("LOG-0001", "VAN-107", date(2026, 3, 3), 44000, "Oil Change"),
        ]

        before = classify_vehicle(overdue_vehicle, history, reference_date=ref_date)
        self.assertEqual(before.status, STATUS_OVERDUE)

        updated_vehicle, new_record = record_completed_service(
            vehicles=vehicles,
            history=history,
            vehicle_id="VAN-107",
            service_date="2026-06-15",
            service_odometer="49520",
            service_type="Oil Change",
            notes="Full synthetic oil and filter replaced.",
        )

        self.assertEqual(updated_vehicle.current_odometer, 49520)
        self.assertEqual(updated_vehicle.last_service_odometer, 49520)
        self.assertEqual(updated_vehicle.last_service_date, date(2026, 6, 15))
        self.assertEqual(updated_vehicle.next_due_miles, 54520)
        self.assertEqual(updated_vehicle.next_due_date, date(2026, 9, 13))

        self.assertEqual(len(history), 2)
        self.assertEqual(new_record.log_id, "LOG-0002")
        self.assertEqual(new_record.service_odometer, 49520)

        after = classify_vehicle(updated_vehicle, history, reference_date=ref_date)
        self.assertEqual(after.status, STATUS_OK)


class TestValidationAndErrorRecovery(unittest.TestCase):
    """Covers odometer rollback guard, invalid inputs, unknown IDs, and CSV recovery."""

    def test_odometer_rollback_rejected(self) -> None:
        vehicles = [_make_vehicle("VAN-102", 42000, 45000, date(2026, 8, 1))]
        with self.assertRaises(OdometerRollbackError) as ctx:
            log_odometer_reading(vehicles, "VAN-102", "4200")
        self.assertIn("42,000", str(ctx.exception))
        # Ensure original odometer remained unchanged
        self.assertEqual(vehicles[0].current_odometer, 42000)

        with self.assertRaises(OdometerRollbackError):
            record_completed_service(
                vehicles=vehicles,
                history=[],
                vehicle_id="VAN-102",
                service_date="2026-06-15",
                service_odometer=41900,
                service_type="Oil Change",
            )

    def test_unknown_vehicle_and_invalid_inputs(self) -> None:
        vehicles = [_make_vehicle("VAN-101", 33100, 36400, date(2026, 8, 10))]

        with self.assertRaises(VehicleNotFoundError):
            log_odometer_reading(vehicles, "NO-SUCH-ID", 34000)

        with self.assertRaises(FleetValidationError):
            log_odometer_reading(vehicles, "VAN-101", "not-a-number")

        with self.assertRaises(DuplicateVehicleError):
            create_vehicle(
                vehicles=vehicles,
                vehicle_id="van-101",
                vehicle_name="Duplicate Van",
                service_type="Oil Change",
                current_odometer=1000,
                interval_miles=5000,
                interval_days=90,
                last_service_date="2026-06-01",
                last_service_odometer=500,
            )

        with self.assertRaises(FleetValidationError):
            create_vehicle(
                vehicles=vehicles,
                vehicle_id="VAN-999",
                vehicle_name="Bad Date Van",
                service_type="Oil Change",
                current_odometer=1000,
                interval_miles=5000,
                interval_days=90,
                last_service_date="06/01/2026",
                last_service_odometer=500,
            )

    def test_corrupted_csv_row_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_csv = Path(tmpdir) / "fleet_vehicles.csv"
            bad_csv.write_text(
                "\n".join(
                    [
                        "vehicle_id,vehicle_name,vehicle_type,service_type,current_odometer,interval_miles,interval_days,last_service_date,last_service_odometer,next_due_miles,next_due_date",
                        "VAN-101,Ford Transit,Cargo Van,Oil Change,33100,5000,90,2026-05-01,31400,36400,2026-07-30",
                        "BAD-ROW,Corrupt Truck,Box Truck,Oil Change,NOT_A_NUMBER,7500,120,2026-05-01,50000,57500,2026-08-29",
                        "BAD-DATE,Corrupt Sedan,Sedan,Oil Change,15000,5000,90,2026-99-99,12000,17000,2026-08-01",
                        "SED-302,Subaru Legacy,Sedan,Oil Change,22950,5000,120,2026-05-01,21200,26200,2026-08-29",
                    ]
                ),
                encoding="utf-8",
            )

            loaded, warnings = storage.load_vehicles(bad_csv, auto_recover=False)
            self.assertEqual([v.vehicle_id for v in loaded], ["VAN-101", "SED-302"])
            self.assertEqual(len(warnings), 2)
            self.assertIn("row 3 skipped", warnings[0])
            self.assertIn("row 4 skipped", warnings[1])

    def test_missing_csv_auto_recovery_and_fallback_rate(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_vehicles = Path(tmpdir) / "data" / "fleet_vehicles.csv"
            missing_history = Path(tmpdir) / "data" / "service_history.csv"

            vehicles, v_warn = storage.load_vehicles(missing_vehicles, auto_recover=True)
            history, h_warn = storage.load_service_history(missing_history, auto_recover=True)

            self.assertTrue(missing_vehicles.exists())
            self.assertTrue(missing_history.exists())
            self.assertEqual(len({v.vehicle_id for v in vehicles}), 16)
            self.assertEqual(len(vehicles), 64)
            self.assertGreater(len(history), 20)
            self.assertTrue(v_warn)
            self.assertTrue(h_warn)

        # Burn rate fallback when records share the same date (0 days span)
        same_day_records = [
            ServiceRecord("LOG-1", "X", date(2026, 6, 1), 10000, "Oil Change"),
            ServiceRecord("LOG-2", "X", date(2026, 6, 1), 10050, "Tire Rotation"),
        ]
        rate, used_fallback = calculate_avg_daily_miles(same_day_records)
        self.assertTrue(used_fallback)
        self.assertEqual(rate, DEFAULT_DAILY_MILES)


class TestMultiServiceIntervals(unittest.TestCase):
    """Covers the 5k, 47k, 56k, and 76k preventive schedules per vehicle."""

    def test_standard_intervals_created_and_updated_together(self) -> None:
        fleet: list[Vehicle] = []
        history: list[ServiceRecord] = []
        ref_date = date(2026, 6, 15)

        create_vehicle(
            vehicles=fleet,
            vehicle_id="VAN-500",
            vehicle_name="2025 Ford Transit 250",
            vehicle_type="Cargo Van",
            service_type=SERVICE_OIL_AND_TIRE,
            current_odometer=46500,
            interval_miles=5000,
            interval_days=90,
            last_service_date="2026-05-01",
            last_service_odometer=45000,
        )

        self.assertEqual(len(fleet), 4)
        by_service = {v.service_type: v for v in fleet}
        self.assertEqual(by_service[SERVICE_OIL_AND_TIRE].next_due_miles, 50000)
        self.assertEqual(by_service[SERVICE_NEW_TIRES].next_due_miles, 47000)
        self.assertEqual(by_service[SERVICE_BRAKE_REPLACEMENT].next_due_miles, 56000)
        self.assertEqual(by_service[SERVICE_FLUID_FLUSHES].next_due_miles, 76000)

        # Logging odometer updates all 4 schedules and triggers New Tires as OVERDUE
        log_odometer_reading(fleet, "VAN-500", 47200)
        for sched in fleet:
            self.assertEqual(sched.current_odometer, 47200)

        tires_status = classify_vehicle(by_service[SERVICE_NEW_TIRES], history, reference_date=ref_date)
        self.assertEqual(tires_status.status, STATUS_OVERDUE)
        self.assertIn("200 mi", tires_status.reason)

        # Completing New Tires advances New Tires by 47,000 mi without changing other schedules
        updated_tires, _rec = record_completed_service(
            vehicles=fleet,
            history=history,
            vehicle_id="VAN-500",
            service_date="2026-06-15",
            service_odometer=47200,
            service_type=SERVICE_NEW_TIRES,
            notes="Mounted 4 new commercial all-season tires.",
        )
        self.assertEqual(updated_tires.next_due_miles, 94200)
        self.assertEqual(by_service[SERVICE_OIL_AND_TIRE].next_due_miles, 50000)
        self.assertEqual(by_service[SERVICE_BRAKE_REPLACEMENT].next_due_miles, 56000)
        self.assertEqual(by_service[SERVICE_FLUID_FLUSHES].next_due_miles, 76000)

        tires_after = classify_vehicle(updated_tires, history, reference_date=ref_date)
        self.assertEqual(tires_after.status, STATUS_OK)

    def test_complete_vehicle_service_record_and_export(self) -> None:
        fleet: list[Vehicle] = []
        ref_date = date(2026, 6, 15)
        create_vehicle(
            vehicles=fleet,
            vehicle_id="TRK-777",
            vehicle_name="2023 Isuzu NPR-HD",
            vehicle_type="Box Truck",
            service_type=SERVICE_OIL_AND_TIRE,
            current_odometer=55800,
            interval_miles=5000,
            interval_days=90,
            last_service_date="2026-05-01",
            last_service_odometer=54000,
        )
        history = [
            ServiceRecord("LOG-0001", "TRK-777", date(2026, 2, 1), 48500, SERVICE_OIL_AND_TIRE, "Old log"),
            ServiceRecord("LOG-0002", "TRK-777", date(2026, 5, 1), 54000, SERVICE_OIL_AND_TIRE, "Recent log"),
            ServiceRecord("LOG-0003", "OTHER-1", date(2026, 5, 10), 12000, SERVICE_OIL_AND_TIRE, "Unrelated"),
        ]

        odometer_entries = [
            OdometerEntry("ODO-0001", "TRK-777", date(2026, 6, 10), 55300, "Morning check-in"),
            OdometerEntry("ODO-0002", "TRK-777", date(2026, 6, 15), 55800, "Evening check-in"),
        ]

        summary = get_vehicle_service_record(
            fleet,
            history,
            "trk-777",
            reference_date=ref_date,
            odometer_entries=odometer_entries,
        )
        self.assertEqual(summary.vehicle_id, "TRK-777")
        self.assertEqual(summary.current_odometer, 55800)
        self.assertEqual(len(summary.schedule_items), 4)
        self.assertEqual([r.log_id for r in summary.service_logs], ["LOG-0002", "LOG-0001"])
        self.assertEqual([e.entry_id for e in summary.odometer_entries], ["ODO-0002", "ODO-0001"])
        self.assertEqual(summary.rate_source, "daily_entries")
        self.assertEqual(summary.avg_daily_miles, 100.0)
        self.assertFalse(summary.used_fallback_rate)

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path, txt_path = storage.export_vehicle_record_batch(
                summary, export_dir=Path(tmpdir), export_date=ref_date
            )
            self.assertTrue(csv_path.exists())
            self.assertTrue(txt_path.exists())
            self.assertEqual(csv_path.name, "vehicle_record_TRK-777_2026-06-15.csv")
            self.assertEqual(txt_path.name, "vehicle_record_TRK-777_2026-06-15.txt")

            content = txt_path.read_text(encoding="utf-8")
            self.assertIn("TRK-777", content)
            self.assertIn("Recent log", content)
            self.assertIn("Evening check-in", content)
            self.assertNotIn("OTHER-1", content)

            with csv_path.open("r", encoding="utf-8", newline="") as handle:
                exported_rows = list(csv.DictReader(handle))
            kinds = {row["record_kind"] for row in exported_rows}
            self.assertEqual(kinds, {"SCHEDULE", "SERVICE_LOG", "DAILY_MILEAGE"})

        with self.assertRaises(VehicleNotFoundError):
            get_vehicle_service_record(fleet, history, "UNKNOWN-999", reference_date=ref_date)

    def test_daily_mileage_entries_drive_estimates_and_persistence(self) -> None:
        fleet: list[Vehicle] = []
        history = [
            # Older service history suggests ~40 mi/day
            ServiceRecord("LOG-0001", "VAN-800", date(2026, 1, 1), 10000, SERVICE_OIL_AND_TIRE),
            ServiceRecord("LOG-0002", "VAN-800", date(2026, 4, 1), 13600, SERVICE_OIL_AND_TIRE),
        ]
        odometer_entries: list[OdometerEntry] = []
        create_vehicle(
            vehicles=fleet,
            vehicle_id="VAN-800",
            vehicle_name="2024 Ford Transit 250",
            vehicle_type="Cargo Van",
            service_type=SERVICE_OIL_AND_TIRE,
            current_odometer=18000,
            interval_miles=5000,
            interval_days=90,
            last_service_date="2026-05-20",
            last_service_odometer=13600,
        )

        # Log two daily mileage entries showing 100 mi/day recent driving pace
        log_odometer_reading(
            fleet,
            "VAN-800",
            18100,
            reading_date="2026-06-11",
            odometer_history=odometer_entries,
            notes="Route A",
        )
        log_odometer_reading(
            fleet,
            "VAN-800",
            18300,
            reading_date="2026-06-13",
            odometer_history=odometer_entries,
            notes="Route B",
        )
        self.assertEqual(len(odometer_entries), 2)

        item = classify_vehicle(
            fleet[0],
            history,
            reference_date=date(2026, 6, 13),
            odometer_entries=odometer_entries,
        )
        self.assertEqual(item.rate_source, "daily_entries")
        self.assertEqual(item.avg_daily_miles, 100.0)
        # 18600 - 18300 = 300 mi left at 100 mi/day -> 3.0 est days left
        self.assertEqual(item.est_days_left, 3.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            odo_csv = Path(tmpdir) / "odometer_history.csv"
            storage.save_odometer_history(odometer_entries, odo_csv)
            reloaded, warn = storage.load_odometer_history(odo_csv, auto_recover=False)
            self.assertEqual(warn, [])
            self.assertEqual(len(reloaded), 2)
            self.assertEqual(reloaded[-1].odometer, 18300)

    def test_remove_sold_vehicle_preserve_and_purge_logs(self) -> None:
        fleet: list[Vehicle] = []
        create_vehicle(
            vehicles=fleet,
            vehicle_id="SED-901",
            vehicle_name="2022 Toyota Camry",
            vehicle_type="Sedan",
            service_type=SERVICE_OIL_AND_TIRE,
            current_odometer=42000,
            interval_miles=5000,
            interval_days=90,
            last_service_date="2026-05-01",
            last_service_odometer=40000,
        )
        create_vehicle(
            vehicles=fleet,
            vehicle_id="VAN-902",
            vehicle_name="2023 Ford Transit",
            vehicle_type="Cargo Van",
            service_type=SERVICE_OIL_AND_TIRE,
            current_odometer=21000,
            interval_miles=5000,
            interval_days=90,
            last_service_date="2026-05-15",
            last_service_odometer=20000,
        )
        history = [
            ServiceRecord("LOG-0001", "SED-901", date(2026, 5, 1), 40000, SERVICE_OIL_AND_TIRE),
            ServiceRecord("LOG-0002", "VAN-902", date(2026, 5, 15), 20000, SERVICE_OIL_AND_TIRE),
        ]
        odo_logs = [
            OdometerEntry("ODO-0001", "SED-901", date(2026, 6, 1), 41500),
            OdometerEntry("ODO-0002", "VAN-902", date(2026, 6, 1), 20800),
        ]

        # Remove SED-901 while preserving logs
        removed_rows = remove_vehicle(
            fleet, "sed-901", history=history, odometer_history=odo_logs, remove_logs=False
        )
        self.assertEqual(removed_rows, 4)
        self.assertEqual({v.vehicle_id for v in fleet}, {"VAN-902"})
        self.assertEqual(len(history), 2)
        self.assertEqual(len(odo_logs), 2)

        # Remove VAN-902 and purge its logs
        removed_van = remove_vehicle(
            fleet, "VAN-902", history=history, odometer_history=odo_logs, remove_logs=True
        )
        self.assertEqual(removed_van, 4)
        self.assertEqual(fleet, [])
        self.assertEqual([r.vehicle_id for r in history], ["SED-901"])
        self.assertEqual([e.vehicle_id for e in odo_logs], ["SED-901"])

        with self.assertRaises(VehicleNotFoundError):
            remove_vehicle(fleet, "MISSING-1")

    def test_customize_vehicle_intervals_and_onboarding_overrides(self) -> None:
        fleet: list[Vehicle] = []
        ref_date = date(2026, 6, 15)

        create_vehicle(
            vehicles=fleet,
            vehicle_id="TRK-HEAVY",
            vehicle_name="2023 Freightliner Heavy Hauler",
            vehicle_type="Box Truck",
            service_type=SERVICE_OIL_AND_TIRE,
            current_odometer=38200,
            interval_miles=4000,
            interval_days=60,
            last_service_date="2026-05-01",
            last_service_odometer=35000,
            custom_intervals={
                SERVICE_NEW_TIRES: (40000, 900),
                SERVICE_BRAKE_REPLACEMENT: (38000, 730),
            },
        )
        by_service = {v.service_type: v for v in fleet}
        self.assertEqual(by_service[SERVICE_OIL_AND_TIRE].next_due_miles, 39000)
        self.assertEqual(by_service[SERVICE_NEW_TIRES].interval_miles, 40000)
        # Brake interval 38,000 -> last cycle 38,000, next due 76,000
        self.assertEqual(by_service[SERVICE_BRAKE_REPLACEMENT].next_due_miles, 76000)
        # Fluid flushes kept default 76,000
        self.assertEqual(by_service[SERVICE_FLUID_FLUSHES].interval_miles, 76000)

        # Tighten Oil & Tire interval to 3,000 mi -> 35,000 + 3,000 = 38,000 -> immediately OVERDUE at 38,200 mi!
        update_vehicle_intervals(
            fleet,
            "trk-heavy",
            {SERVICE_OIL_AND_TIRE: ("3000", "60")},
        )
        self.assertEqual(by_service[SERVICE_OIL_AND_TIRE].next_due_miles, 38000)
        oil_item = classify_vehicle(by_service[SERVICE_OIL_AND_TIRE], [], reference_date=ref_date)
        self.assertEqual(oil_item.status, STATUS_OVERDUE)
        self.assertIn("200 mi", oil_item.reason)

        # Reject invalid zero/negative custom intervals without mutating existing values
        with self.assertRaises(FleetValidationError):
            update_vehicle_intervals(fleet, "TRK-HEAVY", {SERVICE_OIL_AND_TIRE: (0, 60)})
        self.assertEqual(by_service[SERVICE_OIL_AND_TIRE].interval_miles, 3000)

    def test_add_additional_service_to_vehicle(self) -> None:
        fleet: list[Vehicle] = []
        history: list[ServiceRecord] = []
        ref_date = date(2026, 6, 15)

        create_vehicle(
            vehicles=fleet,
            vehicle_id="TRK-310",
            vehicle_name="2023 Hino Liftgate Box",
            vehicle_type="Box Truck",
            service_type=SERVICE_OIL_AND_TIRE,
            current_odometer=42000,
            interval_miles=5000,
            interval_days=90,
            last_service_date="2026-06-01",
            last_service_odometer=40000,
        )

        added = add_vehicle_service(
            vehicles=fleet,
            vehicle_id="trk-310",
            service_type="Liftgate Hydraulic Service",
            interval_miles="15000",
            interval_days="180",
            last_service_date="2026-04-01",
            last_service_odometer="27500",
        )
        self.assertEqual(len(fleet), 5)
        self.assertEqual(added.vehicle_id, "TRK-310")
        self.assertEqual(added.next_due_miles, 42500)
        self.assertEqual(added.next_due_date, date(2026, 9, 28))

        # 500 miles remaining -> DUE SOON
        status_item = classify_vehicle(added, history, reference_date=ref_date)
        self.assertEqual(status_item.status, STATUS_DUE_SOON)

        # Duplicate service on same vehicle rejected
        with self.assertRaises(DuplicateVehicleError):
            add_vehicle_service(
                vehicles=fleet,
                vehicle_id="TRK-310",
                service_type="liftgate hydraulic service",
                interval_miles=15000,
            )

        # Last service odometer exceeding current odometer rejected
        with self.assertRaises(FleetValidationError):
            add_vehicle_service(
                vehicles=fleet,
                vehicle_id="TRK-310",
                service_type="DOT Annual Inspection",
                interval_miles=25000,
                last_service_odometer=50000,
            )

        # Logging odometer & completing the added service works seamlessly and persists to CSV
        log_odometer_reading(fleet, "TRK-310", 42600)
        self.assertEqual(added.current_odometer, 42600)

        completed, _rec = record_completed_service(
            vehicles=fleet,
            history=history,
            vehicle_id="TRK-310",
            service_date="2026-06-15",
            service_odometer=42600,
            service_type="Liftgate Hydraulic Service",
            notes="Replaced hydraulic fluid and inspected seals.",
        )
        self.assertEqual(completed.next_due_miles, 57600)

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "fleet_vehicles.csv"
            storage.save_vehicles(fleet, csv_path)
            reloaded, warn = storage.load_vehicles(csv_path, auto_recover=False)
            self.assertEqual(warn, [])
            self.assertEqual(len(reloaded), 5)
            self.assertIn("Liftgate Hydraulic Service", [v.service_type for v in reloaded])


if __name__ == "__main__":
    unittest.main()
