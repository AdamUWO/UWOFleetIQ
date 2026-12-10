"""Modern SaaS-style Tkinter GUI for the Preventive Service & Mileage Reminder Queue."""

from __future__ import annotations

from datetime import date
import sys
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable

from queue_engine import (
    SERVICE_BRAKE_REPLACEMENT,
    SERVICE_FLUID_FLUSHES,
    SERVICE_NEW_TIRES,
    SERVICE_OIL_AND_TIRE,
    STANDARD_SERVICE_INTERVALS,
    STATUS_DUE_SOON,
    STATUS_OK,
    STATUS_OVERDUE,
    FleetValidationError,
    OdometerEntry,
    QueueItem,
    ServiceRecord,
    Vehicle,
    VehicleServiceSummary,
    add_vehicle_service,
    build_reminder_queue,
    create_vehicle,
    get_vehicle_service_record,
    log_odometer_reading,
    record_completed_service,
    remove_vehicle,
    summarize_queue,
    update_vehicle_intervals,
)
import storage


COLORS = {
    # Left dark sidebar (black & emerald identity)
    "sidebar_bg": "#111714",
    "sidebar_deep": "#0B0F0D",
    "sidebar_active": "#1A2620",
    "sidebar_hover": "#16201B",
    "sidebar_border": "#223029",
    "sidebar_text": "#D1E2D8",
    "sidebar_muted": "#809B8C",
    "sidebar_accent": "#22C55E",
    # Light SaaS workspace
    "canvas_bg": "#F7F8FA",
    "card_bg": "#FFFFFF",
    "card_border": "#E2E8F0",
    "divider": "#EDF2F7",
    "input_bg": "#FFFFFF",
    "input_border": "#CBD5E1",
    "text": "#1E293B",
    "text_strong": "#0F172A",
    "muted": "#64748B",
    # Emerald accents & buttons
    "emerald": "#2E9E74",
    "emerald_hover": "#258561",
    "emerald_btn": "#46B088",
    "emerald_btn_hover": "#54BD95",
    "emerald_tint": "#ECFDF5",
    "btn_outline_fg": "#1E6B52",
    "btn_hover_bg": "#F8FAFC",
    # Triage row colors
    "selection_bg": "#DCFCE7",
    "selection_fg": "#064E3B",
    "overdue_bg": "#FEF2F2",
    "overdue_fg": "#991B1B",
    "due_soon_bg": "#FFFBEB",
    "due_soon_fg": "#92400E",
    "ok_bg": "#F8FAFC",
    "ok_fg": "#065F46",
}


def _enable_high_dpi() -> None:
    """Enable sharp DPI scaling on Windows when available."""
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def make_header_button(
    parent: tk.Misc,
    text: str,
    command: Callable[[], None],
    accent: bool = False,
    padx: int = 13,
    pady: int = 6,
) -> tk.Button:
    """Create a crisp white outlined SaaS header button with hover border feedback."""
    fg = COLORS["btn_outline_fg"] if accent else COLORS["text"]
    border = COLORS["emerald"] if accent else COLORS["input_border"]
    bg = COLORS["card_bg"]
    hover_bg = COLORS["emerald_tint"] if accent else COLORS["btn_hover_bg"]
    hover_border = COLORS["emerald"]

    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=hover_bg,
        activeforeground=fg,
        relief=tk.FLAT,
        bd=0,
        highlightthickness=1,
        highlightbackground=border,
        highlightcolor=hover_border,
        font=("Segoe UI", 9, "bold"),
        padx=padx,
        pady=pady,
        cursor="hand2",
    )

    def _on_enter(_e: tk.Event) -> None:
        btn.configure(bg=hover_bg, highlightbackground=hover_border)

    def _on_leave(_e: tk.Event) -> None:
        btn.configure(bg=bg, highlightbackground=border)

    btn.bind("<Enter>", _on_enter)
    btn.bind("<Leave>", _on_leave)
    return btn


def make_solid_button(
    parent: tk.Misc,
    text: str,
    command: Callable[[], None],
    padx: int = 15,
    pady: int = 7,
) -> tk.Button:
    """Create a solid emerald primary CTA button."""
    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=COLORS["emerald"],
        fg="#FFFFFF",
        activebackground=COLORS["emerald_hover"],
        activeforeground="#FFFFFF",
        relief=tk.FLAT,
        bd=0,
        highlightthickness=0,
        font=("Segoe UI", 9, "bold"),
        padx=padx,
        pady=pady,
        cursor="hand2",
    )
    btn.bind("<Enter>", lambda _e: btn.configure(bg=COLORS["emerald_hover"]))
    btn.bind("<Leave>", lambda _e: btn.configure(bg=COLORS["emerald"]))
    return btn


class BaseFormDialog(tk.Toplevel):
    """Resizable modal dialog helper with dark-emerald header and auto-fit geometry."""

    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        subtitle: str = "",
        width: int = 600,
        height: int = 440,
    ) -> None:
        super().__init__(parent)
        self.parent_window = parent
        self._target_width = width
        self._target_height = height

        self.title(title)
        self.configure(bg=COLORS["canvas_bg"])
        self.resizable(True, True)
        self.transient(parent)
        self.grab_set()
        self.bind("<Escape>", lambda _e: self.destroy())

        header = tk.Frame(self, bg=COLORS["sidebar_bg"], padx=22, pady=15)
        header.pack(fill=tk.X)
        tk.Label(
            header,
            text=title,
            bg=COLORS["sidebar_bg"],
            fg="#FFFFFF",
            font=("Segoe UI", 12, "bold"),
            anchor=tk.W,
        ).pack(fill=tk.X)
        if subtitle:
            tk.Label(
                header,
                text=subtitle,
                bg=COLORS["sidebar_bg"],
                fg=COLORS["sidebar_muted"],
                font=("Segoe UI", 9),
                anchor=tk.W,
            ).pack(fill=tk.X, pady=(2, 0))
        tk.Frame(self, bg=COLORS["emerald"], height=3).pack(fill=tk.X)

    def finalize_geometry(self, min_width: int = 500, min_height: int = 340) -> None:
        """Size dialog to fit all content cleanly at any DPI and center over parent."""
        self.update_idletasks()
        max_w = max(min_width, int(self.winfo_screenwidth() * 0.92))
        max_h = max(min_height, int(self.winfo_screenheight() * 0.88))
        req_w = self.winfo_reqwidth() + 28
        req_h = self.winfo_reqheight() + 28
        final_w = min(max(self._target_width, req_w, min_width), max_w)
        final_h = min(max(self._target_height, req_h, min_height), max_h)
        self.minsize(min(min_width, final_w), min(min_height, final_h))

        self.parent_window.update_idletasks()
        px = self.parent_window.winfo_rootx() + max(0, (self.parent_window.winfo_width() - final_w) // 2)
        py = self.parent_window.winfo_rooty() + max(0, (self.parent_window.winfo_height() - final_h) // 2)
        self.geometry(f"{final_w}x{final_h}+{px}+{py}")


class LogOdometerDialog(BaseFormDialog):
    """Modal dialog to log a dated daily odometer reading for a fleet vehicle."""

    def __init__(
        self,
        parent: "ReminderQueueApp",
        vehicles: list[Vehicle],
        preselected_id: str | None = None,
    ) -> None:
        super().__init__(
            parent,
            title="Log Odometer Reading",
            subtitle="Records a daily mileage entry for burn-rate estimates and updates all schedules.",
            width=600,
            height=430,
        )
        self.app = parent
        self.schedules_by_id: dict[str, list[Vehicle]] = {}
        for v in vehicles:
            self.schedules_by_id.setdefault(v.vehicle_id, []).append(v)

        btn_row = ttk.Frame(self, style="Dialog.TFrame", padding=(22, 0, 22, 18))
        btn_row.pack(side=tk.BOTTOM, fill=tk.X)
        make_header_button(btn_row, "Cancel", self.destroy, padx=16, pady=7).pack(
            side=tk.RIGHT, padx=(8, 0)
        )
        make_solid_button(btn_row, "Save Reading", self._submit, padx=18, pady=7).pack(
            side=tk.RIGHT
        )

        frame = ttk.Frame(self, style="Dialog.TFrame", padding=(22, 18))
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Vehicle:", style="Dialog.TLabel").grid(row=0, column=0, sticky=tk.W, pady=7)
        vehicle_ids = sorted(self.schedules_by_id.keys())
        self.vehicle_var = tk.StringVar(
            value=preselected_id if preselected_id in self.schedules_by_id else (vehicle_ids[0] if vehicle_ids else "")
        )
        self.vehicle_combo = ttk.Combobox(
            frame,
            textvariable=self.vehicle_var,
            values=vehicle_ids,
            state="readonly",
        )
        self.vehicle_combo.grid(row=0, column=1, sticky=tk.EW, pady=7, padx=(12, 0))
        self.vehicle_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_vehicle_info())

        self.info_label = ttk.Label(frame, text="", style="DialogMuted.TLabel")
        self.info_label.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))

        ttk.Label(frame, text="Reading Date (YYYY-MM-DD):", style="Dialog.TLabel").grid(
            row=2, column=0, sticky=tk.W, pady=7
        )
        self.date_var = tk.StringVar(value=date.today().isoformat())
        ttk.Entry(frame, textvariable=self.date_var).grid(
            row=2, column=1, sticky=tk.EW, pady=7, padx=(12, 0)
        )

        ttk.Label(frame, text="New Odometer (mi):", style="Dialog.TLabel").grid(row=3, column=0, sticky=tk.W, pady=7)
        self.odometer_var = tk.StringVar()
        self.odometer_entry = ttk.Entry(frame, textvariable=self.odometer_var)
        self.odometer_entry.grid(row=3, column=1, sticky=tk.EW, pady=7, padx=(12, 0))

        ttk.Label(frame, text="Notes (optional):", style="Dialog.TLabel").grid(row=4, column=0, sticky=tk.W, pady=7)
        self.notes_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.notes_var).grid(
            row=4, column=1, sticky=tk.EW, pady=7, padx=(12, 0)
        )

        self.bind("<Return>", lambda _e: self._submit())
        self._refresh_vehicle_info()
        self.finalize_geometry(min_width=520, min_height=370)
        self.odometer_entry.focus_set()

    def _refresh_vehicle_info(self) -> None:
        schedules = self.schedules_by_id.get(self.vehicle_var.get(), [])
        if schedules:
            v = schedules[0]
            self.info_label.config(
                text=f"{v.vehicle_name}  •  Last recorded: {v.current_odometer:,} mi ({len(schedules)} active intervals)"
            )
            self.odometer_var.set(str(v.current_odometer))
            self.odometer_entry.selection_range(0, tk.END)

    def _submit(self) -> None:
        vid = self.vehicle_var.get()
        raw_odo = self.odometer_var.get()
        try:
            updated = log_odometer_reading(
                vehicles=self.app.vehicles,
                vehicle_id=vid,
                new_odometer=raw_odo,
                reading_date=self.date_var.get(),
                odometer_history=self.app.odometer_history,
                notes=self.notes_var.get(),
            )
            storage.save_vehicles(self.app.vehicles, self.app.vehicles_path)
            storage.save_odometer_history(self.app.odometer_history, self.app.odometer_path)
        except FleetValidationError as exc:
            messagebox.showerror("Validation Error", str(exc), parent=self)
            return
        except OSError as exc:
            messagebox.showerror("Save Error", f"Failed to save odometer data: {exc}", parent=self)
            return

        self.app.refresh_queue(select_vehicle_id=updated.vehicle_id)
        self.app.set_status(
            f"Logged daily mileage for {updated.vehicle_id} ({updated.current_odometer:,} mi) and recalculated estimates."
        )
        self.destroy()


class RecordServiceDialog(BaseFormDialog):
    """Modal dialog to record a completed preventive maintenance service."""

    def __init__(
        self,
        parent: "ReminderQueueApp",
        vehicles: list[Vehicle],
        preselected_id: str | None = None,
        preselected_service: str | None = None,
    ) -> None:
        super().__init__(
            parent,
            title="Record Completed Service",
            subtitle="Appends service history and advances the selected interval's due thresholds.",
            width=620,
            height=500,
        )
        self.app = parent
        self.preselected_service = preselected_service
        self.schedules_by_id: dict[str, list[Vehicle]] = {}
        for v in vehicles:
            self.schedules_by_id.setdefault(v.vehicle_id, []).append(v)

        btn_row = ttk.Frame(self, style="Dialog.TFrame", padding=(22, 0, 22, 18))
        btn_row.pack(side=tk.BOTTOM, fill=tk.X)
        make_header_button(btn_row, "Cancel", self.destroy, padx=16, pady=7).pack(
            side=tk.RIGHT, padx=(8, 0)
        )
        make_solid_button(btn_row, "Complete Service", self._submit, padx=18, pady=7).pack(
            side=tk.RIGHT
        )

        frame = ttk.Frame(self, style="Dialog.TFrame", padding=(22, 18))
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Vehicle:", style="Dialog.TLabel").grid(row=0, column=0, sticky=tk.W, pady=6)
        vehicle_ids = sorted(self.schedules_by_id.keys())
        self.vehicle_var = tk.StringVar(
            value=preselected_id if preselected_id in self.schedules_by_id else (vehicle_ids[0] if vehicle_ids else "")
        )
        self.vehicle_combo = ttk.Combobox(
            frame,
            textvariable=self.vehicle_var,
            values=vehicle_ids,
            state="readonly",
        )
        self.vehicle_combo.grid(row=0, column=1, sticky=tk.EW, pady=6, padx=(12, 0))
        self.vehicle_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_defaults())

        self.info_label = ttk.Label(frame, text="", style="DialogMuted.TLabel")
        self.info_label.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))

        ttk.Label(frame, text="Service Type:", style="Dialog.TLabel").grid(row=2, column=0, sticky=tk.W, pady=6)
        self.service_type_var = tk.StringVar()
        self.service_combo = ttk.Combobox(
            frame,
            textvariable=self.service_type_var,
            state="readonly",
            values=[
                SERVICE_OIL_AND_TIRE,
                SERVICE_NEW_TIRES,
                SERVICE_BRAKE_REPLACEMENT,
                SERVICE_FLUID_FLUSHES,
            ],
        )
        self.service_combo.grid(row=2, column=1, sticky=tk.EW, pady=6, padx=(12, 0))
        self.service_combo.bind("<<ComboboxSelected>>", lambda _e: self._update_interval_info())

        ttk.Label(frame, text="Service Date (YYYY-MM-DD):", style="Dialog.TLabel").grid(row=3, column=0, sticky=tk.W, pady=6)
        self.date_var = tk.StringVar(value=date.today().isoformat())
        ttk.Entry(frame, textvariable=self.date_var).grid(row=3, column=1, sticky=tk.EW, pady=6, padx=(12, 0))

        ttk.Label(frame, text="Service Odometer (mi):", style="Dialog.TLabel").grid(row=4, column=0, sticky=tk.W, pady=6)
        self.odo_var = tk.StringVar()
        self.odo_entry = ttk.Entry(frame, textvariable=self.odo_var)
        self.odo_entry.grid(row=4, column=1, sticky=tk.EW, pady=6, padx=(12, 0))

        ttk.Label(frame, text="Technician Notes:", style="Dialog.TLabel").grid(row=5, column=0, sticky=tk.NW, pady=6)
        self.notes_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.notes_var).grid(row=5, column=1, sticky=tk.EW, pady=6, padx=(12, 0))

        self.bind("<Return>", lambda _e: self._submit())
        self._refresh_defaults(use_preselected_service=True)
        self.finalize_geometry(min_width=540, min_height=430)
        self.odo_entry.focus_set()

    def _refresh_defaults(self, use_preselected_service: bool = False) -> None:
        schedules = self.schedules_by_id.get(self.vehicle_var.get(), [])
        if schedules:
            service_names = [s.service_type for s in schedules]
            self.service_combo.config(values=service_names)
            if use_preselected_service and self.preselected_service in service_names:
                self.service_type_var.set(self.preselected_service)
            elif self.service_type_var.get() not in service_names:
                self.service_type_var.set(service_names[0])
            self.odo_var.set(str(max(s.current_odometer for s in schedules)))
            self._update_interval_info()

    def _update_interval_info(self) -> None:
        schedules = self.schedules_by_id.get(self.vehicle_var.get(), [])
        selected_type = self.service_type_var.get()
        match = next((s for s in schedules if s.service_type == selected_type), None)
        if match:
            self.info_label.config(
                text=f"{match.vehicle_name}  •  Interval: {match.interval_miles:,} mi / {match.interval_days} days  •  Due: {match.next_due_miles:,} mi"
            )

    def _submit(self) -> None:
        vid = self.vehicle_var.get()
        try:
            updated, _rec = record_completed_service(
                vehicles=self.app.vehicles,
                history=self.app.history,
                vehicle_id=vid,
                service_date=self.date_var.get(),
                service_odometer=self.odo_var.get(),
                service_type=self.service_type_var.get(),
                notes=self.notes_var.get(),
            )
            storage.save_vehicles(self.app.vehicles, self.app.vehicles_path)
            storage.save_service_history(self.app.history, self.app.history_path)
        except FleetValidationError as exc:
            messagebox.showerror("Validation Error", str(exc), parent=self)
            return
        except OSError as exc:
            messagebox.showerror("Save Error", f"Failed to persist service record: {exc}", parent=self)
            return

        self.app.refresh_queue(
            select_vehicle_id=updated.vehicle_id,
            select_service_type=updated.service_type,
        )
        self.app.set_status(
            f"Recorded {updated.service_type} for {updated.vehicle_id}. "
            f"Next due: {updated.next_due_miles:,} mi or {updated.next_due_date.isoformat()}."
        )
        self.destroy()


class AddVehicleDialog(BaseFormDialog):
    """Modal dialog to onboard a new vehicle with default or custom service intervals."""

    def __init__(self, parent: "ReminderQueueApp") -> None:
        super().__init__(
            parent,
            title="Add New Fleet Vehicle",
            subtitle="Uses standard 5k / 47k / 56k / 76k intervals by default, or customize below.",
            width=700,
            height=760,
        )
        self.app = parent

        btn_row = ttk.Frame(self, style="Dialog.TFrame", padding=(22, 0, 22, 18))
        btn_row.pack(side=tk.BOTTOM, fill=tk.X)
        make_header_button(btn_row, "Cancel", self.destroy, padx=16, pady=7).pack(
            side=tk.RIGHT, padx=(8, 0)
        )
        make_solid_button(btn_row, "Add Vehicle", self._submit, padx=18, pady=7).pack(
            side=tk.RIGHT
        )

        frame = ttk.Frame(self, style="Dialog.TFrame", padding=(22, 16))
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)

        today_str = date.today().isoformat()
        fields = [
            ("Vehicle ID (e.g. VAN-111):", "vehicle_id", ""),
            ("Vehicle Name:", "vehicle_name", ""),
            ("Vehicle Type:", "vehicle_type", "Cargo Van"),
            ("Primary Service:", "service_type", SERVICE_OIL_AND_TIRE),
            ("Current Odometer (mi):", "current_odometer", ""),
            ("Primary Interval Miles:", "interval_miles", "5000"),
            ("Primary Interval Days:", "interval_days", "90"),
            ("Last Service Date (YYYY-MM-DD):", "last_service_date", today_str),
            ("Last Service Odometer (mi):", "last_service_odometer", ""),
        ]

        self.vars: dict[str, tk.StringVar] = {}
        first_entry: ttk.Entry | None = None

        for row_idx, (label, key, default_val) in enumerate(fields):
            ttk.Label(frame, text=label, style="Dialog.TLabel").grid(row=row_idx, column=0, sticky=tk.W, pady=5)
            var = tk.StringVar(value=default_val)
            self.vars[key] = var
            if key == "vehicle_type":
                widget: ttk.Widget = ttk.Combobox(
                    frame,
                    textvariable=var,
                    values=["Cargo Van", "Box Truck", "Sedan", "Pickup / Utility"],
                )
            elif key == "service_type":
                widget = ttk.Combobox(
                    frame,
                    textvariable=var,
                    values=[
                        SERVICE_OIL_AND_TIRE,
                        SERVICE_NEW_TIRES,
                        SERVICE_BRAKE_REPLACEMENT,
                        SERVICE_FLUID_FLUSHES,
                    ],
                )
            else:
                widget = ttk.Entry(frame, textvariable=var)
                if first_entry is None:
                    first_entry = widget
            widget.grid(row=row_idx, column=1, sticky=tk.EW, pady=5, padx=(12, 0))

        # Optional custom major intervals toggle
        row_offset = len(fields)
        self.custom_major_var = tk.BooleanVar(value=False)
        chk = tk.Checkbutton(
            frame,
            text="Customize major intervals (New Tires, Brake Replacement, Fluid Flushes)",
            variable=self.custom_major_var,
            command=self._toggle_major_inputs,
            bg=COLORS["canvas_bg"],
            fg=COLORS["text_strong"],
            activebackground=COLORS["canvas_bg"],
            selectcolor=COLORS["card_bg"],
            font=("Segoe UI", 9, "bold"),
            anchor=tk.W,
        )
        chk.grid(row=row_offset, column=0, columnspan=2, sticky=tk.W, pady=(12, 6))

        major_box = tk.Frame(
            frame,
            bg=COLORS["card_bg"],
            highlightbackground=COLORS["card_border"],
            highlightthickness=1,
            padx=14,
            pady=10,
        )
        major_box.grid(row=row_offset + 1, column=0, columnspan=2, sticky=tk.EW)
        major_box.columnconfigure(1, weight=1)
        major_box.columnconfigure(2, weight=1)

        tk.Label(major_box, text="Service", bg=COLORS["card_bg"], fg=COLORS["muted"], font=("Segoe UI", 8, "bold")).grid(row=0, column=0, sticky=tk.W)
        tk.Label(major_box, text="Miles", bg=COLORS["card_bg"], fg=COLORS["muted"], font=("Segoe UI", 8, "bold")).grid(row=0, column=1, sticky=tk.W, padx=(12, 0))
        tk.Label(major_box, text="Days", bg=COLORS["card_bg"], fg=COLORS["muted"], font=("Segoe UI", 8, "bold")).grid(row=0, column=2, sticky=tk.W, padx=(12, 0))

        self.major_vars: dict[str, tuple[tk.StringVar, tk.StringVar]] = {}
        self.major_entries: list[ttk.Entry] = []
        for idx, (svc_name, def_miles, def_days) in enumerate(STANDARD_SERVICE_INTERVALS[1:], start=1):
            m_var = tk.StringVar(value=str(def_miles))
            d_var = tk.StringVar(value=str(def_days))
            self.major_vars[svc_name] = (m_var, d_var)
            tk.Label(
                major_box,
                text=svc_name,
                bg=COLORS["card_bg"],
                fg=COLORS["text"],
                font=("Segoe UI", 9),
            ).grid(row=idx, column=0, sticky=tk.W, pady=4)
            e_m = ttk.Entry(major_box, textvariable=m_var, width=12)
            e_m.grid(row=idx, column=1, sticky=tk.EW, padx=(12, 0), pady=4)
            e_d = ttk.Entry(major_box, textvariable=d_var, width=12)
            e_d.grid(row=idx, column=2, sticky=tk.EW, padx=(12, 0), pady=4)
            self.major_entries.extend([e_m, e_d])

        self._toggle_major_inputs()

        self.bind("<Return>", lambda _e: self._submit())
        self.finalize_geometry(min_width=620, min_height=680)
        if first_entry is not None:
            first_entry.focus_set()

    def _toggle_major_inputs(self) -> None:
        state = "normal" if self.custom_major_var.get() else "disabled"
        for entry in self.major_entries:
            entry.configure(state=state)

    def _submit(self) -> None:
        custom_map: dict[str, tuple[str, str]] | None = None
        if self.custom_major_var.get():
            custom_map = {
                svc: (m_var.get(), d_var.get())
                for svc, (m_var, d_var) in self.major_vars.items()
            }
        try:
            created = create_vehicle(
                vehicles=self.app.vehicles,
                vehicle_id=self.vars["vehicle_id"].get(),
                vehicle_name=self.vars["vehicle_name"].get(),
                vehicle_type=self.vars["vehicle_type"].get(),
                service_type=self.vars["service_type"].get(),
                current_odometer=self.vars["current_odometer"].get(),
                interval_miles=self.vars["interval_miles"].get(),
                interval_days=self.vars["interval_days"].get(),
                last_service_date=self.vars["last_service_date"].get(),
                last_service_odometer=self.vars["last_service_odometer"].get(),
                custom_intervals=custom_map,
            )
            storage.save_vehicles(self.app.vehicles, self.app.vehicles_path)
        except FleetValidationError as exc:
            messagebox.showerror("Validation Error", str(exc), parent=self)
            return
        except OSError as exc:
            messagebox.showerror("Save Error", f"Failed to save new vehicle: {exc}", parent=self)
            return

        self.app.refresh_queue(select_vehicle_id=created.vehicle_id)
        self.app.set_status(f"Added {created.vehicle_id} ({created.vehicle_name}) to fleet.")
        self.destroy()


class CustomizeIntervalsDialog(BaseFormDialog):
    """Modal dialog to customize preventive maintenance intervals for a specific vehicle."""

    def __init__(
        self,
        parent: "ReminderQueueApp",
        vehicles: list[Vehicle],
        preselected_id: str | None = None,
    ) -> None:
        super().__init__(
            parent,
            title="Customize Vehicle Intervals",
            subtitle="Adjust mileage & calendar intervals to match this vehicle's workload.",
            width=780,
            height=540,
        )
        self.app = parent
        self.schedules_by_id: dict[str, list[Vehicle]] = {}
        for v in vehicles:
            self.schedules_by_id.setdefault(v.vehicle_id, []).append(v)

        body = tk.Frame(self, bg=COLORS["canvas_bg"], padx=22, pady=18)
        body.pack(fill=tk.BOTH, expand=True)

        # Footer Buttons (docked at bottom so they stay visible on resize)
        footer = tk.Frame(body, bg=COLORS["canvas_bg"], pady=12)
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        make_header_button(footer, "Reset to Defaults", self._reset_defaults, padx=14, pady=7).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        make_header_button(footer, "+ Add Service", self._open_add_service, padx=14, pady=7).pack(
            side=tk.LEFT
        )
        make_header_button(footer, "Cancel", self.destroy, padx=16, pady=7).pack(
            side=tk.RIGHT, padx=(8, 0)
        )
        make_solid_button(footer, "Save Custom Intervals", self._submit, padx=18, pady=7).pack(
            side=tk.RIGHT
        )

        # Vehicle Picker
        picker_card = tk.Frame(
            body,
            bg=COLORS["card_bg"],
            highlightbackground=COLORS["card_border"],
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        picker_card.pack(fill=tk.X, pady=(0, 12))

        top_row = tk.Frame(picker_card, bg=COLORS["card_bg"])
        top_row.pack(fill=tk.X)
        tk.Label(
            top_row,
            text="Vehicle:",
            bg=COLORS["card_bg"],
            fg=COLORS["text_strong"],
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 8))

        vehicle_ids = sorted(self.schedules_by_id.keys())
        self.vehicle_var = tk.StringVar(
            value=preselected_id if preselected_id in self.schedules_by_id else (vehicle_ids[0] if vehicle_ids else "")
        )
        combo = ttk.Combobox(
            top_row,
            textvariable=self.vehicle_var,
            values=vehicle_ids,
            state="readonly",
            width=14,
        )
        combo.pack(side=tk.LEFT, padx=(0, 12))
        combo.bind("<<ComboboxSelected>>", lambda _e: self._populate_rows())

        self.vehicle_info_var = tk.StringVar(value="")
        tk.Label(
            top_row,
            textvariable=self.vehicle_info_var,
            bg=COLORS["card_bg"],
            fg=COLORS["muted"],
            font=("Segoe UI", 9),
            anchor=tk.W,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Interval Editor Grid
        self.grid_card = tk.Frame(
            body,
            bg=COLORS["card_bg"],
            highlightbackground=COLORS["card_border"],
            highlightthickness=1,
            padx=16,
            pady=14,
        )
        self.grid_card.pack(fill=tk.BOTH, expand=True)
        self.grid_card.columnconfigure(0, weight=2)
        self.grid_card.columnconfigure(1, weight=2)
        self.grid_card.columnconfigure(2, weight=1)
        self.grid_card.columnconfigure(3, weight=1)

        self.row_vars: dict[str, tuple[tk.StringVar, tk.StringVar]] = {}
        self._populate_rows()
        self.finalize_geometry(min_width=680, min_height=460)

    def _populate_rows(self) -> None:
        for child in self.grid_card.winfo_children():
            child.destroy()
        self.row_vars.clear()

        vid = self.vehicle_var.get()
        schedules = self.schedules_by_id.get(vid, [])
        if not schedules:
            return

        primary = schedules[0]
        self.vehicle_info_var.set(
            f"{primary.vehicle_name} ({primary.vehicle_type})  •  {primary.current_odometer:,} mi"
        )

        headers = ["SERVICE INTERVAL", "LAST COMPLETED", "INTERVAL MILES", "INTERVAL DAYS"]
        for col_idx, h_text in enumerate(headers):
            tk.Label(
                self.grid_card,
                text=h_text,
                bg=COLORS["card_bg"],
                fg=COLORS["muted"],
                font=("Segoe UI", 8, "bold"),
                anchor=tk.W,
            ).grid(row=0, column=col_idx, sticky=tk.W, padx=(0 if col_idx == 0 else 12, 0), pady=(0, 8))

        for row_idx, sched in enumerate(schedules, start=1):
            tk.Label(
                self.grid_card,
                text=sched.service_type,
                bg=COLORS["card_bg"],
                fg=COLORS["text_strong"],
                font=("Segoe UI", 9, "bold"),
                anchor=tk.W,
            ).grid(row=row_idx, column=0, sticky=tk.W, pady=6)

            tk.Label(
                self.grid_card,
                text=f"{sched.last_service_date.isoformat()} @ {sched.last_service_odometer:,}",
                bg=COLORS["card_bg"],
                fg=COLORS["muted"],
                font=("Segoe UI", 9),
                anchor=tk.W,
            ).grid(row=row_idx, column=1, sticky=tk.W, padx=(12, 0), pady=6)

            m_var = tk.StringVar(value=str(sched.interval_miles))
            d_var = tk.StringVar(value=str(sched.interval_days))
            self.row_vars[sched.service_type] = (m_var, d_var)

            ttk.Entry(self.grid_card, textvariable=m_var, width=12).grid(
                row=row_idx, column=2, sticky=tk.EW, padx=(12, 0), pady=6
            )
            ttk.Entry(self.grid_card, textvariable=d_var, width=10).grid(
                row=row_idx, column=3, sticky=tk.EW, padx=(12, 0), pady=6
            )

    def _reset_defaults(self) -> None:
        defaults = {name: (m, d) for name, m, d in STANDARD_SERVICE_INTERVALS}
        for svc_type, (m_var, d_var) in self.row_vars.items():
            if svc_type in defaults:
                def_m, def_d = defaults[svc_type]
                m_var.set(str(def_m))
                d_var.set(str(def_d))

    def _open_add_service(self) -> None:
        vid = self.vehicle_var.get()
        self.destroy()
        AddServiceScheduleDialog(self.app, self.app.vehicles, preselected_id=vid)

    def _submit(self) -> None:
        vid = self.vehicle_var.get()
        updates = {
            svc_type: (m_var.get(), d_var.get())
            for svc_type, (m_var, d_var) in self.row_vars.items()
        }
        try:
            update_vehicle_intervals(self.app.vehicles, vid, updates)
            storage.save_vehicles(self.app.vehicles, self.app.vehicles_path)
        except FleetValidationError as exc:
            messagebox.showerror("Validation Error", str(exc), parent=self)
            return
        except OSError as exc:
            messagebox.showerror("Save Error", f"Failed to save custom intervals: {exc}", parent=self)
            return

        self.app.refresh_queue(select_vehicle_id=vid)
        self.app.set_status(f"Saved custom maintenance intervals for {vid} and recalculated queue.")
        self.destroy()


class AddServiceScheduleDialog(BaseFormDialog):
    """Modal dialog to attach an additional preventive service & mileage interval to a vehicle."""

    def __init__(
        self,
        parent: "ReminderQueueApp",
        vehicles: list[Vehicle],
        preselected_id: str | None = None,
    ) -> None:
        super().__init__(
            parent,
            title="Add Service to Vehicle",
            subtitle="Add a vehicle-specific preventive maintenance schedule and mileage interval.",
            width=640,
            height=520,
        )
        self.app = parent
        self.schedules_by_id: dict[str, list[Vehicle]] = {}
        for v in vehicles:
            self.schedules_by_id.setdefault(v.vehicle_id, []).append(v)

        btn_row = ttk.Frame(self, style="Dialog.TFrame", padding=(22, 0, 22, 18))
        btn_row.pack(side=tk.BOTTOM, fill=tk.X)
        make_header_button(btn_row, "Cancel", self.destroy, padx=16, pady=7).pack(
            side=tk.RIGHT, padx=(8, 0)
        )
        make_solid_button(btn_row, "Add Service Schedule", self._submit, padx=18, pady=7).pack(
            side=tk.RIGHT
        )

        frame = ttk.Frame(self, style="Dialog.TFrame", padding=(22, 18))
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Vehicle:", style="Dialog.TLabel").grid(row=0, column=0, sticky=tk.W, pady=6)
        vehicle_ids = sorted(self.schedules_by_id.keys())
        self.vehicle_var = tk.StringVar(
            value=preselected_id if preselected_id in self.schedules_by_id else (vehicle_ids[0] if vehicle_ids else "")
        )
        combo = ttk.Combobox(
            frame,
            textvariable=self.vehicle_var,
            values=vehicle_ids,
            state="readonly",
        )
        combo.grid(row=0, column=1, sticky=tk.EW, pady=6, padx=(12, 0))
        combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_vehicle_info())

        self.info_label = ttk.Label(frame, text="", style="DialogMuted.TLabel")
        self.info_label.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))

        ttk.Label(frame, text="Service Name:", style="Dialog.TLabel").grid(row=2, column=0, sticky=tk.W, pady=6)
        self.service_var = tk.StringVar()
        self.service_combo = ttk.Combobox(
            frame,
            textvariable=self.service_var,
            values=[
                "DOT Annual Inspection",
                "Liftgate Hydraulic Service",
                "DPF Cleaning",
                "Transmission Service",
                "Timing Belt Replacement",
                "Air & Cabin Filter",
                "Wheel Alignment",
            ],
        )
        self.service_combo.grid(row=2, column=1, sticky=tk.EW, pady=6, padx=(12, 0))

        ttk.Label(frame, text="Interval Miles:", style="Dialog.TLabel").grid(row=3, column=0, sticky=tk.W, pady=6)
        self.miles_var = tk.StringVar(value="15000")
        ttk.Entry(frame, textvariable=self.miles_var).grid(row=3, column=1, sticky=tk.EW, pady=6, padx=(12, 0))

        ttk.Label(frame, text="Interval Days:", style="Dialog.TLabel").grid(row=4, column=0, sticky=tk.W, pady=6)
        self.days_var = tk.StringVar(value="365")
        ttk.Entry(frame, textvariable=self.days_var).grid(row=4, column=1, sticky=tk.EW, pady=6, padx=(12, 0))

        ttk.Label(frame, text="Last Service Date (YYYY-MM-DD):", style="Dialog.TLabel").grid(
            row=5, column=0, sticky=tk.W, pady=6
        )
        self.last_date_var = tk.StringVar(value=date.today().isoformat())
        ttk.Entry(frame, textvariable=self.last_date_var).grid(
            row=5, column=1, sticky=tk.EW, pady=6, padx=(12, 0)
        )

        ttk.Label(frame, text="Last Service Odometer (mi):", style="Dialog.TLabel").grid(
            row=6, column=0, sticky=tk.W, pady=6
        )
        self.last_odo_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.last_odo_var).grid(
            row=6, column=1, sticky=tk.EW, pady=6, padx=(12, 0)
        )

        self.bind("<Return>", lambda _e: self._submit())
        self._refresh_vehicle_info()
        self.finalize_geometry(min_width=560, min_height=450)
        self.service_combo.focus_set()

    def _refresh_vehicle_info(self) -> None:
        schedules = self.schedules_by_id.get(self.vehicle_var.get(), [])
        if schedules:
            v = schedules[0]
            cur_odo = max(s.current_odometer for s in schedules)
            self.info_label.config(
                text=f"{v.vehicle_name} ({v.vehicle_type})  •  Current: {cur_odo:,} mi ({len(schedules)} active services)"
            )
            self.last_odo_var.set(str(cur_odo))

    def _submit(self) -> None:
        vid = self.vehicle_var.get()
        try:
            created = add_vehicle_service(
                vehicles=self.app.vehicles,
                vehicle_id=vid,
                service_type=self.service_var.get(),
                interval_miles=self.miles_var.get(),
                interval_days=self.days_var.get(),
                last_service_date=self.last_date_var.get(),
                last_service_odometer=self.last_odo_var.get(),
            )
            storage.save_vehicles(self.app.vehicles, self.app.vehicles_path)
        except FleetValidationError as exc:
            messagebox.showerror("Validation Error", str(exc), parent=self)
            return
        except OSError as exc:
            messagebox.showerror("Save Error", f"Failed to save new service schedule: {exc}", parent=self)
            return

        self.app.refresh_queue(
            select_vehicle_id=created.vehicle_id,
            select_service_type=created.service_type,
        )
        self.app.set_status(
            f"Added '{created.service_type}' ({created.interval_miles:,} mi / {created.interval_days}d) to {created.vehicle_id}."
        )
        self.destroy()


class RemoveVehicleDialog(BaseFormDialog):
    """Modal dialog to remove a sold or retired vehicle from the active fleet."""

    def __init__(
        self,
        parent: "ReminderQueueApp",
        vehicles: list[Vehicle],
        preselected_id: str | None = None,
    ) -> None:
        super().__init__(
            parent,
            title="Remove Sold / Retired Vehicle",
            subtitle="Removes all preventive schedules for a sold vehicle from the active queue.",
            width=600,
            height=400,
        )
        self.app = parent
        self.schedules_by_id: dict[str, list[Vehicle]] = {}
        for v in vehicles:
            self.schedules_by_id.setdefault(v.vehicle_id, []).append(v)

        btn_row = ttk.Frame(self, style="Dialog.TFrame", padding=(22, 0, 22, 18))
        btn_row.pack(side=tk.BOTTOM, fill=tk.X)
        make_header_button(btn_row, "Cancel", self.destroy, padx=16, pady=7).pack(
            side=tk.RIGHT, padx=(8, 0)
        )
        remove_btn = tk.Button(
            btn_row,
            text="Remove Vehicle",
            command=self._submit,
            bg="#DC2626",
            fg="#FFFFFF",
            activebackground="#B91C1C",
            activeforeground="#FFFFFF",
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=18,
            pady=7,
            cursor="hand2",
        )
        remove_btn.pack(side=tk.RIGHT)

        frame = ttk.Frame(self, style="Dialog.TFrame", padding=(22, 18))
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Vehicle to Remove:", style="Dialog.TLabel").grid(
            row=0, column=0, sticky=tk.W, pady=7
        )
        vehicle_ids = sorted(self.schedules_by_id.keys())
        self.vehicle_var = tk.StringVar(
            value=preselected_id if preselected_id in self.schedules_by_id else (vehicle_ids[0] if vehicle_ids else "")
        )
        combo = ttk.Combobox(
            frame,
            textvariable=self.vehicle_var,
            values=vehicle_ids,
            state="readonly",
        )
        combo.grid(row=0, column=1, sticky=tk.EW, pady=7, padx=(12, 0))
        combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_summary())

        self.summary_label = ttk.Label(frame, text="", style="DialogMuted.TLabel")
        self.summary_label.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(4, 12))

        self.delete_logs_var = tk.BooleanVar(value=False)
        chk = tk.Checkbutton(
            frame,
            text="Also delete historical service & daily mileage logs for this vehicle",
            variable=self.delete_logs_var,
            bg=COLORS["canvas_bg"],
            fg=COLORS["text"],
            activebackground=COLORS["canvas_bg"],
            selectcolor=COLORS["card_bg"],
            font=("Segoe UI", 9),
            anchor=tk.W,
        )
        chk.grid(row=2, column=0, columnspan=2, sticky=tk.W, pady=(4, 8))

        self._refresh_summary()
        self.finalize_geometry(min_width=540, min_height=350)

    def _refresh_summary(self) -> None:
        vid = self.vehicle_var.get()
        schedules = self.schedules_by_id.get(vid, [])
        if not schedules:
            self.summary_label.config(text="")
            return
        v = schedules[0]
        svc_count = sum(1 for r in self.app.history if r.vehicle_id.strip().upper() == vid.upper())
        odo_count = sum(1 for e in self.app.odometer_history if e.vehicle_id.strip().upper() == vid.upper())
        self.summary_label.config(
            text=(
                f"{v.vehicle_name} ({v.vehicle_type}) @ {v.current_odometer:,} mi\n"
                f"Active schedules: {len(schedules)}  •  Service logs: {svc_count}  •  Daily mileage entries: {odo_count}"
            )
        )

    def _submit(self) -> None:
        vid = self.vehicle_var.get()
        delete_logs = self.delete_logs_var.get()
        try:
            removed_count = remove_vehicle(
                vehicles=self.app.vehicles,
                vehicle_id=vid,
                history=self.app.history,
                odometer_history=self.app.odometer_history,
                remove_logs=delete_logs,
            )
            storage.save_vehicles(self.app.vehicles, self.app.vehicles_path)
            if delete_logs:
                storage.save_service_history(self.app.history, self.app.history_path)
                storage.save_odometer_history(self.app.odometer_history, self.app.odometer_path)
        except FleetValidationError as exc:
            messagebox.showerror("Validation Error", str(exc), parent=self)
            return
        except OSError as exc:
            messagebox.showerror("Save Error", f"Failed to persist fleet removal: {exc}", parent=self)
            return

        self.app.refresh_queue()
        suffix = " and purged historical logs" if delete_logs else " (historical logs preserved)"
        self.app.set_status(
            f"Removed sold vehicle {vid} ({removed_count} schedules){suffix}."
        )
        self.destroy()


class VehicleServiceRecordDialog(BaseFormDialog):
    """Modal dossier showing all schedules, service logs, and daily mileage entries for one vehicle."""

    def __init__(
        self,
        parent: "ReminderQueueApp",
        preselected_id: str | None = None,
    ) -> None:
        super().__init__(
            parent,
            title="Complete Vehicle Service Record",
            subtitle="Preventive schedule statuses, service history logs, and daily mileage entries.",
            width=1040,
            height=740,
        )
        self.app = parent
        self.current_summary: VehicleServiceSummary | None = None

        vehicle_ids = sorted({v.vehicle_id for v in parent.vehicles})
        initial_id = (
            preselected_id
            if preselected_id in vehicle_ids
            else (vehicle_ids[0] if vehicle_ids else "")
        )

        body = tk.Frame(self, bg=COLORS["canvas_bg"], padx=20, pady=16)
        body.pack(fill=tk.BOTH, expand=True)

        # Vehicle Switcher + Overview Card
        top_card = tk.Frame(
            body,
            bg=COLORS["card_bg"],
            highlightbackground=COLORS["card_border"],
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        top_card.pack(fill=tk.X, pady=(0, 12))

        picker_row = tk.Frame(top_card, bg=COLORS["card_bg"])
        picker_row.pack(fill=tk.X)

        tk.Label(
            picker_row,
            text="Vehicle:",
            bg=COLORS["card_bg"],
            fg=COLORS["text_strong"],
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 8))

        self.vehicle_var = tk.StringVar(value=initial_id)
        self.vehicle_combo = ttk.Combobox(
            picker_row,
            textvariable=self.vehicle_var,
            values=vehicle_ids,
            state="readonly",
            width=14,
        )
        self.vehicle_combo.pack(side=tk.LEFT, padx=(0, 14))
        self.vehicle_combo.bind("<<ComboboxSelected>>", lambda _e: self.reload_record())

        self.overview_var = tk.StringVar(value="")
        tk.Label(
            picker_row,
            textvariable=self.overview_var,
            bg=COLORS["card_bg"],
            fg=COLORS["text"],
            font=("Segoe UI", 10, "bold"),
            anchor=tk.W,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.metrics_var = tk.StringVar(value="")
        tk.Label(
            top_card,
            textvariable=self.metrics_var,
            bg=COLORS["card_bg"],
            fg=COLORS["muted"],
            font=("Segoe UI", 9),
            anchor=tk.W,
        ).pack(fill=tk.X, pady=(6, 0))

        # Section 1: Preventive Maintenance Schedules
        sched_card = tk.Frame(
            body,
            bg=COLORS["card_bg"],
            highlightbackground=COLORS["card_border"],
            highlightthickness=1,
        )
        sched_card.pack(fill=tk.X, pady=(0, 12))

        tk.Label(
            sched_card,
            text="Preventive Maintenance Schedules",
            bg=COLORS["card_bg"],
            fg=COLORS["text_strong"],
            font=("Segoe UI", 10, "bold"),
            anchor=tk.W,
            padx=14,
            pady=9,
        ).pack(fill=tk.X)
        tk.Frame(sched_card, bg=COLORS["divider"], height=1).pack(fill=tk.X)

        sched_cols = (
            "service_type",
            "status",
            "interval",
            "last_service",
            "next_due_miles",
            "next_due_date",
            "reason",
        )
        self.sched_tree = ttk.Treeview(
            sched_card,
            columns=sched_cols,
            show="headings",
            height=4,
            selectmode="browse",
        )
        sched_headings = {
            "service_type": ("SERVICE INTERVAL", 168, tk.W),
            "status": ("STATUS", 86, tk.CENTER),
            "interval": ("CYCLE", 110, tk.W),
            "last_service": ("LAST SERVICE", 145, tk.W),
            "next_due_miles": ("DUE MILES", 86, tk.E),
            "next_due_date": ("DUE DATE", 88, tk.CENTER),
            "reason": ("STATUS REASON", 175, tk.W),
        }
        for col, (label, width, anchor) in sched_headings.items():
            self.sched_tree.heading(col, text=label)
            self.sched_tree.column(col, width=width, minwidth=60, anchor=anchor)

        self.sched_tree.tag_configure(
            STATUS_OVERDUE, background=COLORS["overdue_bg"], foreground=COLORS["overdue_fg"]
        )
        self.sched_tree.tag_configure(
            STATUS_DUE_SOON, background=COLORS["due_soon_bg"], foreground=COLORS["due_soon_fg"]
        )
        self.sched_tree.tag_configure(
            STATUS_OK, background=COLORS["ok_bg"], foreground=COLORS["ok_fg"]
        )
        self.sched_tree.pack(fill=tk.X)

        # Section 2: Tabbed History (Service Logs + Daily Mileage Entries)
        tabs_card = tk.Frame(
            body,
            bg=COLORS["card_bg"],
            highlightbackground=COLORS["card_border"],
            highlightthickness=1,
        )
        tabs_card.pack(fill=tk.BOTH, expand=True)

        self.notebook = ttk.Notebook(tabs_card)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        # Tab 1: Service History Logs
        self.log_tab = tk.Frame(self.notebook, bg=COLORS["card_bg"])
        self.notebook.add(self.log_tab, text="Service History Logs")

        log_cols = ("log_id", "service_date", "service_odometer", "service_type", "notes")
        self.log_tree = ttk.Treeview(
            self.log_tab,
            columns=log_cols,
            show="headings",
            height=6,
            selectmode="browse",
        )
        log_headings = {
            "log_id": ("LOG ID", 86, tk.W),
            "service_date": ("DATE", 98, tk.CENTER),
            "service_odometer": ("ODOMETER", 98, tk.E),
            "service_type": ("SERVICE PERFORMED", 185, tk.W),
            "notes": ("TECHNICIAN NOTES", 340, tk.W),
        }
        for col, (label, width, anchor) in log_headings.items():
            self.log_tree.heading(col, text=label)
            self.log_tree.column(col, width=width, minwidth=65, anchor=anchor)

        log_scroll = ttk.Scrollbar(self.log_tab, orient=tk.VERTICAL, command=self.log_tree.yview)
        self.log_tree.configure(yscrollcommand=log_scroll.set)
        self.log_tree.grid(row=0, column=0, sticky=tk.NSEW)
        log_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.log_tab.rowconfigure(0, weight=1)
        self.log_tab.columnconfigure(0, weight=1)

        # Tab 2: Daily Mileage Entries
        self.odo_tab = tk.Frame(self.notebook, bg=COLORS["card_bg"])
        self.notebook.add(self.odo_tab, text="Daily Mileage Entries")

        odo_cols = ("entry_id", "reading_date", "odometer", "notes")
        self.odo_tree = ttk.Treeview(
            self.odo_tab,
            columns=odo_cols,
            show="headings",
            height=6,
            selectmode="browse",
        )
        odo_headings = {
            "entry_id": ("ENTRY ID", 95, tk.W),
            "reading_date": ("DATE", 110, tk.CENTER),
            "odometer": ("ODOMETER", 120, tk.E),
            "notes": ("NOTES", 480, tk.W),
        }
        for col, (label, width, anchor) in odo_headings.items():
            self.odo_tree.heading(col, text=label)
            self.odo_tree.column(col, width=width, minwidth=65, anchor=anchor)

        odo_scroll = ttk.Scrollbar(self.odo_tab, orient=tk.VERTICAL, command=self.odo_tree.yview)
        self.odo_tree.configure(yscrollcommand=odo_scroll.set)
        self.odo_tree.grid(row=0, column=0, sticky=tk.NSEW)
        odo_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.odo_tab.rowconfigure(0, weight=1)
        self.odo_tab.columnconfigure(0, weight=1)

        # Footer Actions (docked at bottom so buttons never clip when resized)
        footer = tk.Frame(body, bg=COLORS["canvas_bg"], pady=12)
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        make_header_button(footer, "Export Service Record (CSV & TXT)", self._export_record, accent=True, padx=12, pady=6).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        make_header_button(footer, "Customize Intervals", self._open_customize_intervals, padx=12, pady=6).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        make_header_button(footer, "+ Add Service", self._open_add_service, padx=12, pady=6).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        make_header_button(footer, "Log Odometer", self._open_log_odometer, padx=12, pady=6).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        make_solid_button(footer, "Record Service", self._open_record_service, padx=14, pady=6).pack(
            side=tk.LEFT
        )
        make_header_button(footer, "Close", self.destroy, padx=16, pady=6).pack(side=tk.RIGHT)

        self.reload_record()
        self.finalize_geometry(min_width=860, min_height=580)

    def reload_record(self) -> None:
        vid = self.vehicle_var.get()
        if not vid:
            return
        try:
            summary = get_vehicle_service_record(
                self.app.vehicles,
                self.app.history,
                vid,
                reference_date=date.today(),
                odometer_entries=self.app.odometer_history,
            )
        except FleetValidationError as exc:
            messagebox.showerror("Record Error", str(exc), parent=self)
            return

        self.current_summary = summary
        self.overview_var.set(f"{summary.vehicle_name} ({summary.vehicle_type})")
        source_labels = {
            "daily_entries": "daily mileage entries",
            "service_history": "service history",
            "combined": "daily + service logs",
            "fallback": "45.0 mi/day fallback",
        }
        src_desc = source_labels.get(summary.rate_source, summary.rate_source)
        self.metrics_var.set(
            f"Current Odometer: {summary.current_odometer:,} mi  •  "
            f"Burn Rate: {summary.avg_daily_miles:.1f} mi/day ({src_desc})  •  "
            f"Service Logs: {len(summary.service_logs)}  •  "
            f"Daily Mileage Entries: {len(summary.odometer_entries)}"
        )

        self.sched_tree.delete(*self.sched_tree.get_children())
        for item in summary.schedule_items:
            v = item.vehicle
            self.sched_tree.insert(
                "",
                tk.END,
                values=(
                    v.service_type,
                    item.status,
                    f"{v.interval_miles:,} mi / {v.interval_days}d",
                    f"{v.last_service_date.isoformat()} @ {v.last_service_odometer:,}",
                    f"{v.next_due_miles:,}",
                    v.next_due_date.isoformat(),
                    item.reason,
                ),
                tags=(item.status,),
            )

        self.notebook.tab(0, text=f"Service History Logs ({len(summary.service_logs)})")
        self.notebook.tab(1, text=f"Daily Mileage Entries ({len(summary.odometer_entries)})")

        self.log_tree.delete(*self.log_tree.get_children())
        for rec in summary.service_logs:
            self.log_tree.insert(
                "",
                tk.END,
                values=(
                    rec.log_id,
                    rec.service_date.isoformat(),
                    f"{rec.service_odometer:,} mi",
                    rec.service_type,
                    rec.notes or "—",
                ),
            )

        self.odo_tree.delete(*self.odo_tree.get_children())
        for entry in summary.odometer_entries:
            self.odo_tree.insert(
                "",
                tk.END,
                values=(
                    entry.entry_id,
                    entry.reading_date.isoformat(),
                    f"{entry.odometer:,} mi",
                    entry.notes or "—",
                ),
            )

    def _export_record(self) -> None:
        if not self.current_summary:
            return
        try:
            csv_path, txt_path = storage.export_vehicle_record_batch(
                self.current_summary,
                export_dir=self.app.exports_dir,
                export_date=date.today(),
            )
        except OSError as exc:
            messagebox.showerror("Export Error", f"Failed to export vehicle record: {exc}", parent=self)
            return

        self.app.set_status(f"Exported service record for {self.current_summary.vehicle_id} to {csv_path.name} & {txt_path.name}.")
        messagebox.showinfo(
            "Vehicle Record Exported",
            f"Saved complete service record for {self.current_summary.vehicle_id}:\n\n"
            f"1. Spreadsheet CSV:\n{csv_path}\n\n"
            f"2. Formatted TXT Dossier:\n{txt_path}",
            parent=self,
        )

    def _open_customize_intervals(self) -> None:
        vid = self.vehicle_var.get()
        self.destroy()
        CustomizeIntervalsDialog(self.app, self.app.vehicles, preselected_id=vid)

    def _open_add_service(self) -> None:
        vid = self.vehicle_var.get()
        self.destroy()
        AddServiceScheduleDialog(self.app, self.app.vehicles, preselected_id=vid)

    def _open_log_odometer(self) -> None:
        vid = self.vehicle_var.get()
        self.destroy()
        LogOdometerDialog(self.app, self.app.vehicles, preselected_id=vid)

    def _open_record_service(self) -> None:
        vid = self.vehicle_var.get()
        selected_sched = self.sched_tree.selection()
        stype = None
        if selected_sched:
            vals = self.sched_tree.item(selected_sched[0], "values")
            if vals:
                stype = vals[0]
        self.destroy()
        RecordServiceDialog(
            self.app,
            self.app.vehicles,
            preselected_id=vid,
            preselected_service=stype,
        )


class ReminderQueueApp(tk.Tk):
    """Main desktop window styled with a dark sidebar + crisp light SaaS workspace."""

    def __init__(self) -> None:
        _enable_high_dpi()
        super().__init__()
        self.title("Preventive Service & Mileage Reminder Queue")
        self.geometry("1340x780")
        self.minsize(1080, 620)
        self.configure(bg=COLORS["canvas_bg"])

        self.vehicles_path = storage.DEFAULT_VEHICLES_PATH
        self.history_path = storage.DEFAULT_HISTORY_PATH
        self.odometer_path = storage.DEFAULT_ODOMETER_PATH
        self.exports_dir = storage.EXPORTS_DIR

        self.vehicles: list[Vehicle] = []
        self.history: list[ServiceRecord] = []
        self.odometer_history: list[OdometerEntry] = []
        self.all_queue_items: list[QueueItem] = []
        self.visible_items: list[QueueItem] = []

        self.actionable_only_var = tk.BooleanVar(value=False)
        self.service_filter_var = tk.StringVar(value="All Services")
        self.search_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Ready.")
        self.queue_count_var = tk.StringVar(value="Showing 0 of 0 schedules")
        self.callout_body_var = tk.StringVar(value="Evaluating fleet maintenance thresholds...")

        self.inspector_title_var = tk.StringVar(value="Select a row to inspect details")
        self.inspector_meta_var = tk.StringVar(value="")
        self.inspector_note_var = tk.StringVar(value="")

        self.kpi_vars: dict[str, tk.StringVar] = {
            "total": tk.StringVar(value="0"),
            "overdue": tk.StringVar(value="0"),
            "due_soon": tk.StringVar(value="0"),
            "ok": tk.StringVar(value="0"),
        }

        self.nav_items: dict[str, tuple[tk.Frame, tk.Frame, tk.Label]] = {}
        self.step_boxes: dict[str, tuple[tk.Frame, tk.Label]] = {}

        self._configure_styles()
        self._build_layout()
        self._load_data()
        self.refresh_queue()

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        self.option_add("*TCombobox*Listbox.background", COLORS["card_bg"])
        self.option_add("*TCombobox*Listbox.foreground", COLORS["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", COLORS["selection_bg"])
        self.option_add("*TCombobox*Listbox.selectForeground", COLORS["selection_fg"])

        style.configure("Dialog.TFrame", background=COLORS["canvas_bg"])
        style.configure(
            "Dialog.TLabel",
            background=COLORS["canvas_bg"],
            foreground=COLORS["text"],
            font=("Segoe UI", 9),
        )
        style.configure(
            "DialogMuted.TLabel",
            background=COLORS["canvas_bg"],
            foreground=COLORS["muted"],
            font=("Segoe UI", 9),
        )

        style.configure(
            "TEntry",
            fieldbackground=COLORS["input_bg"],
            foreground=COLORS["text"],
            insertcolor=COLORS["emerald"],
            bordercolor=COLORS["input_border"],
            lightcolor=COLORS["input_border"],
            darkcolor=COLORS["input_border"],
            padding=(8, 5),
        )
        style.map("TEntry", bordercolor=[("focus", COLORS["emerald"])])

        style.configure(
            "TCombobox",
            fieldbackground=COLORS["input_bg"],
            background=COLORS["card_bg"],
            foreground=COLORS["text"],
            arrowcolor=COLORS["muted"],
            bordercolor=COLORS["input_border"],
            lightcolor=COLORS["input_border"],
            darkcolor=COLORS["input_border"],
            padding=(8, 5),
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", COLORS["input_bg"])],
            foreground=[("readonly", COLORS["text"])],
            bordercolor=[("focus", COLORS["emerald"])],
        )

        style.configure(
            "Treeview",
            font=("Segoe UI", 9),
            rowheight=32,
            background=COLORS["card_bg"],
            fieldbackground=COLORS["card_bg"],
            foreground=COLORS["text"],
            borderwidth=0,
        )
        style.map(
            "Treeview",
            background=[("selected", COLORS["selection_bg"])],
            foreground=[("selected", COLORS["selection_fg"])],
        )
        style.configure(
            "Treeview.Heading",
            font=("Segoe UI", 8, "bold"),
            background="#F1F5F9",
            foreground="#475569",
            bordercolor=COLORS["card_border"],
            lightcolor="#F1F5F9",
            darkcolor="#F1F5F9",
            padding=(10, 8),
        )
        style.map(
            "Treeview.Heading",
            background=[("active", "#E2E8F0")],
            foreground=[("active", COLORS["text_strong"])],
        )

        style.configure(
            "TScrollbar",
            background="#CBD5E1",
            troughcolor="#F1F5F9",
            bordercolor="#F1F5F9",
            arrowcolor="#475569",
        )
        style.map("TScrollbar", background=[("active", "#94A3B8")])

    def _build_layout(self) -> None:
        root_shell = tk.Frame(self, bg=COLORS["canvas_bg"])
        root_shell.pack(fill=tk.BOTH, expand=True)

        # Left Dark Sidebar (Black & Emerald)
        sidebar = tk.Frame(root_shell, bg=COLORS["sidebar_bg"], width=232)
        sidebar.pack(side=tk.LEFT, fill=tk.Y)
        sidebar.pack_propagate(False)
        self._build_sidebar(sidebar)

        # Right Workspace
        workspace = tk.Frame(root_shell, bg=COLORS["canvas_bg"])
        workspace.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._build_workspace(workspace)

    def _build_sidebar(self, sidebar: tk.Frame) -> None:
        # Brand wordmark
        brand_box = tk.Frame(sidebar, bg=COLORS["sidebar_bg"], padx=18, pady=18)
        brand_box.pack(fill=tk.X)

        wordmark_row = tk.Frame(brand_box, bg=COLORS["sidebar_bg"])
        wordmark_row.pack(fill=tk.X)
        tk.Label(
            wordmark_row,
            text="FleetIQ",
            bg=COLORS["sidebar_bg"],
            fg="#FFFFFF",
            font=("Segoe UI", 17, "bold"),
        ).pack(side=tk.LEFT)
        tk.Label(
            wordmark_row,
            text="●",
            bg=COLORS["sidebar_bg"],
            fg=COLORS["sidebar_accent"],
            font=("Segoe UI", 10),
        ).pack(side=tk.LEFT, padx=(5, 0), pady=(4, 0))

        # Workspace badge (mirrors "Animalz" pill in reference)
        ws_pill = tk.Frame(
            brand_box,
            bg=COLORS["sidebar_active"],
            highlightbackground=COLORS["sidebar_border"],
            highlightthickness=1,
            pady=6,
        )
        ws_pill.pack(fill=tk.X, pady=(12, 0))
        tk.Label(
            ws_pill,
            text="Commercial Fleet",
            bg=COLORS["sidebar_active"],
            fg="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
        ).pack()

        # Interval Cycle Tracker Box (mirrors 1 - 2 - 3 - 4 setup progress widget)
        cycle_card = tk.Frame(
            sidebar,
            bg=COLORS["sidebar_deep"],
            highlightbackground=COLORS["sidebar_border"],
            highlightthickness=1,
            padx=12,
            pady=12,
        )
        cycle_card.pack(fill=tk.X, padx=14, pady=(4, 16))
        tk.Label(
            cycle_card,
            text="Service Intervals (mi)",
            bg=COLORS["sidebar_deep"],
            fg=COLORS["sidebar_text"],
            font=("Segoe UI", 9, "bold"),
        ).pack(pady=(0, 8))

        steps_row = tk.Frame(cycle_card, bg=COLORS["sidebar_deep"])
        steps_row.pack()
        interval_chips = [
            ("5k", SERVICE_OIL_AND_TIRE),
            ("47k", SERVICE_NEW_TIRES),
            ("56k", SERVICE_BRAKE_REPLACEMENT),
            ("76k", SERVICE_FLUID_FLUSHES),
        ]
        for idx, (chip_label, svc_name) in enumerate(interval_chips):
            if idx > 0:
                tk.Frame(steps_row, bg=COLORS["sidebar_border"], width=8, height=1).pack(
                    side=tk.LEFT, padx=1
                )
            box = tk.Frame(
                steps_row,
                bg=COLORS["sidebar_bg"],
                highlightbackground=COLORS["sidebar_border"],
                highlightthickness=1,
                padx=6,
                pady=4,
                cursor="hand2",
            )
            box.pack(side=tk.LEFT)
            lbl = tk.Label(
                box,
                text=chip_label,
                bg=COLORS["sidebar_bg"],
                fg=COLORS["sidebar_text"],
                font=("Segoe UI", 8, "bold"),
                cursor="hand2",
            )
            lbl.pack()
            self.step_boxes[svc_name] = (box, lbl)
            for widget in (box, lbl):
                widget.bind(
                    "<Button-1>",
                    lambda _e, s=svc_name: self._toggle_service_filter(s),
                )

        # Primary Queue Views
        self._add_sidebar_heading(sidebar, "TRIAGE VIEWS")
        self._add_nav_item(
            sidebar,
            key="view_all",
            label="All Scheduled Tasks",
            command=lambda: self._select_triage_view(actionable_only=False),
        )
        self._add_nav_item(
            sidebar,
            key="view_actionable",
            label="Actionable Only",
            command=lambda: self._select_triage_view(actionable_only=True),
        )

        tk.Frame(sidebar, bg=COLORS["sidebar_border"], height=1).pack(
            fill=tk.X, padx=16, pady=12
        )

        # Interval Filters (mirrors lower sidebar list)
        self._add_sidebar_heading(sidebar, "MAINTENANCE CYCLES")
        interval_nav = [
            ("All Services", "All Intervals"),
            (SERVICE_OIL_AND_TIRE, "Oil & Tire (5,000 mi)"),
            (SERVICE_NEW_TIRES, "New Tires (47,000 mi)"),
            (SERVICE_BRAKE_REPLACEMENT, "Brake Replace (56,000 mi)"),
            (SERVICE_FLUID_FLUSHES, "Fluid Flushes (76,000 mi)"),
        ]
        for svc_key, nav_label in interval_nav:
            self._add_nav_item(
                sidebar,
                key=f"svc::{svc_key}",
                label=nav_label,
                command=lambda s=svc_key: self._set_service_filter(s),
            )

    def _add_sidebar_heading(self, parent: tk.Frame, title: str) -> None:
        tk.Label(
            parent,
            text=title,
            bg=COLORS["sidebar_bg"],
            fg=COLORS["sidebar_muted"],
            font=("Segoe UI", 8, "bold"),
            anchor=tk.W,
            padx=18,
            pady=4,
        ).pack(fill=tk.X)

    def _add_nav_item(
        self,
        parent: tk.Frame,
        key: str,
        label: str,
        command: Callable[[], None],
    ) -> None:
        row = tk.Frame(parent, bg=COLORS["sidebar_bg"], cursor="hand2")
        row.pack(fill=tk.X)
        bar = tk.Frame(row, bg=COLORS["sidebar_bg"], width=3)
        bar.pack(side=tk.LEFT, fill=tk.Y)
        lbl = tk.Label(
            row,
            text=label,
            bg=COLORS["sidebar_bg"],
            fg=COLORS["sidebar_text"],
            font=("Segoe UI", 9),
            anchor=tk.W,
            padx=15,
            pady=7,
            cursor="hand2",
        )
        lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.nav_items[key] = (row, bar, lbl)

        for widget in (row, lbl):
            widget.bind("<Button-1>", lambda _e: command())
            widget.bind("<Enter>", lambda _e, k=key: self._hover_nav(k, True))
            widget.bind("<Leave>", lambda _e, k=key: self._hover_nav(k, False))

    def _hover_nav(self, key: str, entering: bool) -> None:
        if self._is_nav_active(key):
            return
        row, bar, lbl = self.nav_items[key]
        bg = COLORS["sidebar_hover"] if entering else COLORS["sidebar_bg"]
        row.configure(bg=bg)
        bar.configure(bg=bg)
        lbl.configure(bg=bg)

    def _is_nav_active(self, key: str) -> bool:
        if key == "view_all":
            return not self.actionable_only_var.get()
        if key == "view_actionable":
            return self.actionable_only_var.get()
        if key.startswith("svc::"):
            return self.service_filter_var.get() == key.split("::", 1)[1]
        return False

    def _sync_sidebar_highlights(self) -> None:
        for key, (row, bar, lbl) in self.nav_items.items():
            active = self._is_nav_active(key)
            bg = COLORS["sidebar_active"] if active else COLORS["sidebar_bg"]
            bar_bg = COLORS["sidebar_accent"] if active else bg
            fg = "#FFFFFF" if active else COLORS["sidebar_text"]
            font = ("Segoe UI", 9, "bold") if active else ("Segoe UI", 9)
            row.configure(bg=bg)
            bar.configure(bg=bar_bg)
            lbl.configure(bg=bg, fg=fg, font=font)

        selected_svc = self.service_filter_var.get()
        for svc_name, (box, lbl) in self.step_boxes.items():
            active = selected_svc == svc_name
            bg = COLORS["emerald"] if active else COLORS["sidebar_bg"]
            border = COLORS["sidebar_accent"] if active else COLORS["sidebar_border"]
            fg = "#FFFFFF" if active else COLORS["sidebar_text"]
            box.configure(bg=bg, highlightbackground=border)
            lbl.configure(bg=bg, fg=fg)

    def _build_workspace(self, workspace: tk.Frame) -> None:
        # 1. Top Breadcrumb Bar
        crumb_bar = tk.Frame(workspace, bg=COLORS["card_bg"], padx=24, pady=9)
        crumb_bar.pack(fill=tk.X)

        crumbs_left = tk.Frame(crumb_bar, bg=COLORS["card_bg"])
        crumbs_left.pack(side=tk.LEFT)
        tk.Label(
            crumbs_left,
            text="Home",
            bg=COLORS["card_bg"],
            fg=COLORS["btn_outline_fg"],
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT)
        tk.Label(
            crumbs_left,
            text="  ›  Preventive Maintenance  ›  Reminder Queue",
            bg=COLORS["card_bg"],
            fg=COLORS["muted"],
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT)

        tk.Label(
            crumb_bar,
            text=f"Fleet Coordinator  •  Ref Date: {date.today().isoformat()}",
            bg=COLORS["card_bg"],
            fg=COLORS["muted"],
            font=("Segoe UI", 9),
        ).pack(side=tk.RIGHT)

        tk.Frame(workspace, bg=COLORS["divider"], height=1).pack(fill=tk.X)

        # 2. Page Title & Top-Right Action Buttons (exact Recurly header pattern)
        header_bar = tk.Frame(workspace, bg=COLORS["card_bg"], padx=24, pady=15)
        header_bar.pack(fill=tk.X)

        title_left = tk.Frame(header_bar, bg=COLORS["card_bg"])
        title_left.pack(side=tk.LEFT)
        tk.Label(
            title_left,
            text="Preventive Service Queue",
            bg=COLORS["card_bg"],
            fg=COLORS["text_strong"],
            font=("Segoe UI", 17, "bold"),
        ).pack(side=tk.LEFT)
        tk.Label(
            title_left,
            text="●",
            bg=COLORS["card_bg"],
            fg=COLORS["emerald"],
            font=("Segoe UI", 11),
        ).pack(side=tk.LEFT, padx=(8, 0), pady=(3, 0))

        actions_right = tk.Frame(header_bar, bg=COLORS["card_bg"])
        actions_right.pack(side=tk.RIGHT)
        make_header_button(
            actions_right, "Service Record", self._open_vehicle_record, padx=10
        ).pack(side=tk.LEFT, padx=(0, 6))
        make_header_button(
            actions_right, "Edit Intervals", self._open_customize_intervals, padx=10
        ).pack(side=tk.LEFT, padx=(0, 6))
        make_header_button(
            actions_right, "Log Odometer", self._open_log_odometer, accent=True, padx=10
        ).pack(side=tk.LEFT, padx=(0, 6))
        make_header_button(
            actions_right, "Record Service", self._open_record_service, padx=10
        ).pack(side=tk.LEFT, padx=(0, 6))
        make_header_button(
            actions_right, "Add Vehicle", self._open_add_vehicle, padx=10
        ).pack(side=tk.LEFT, padx=(0, 6))
        make_header_button(
            actions_right, "Remove Vehicle", self._open_remove_vehicle, padx=10
        ).pack(side=tk.LEFT, padx=(0, 6))
        make_header_button(
            actions_right, "Export Batch", self._export_batch, padx=10
        ).pack(side=tk.LEFT)

        tk.Frame(workspace, bg=COLORS["card_border"], height=1).pack(fill=tk.X)

        # 3. Main 2-Column Dashboard Content
        content = tk.Frame(workspace, bg=COLORS["canvas_bg"], padx=24, pady=18)
        content.pack(fill=tk.BOTH, expand=True)

        # Left/Center Queue Card
        main_col = tk.Frame(content, bg=COLORS["canvas_bg"])
        main_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        queue_card = tk.Frame(
            main_col,
            bg=COLORS["card_bg"],
            highlightbackground=COLORS["card_border"],
            highlightthickness=1,
        )
        queue_card.pack(fill=tk.BOTH, expand=True)

        # Queue Card Header + Search + Toggle
        q_header = tk.Frame(queue_card, bg=COLORS["card_bg"], padx=16, pady=12)
        q_header.pack(fill=tk.X)

        q_title_box = tk.Frame(q_header, bg=COLORS["card_bg"])
        q_title_box.pack(side=tk.LEFT)
        tk.Label(
            q_title_box,
            text="Active Maintenance Triage",
            bg=COLORS["card_bg"],
            fg=COLORS["text_strong"],
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor=tk.W)
        tk.Label(
            q_title_box,
            textvariable=self.queue_count_var,
            bg=COLORS["card_bg"],
            fg=COLORS["muted"],
            font=("Segoe UI", 8),
        ).pack(anchor=tk.W)

        q_controls = tk.Frame(q_header, bg=COLORS["card_bg"])
        q_controls.pack(side=tk.RIGHT)

        tk.Label(
            q_controls,
            text="Search:",
            bg=COLORS["card_bg"],
            fg=COLORS["muted"],
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, padx=(0, 6))
        search_entry = ttk.Entry(q_controls, textvariable=self.search_var, width=18)
        search_entry.pack(side=tk.LEFT, padx=(0, 10))
        self.search_var.trace_add("write", lambda *_args: self.refresh_queue())

        # Compact segmented filter inside main card
        toggle_box = tk.Frame(
            q_controls,
            bg="#F1F5F9",
            highlightbackground=COLORS["card_border"],
            highlightthickness=1,
            padx=2,
            pady=2,
        )
        toggle_box.pack(side=tk.LEFT)
        self.toggle_all_btn = tk.Button(
            toggle_box,
            text="All Vehicles",
            command=lambda: self._select_triage_view(False),
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 8, "bold"),
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.toggle_all_btn.pack(side=tk.LEFT)
        self.toggle_act_btn = tk.Button(
            toggle_box,
            text="Actionable Only",
            command=lambda: self._select_triage_view(True),
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 8, "bold"),
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.toggle_act_btn.pack(side=tk.LEFT)

        tk.Frame(queue_card, bg=COLORS["divider"], height=1).pack(fill=tk.X)

        # Treeview Table
        table_wrap = tk.Frame(queue_card, bg=COLORS["card_bg"])
        table_wrap.pack(fill=tk.BOTH, expand=True)

        columns = (
            "vehicle_id",
            "vehicle_name",
            "service_type",
            "status",
            "current_odometer",
            "next_due_miles",
            "next_due_date",
            "est_days_left",
            "reason",
        )
        self.tree = ttk.Treeview(
            table_wrap,
            columns=columns,
            show="headings",
            selectmode="browse",
        )
        headings = {
            "vehicle_id": ("VEHICLE", 78, tk.W),
            "vehicle_name": ("MODEL", 172, tk.W),
            "service_type": ("SERVICE INTERVAL", 168, tk.W),
            "status": ("STATUS", 90, tk.CENTER),
            "current_odometer": ("CURRENT ODO", 90, tk.E),
            "next_due_miles": ("DUE MILES", 88, tk.E),
            "next_due_date": ("DUE DATE", 92, tk.CENTER),
            "est_days_left": ("EST. DAYS", 74, tk.E),
            "reason": ("REASON", 195, tk.W),
        }
        for col, (label, width, anchor) in headings.items():
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, minwidth=60, anchor=anchor)

        self.tree.tag_configure(
            STATUS_OVERDUE,
            background=COLORS["overdue_bg"],
            foreground=COLORS["overdue_fg"],
        )
        self.tree.tag_configure(
            STATUS_DUE_SOON,
            background=COLORS["due_soon_bg"],
            foreground=COLORS["due_soon_fg"],
        )
        self.tree.tag_configure(
            STATUS_OK,
            background=COLORS["ok_bg"],
            foreground=COLORS["ok_fg"],
        )

        yscroll = ttk.Scrollbar(table_wrap, orient=tk.VERTICAL, command=self.tree.yview)
        xscroll = ttk.Scrollbar(table_wrap, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)

        self.tree.grid(row=0, column=0, sticky=tk.NSEW)
        yscroll.grid(row=0, column=1, sticky=tk.NS)
        xscroll.grid(row=1, column=0, sticky=tk.EW)
        table_wrap.rowconfigure(0, weight=1)
        table_wrap.columnconfigure(0, weight=1)

        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update_selected_detail())
        self.tree.bind("<Double-1>", lambda _e: self._open_vehicle_record())

        # Right Context & Summary Column (exact Recurly right sidebar pattern)
        right_col = tk.Frame(content, bg=COLORS["canvas_bg"], width=288)
        right_col.pack(side=tk.RIGHT, fill=tk.Y, padx=(18, 0))
        right_col.pack_propagate(False)

        # Emerald Callout Card (homage to screenshot's emerald green card)
        callout = tk.Frame(right_col, bg=COLORS["emerald"], padx=16, pady=14)
        callout.pack(fill=tk.X, pady=(0, 14))
        tk.Label(
            callout,
            text="Preventive Triage Active",
            bg=COLORS["emerald"],
            fg="#FFFFFF",
            font=("Segoe UI", 10, "bold"),
            anchor=tk.W,
        ).pack(fill=tk.X)
        tk.Label(
            callout,
            textvariable=self.callout_body_var,
            bg=COLORS["emerald"],
            fg="#ECFDF5",
            font=("Segoe UI", 9),
            justify=tk.LEFT,
            wraplength=252,
            anchor=tk.W,
        ).pack(fill=tk.X, pady=(6, 12))

        callout_btns = tk.Frame(callout, bg=COLORS["emerald"])
        callout_btns.pack(fill=tk.X)
        view_act_link = tk.Label(
            callout_btns,
            text="Filter Actionable",
            bg=COLORS["emerald"],
            fg="#D1FAE5",
            font=("Segoe UI", 9, "underline"),
            cursor="hand2",
        )
        view_act_link.pack(side=tk.LEFT)
        view_act_link.bind("<Button-1>", lambda _e: self._select_triage_view(True))

        export_cta = tk.Button(
            callout_btns,
            text="Export Batch",
            command=self._export_batch,
            bg=COLORS["emerald_btn"],
            fg="#FFFFFF",
            activebackground=COLORS["emerald_btn_hover"],
            activeforeground="#FFFFFF",
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=5,
            cursor="hand2",
        )
        export_cta.pack(side=tk.RIGHT)
        export_cta.bind("<Enter>", lambda _e: export_cta.configure(bg=COLORS["emerald_btn_hover"]))
        export_cta.bind("<Leave>", lambda _e: export_cta.configure(bg=COLORS["emerald_btn"]))

        # White Summary & Vehicle Inspector Card (mirrors "Dunning Process" box)
        info_card = tk.Frame(
            right_col,
            bg=COLORS["card_bg"],
            highlightbackground=COLORS["card_border"],
            highlightthickness=1,
            padx=16,
            pady=14,
        )
        info_card.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            info_card,
            text="Fleet Triage Summary",
            bg=COLORS["card_bg"],
            fg=COLORS["text_strong"],
            font=("Segoe UI", 10, "bold"),
            anchor=tk.W,
        ).pack(fill=tk.X, pady=(0, 8))

        kpi_rows = [
            ("Fleet Vehicles", "total", COLORS["text_strong"]),
            ("Overdue Tasks", "overdue", "#DC2626"),
            ("Due Soon Tasks", "due_soon", "#D97706"),
            ("Within Interval (OK)", "ok", "#059669"),
        ]
        for label_text, key, val_color in kpi_rows:
            r = tk.Frame(info_card, bg=COLORS["card_bg"], pady=3)
            r.pack(fill=tk.X)
            tk.Label(
                r,
                text=label_text,
                bg=COLORS["card_bg"],
                fg=COLORS["muted"],
                font=("Segoe UI", 9),
            ).pack(side=tk.LEFT)
            tk.Label(
                r,
                textvariable=self.kpi_vars[key],
                bg=COLORS["card_bg"],
                fg=val_color,
                font=("Segoe UI", 9, "bold"),
            ).pack(side=tk.RIGHT)

        tk.Frame(info_card, bg=COLORS["divider"], height=1).pack(fill=tk.X, pady=12)

        tk.Label(
            info_card,
            text="Selected Schedule Details",
            bg=COLORS["card_bg"],
            fg=COLORS["text_strong"],
            font=("Segoe UI", 10, "bold"),
            anchor=tk.W,
        ).pack(fill=tk.X, pady=(0, 6))

        tk.Label(
            info_card,
            textvariable=self.inspector_title_var,
            bg=COLORS["card_bg"],
            fg=COLORS["btn_outline_fg"],
            font=("Segoe UI", 9, "bold"),
            justify=tk.LEFT,
            wraplength=252,
            anchor=tk.W,
        ).pack(fill=tk.X)

        tk.Label(
            info_card,
            textvariable=self.inspector_meta_var,
            bg=COLORS["card_bg"],
            fg=COLORS["text"],
            font=("Segoe UI", 9),
            justify=tk.LEFT,
            wraplength=252,
            anchor=tk.W,
        ).pack(fill=tk.X, pady=(6, 6))

        tk.Label(
            info_card,
            textvariable=self.inspector_note_var,
            bg=COLORS["card_bg"],
            fg=COLORS["muted"],
            font=("Segoe UI", 8),
            justify=tk.LEFT,
            wraplength=252,
            anchor=tk.W,
        ).pack(fill=tk.X)

        make_header_button(
            info_card,
            "View Complete Service Record",
            self._open_vehicle_record,
            accent=True,
            padx=10,
            pady=5,
        ).pack(fill=tk.X, pady=(12, 6))

        make_header_button(
            info_card,
            "Customize Vehicle Intervals",
            self._open_customize_intervals,
            padx=10,
            pady=5,
        ).pack(fill=tk.X, pady=(0, 6))

        make_header_button(
            info_card,
            "+ Add Service to Vehicle",
            self._open_add_service_schedule,
            padx=10,
            pady=5,
        ).pack(fill=tk.X, pady=(0, 6))

        make_header_button(
            info_card,
            "Export Vehicle Service Record",
            self._export_selected_vehicle_record,
            padx=10,
            pady=5,
        ).pack(fill=tk.X)

        # Subtle bottom status bar
        status_strip = tk.Frame(workspace, bg=COLORS["canvas_bg"], padx=24, pady=6)
        status_strip.pack(fill=tk.X)
        tk.Label(
            status_strip,
            textvariable=self.status_var,
            bg=COLORS["canvas_bg"],
            fg=COLORS["muted"],
            font=("Segoe UI", 8),
            anchor=tk.W,
        ).pack(fill=tk.X)

        self._sync_toggle_buttons()
        self._sync_sidebar_highlights()

    def _select_triage_view(self, actionable_only: bool) -> None:
        self.actionable_only_var.set(actionable_only)
        self._sync_toggle_buttons()
        self._sync_sidebar_highlights()
        self.refresh_queue()

    def _set_service_filter(self, service_name: str) -> None:
        self.service_filter_var.set(service_name)
        self._sync_sidebar_highlights()
        self.refresh_queue()

    def _toggle_service_filter(self, service_name: str) -> None:
        if self.service_filter_var.get() == service_name:
            self._set_service_filter("All Services")
        else:
            self._set_service_filter(service_name)

    def _sync_toggle_buttons(self) -> None:
        if self.actionable_only_var.get():
            self.toggle_all_btn.configure(bg="#F1F5F9", fg=COLORS["muted"])
            self.toggle_act_btn.configure(bg=COLORS["emerald"], fg="#FFFFFF")
        else:
            self.toggle_all_btn.configure(bg=COLORS["emerald"], fg="#FFFFFF")
            self.toggle_act_btn.configure(bg="#F1F5F9", fg=COLORS["muted"])

    def _load_data(self) -> None:
        self.vehicles, v_warnings = storage.load_vehicles(self.vehicles_path, auto_recover=True)
        self.history, h_warnings = storage.load_service_history(self.history_path, auto_recover=True)
        self.odometer_history, o_warnings = storage.load_odometer_history(
            self.odometer_path, auto_recover=True
        )
        all_warnings = v_warnings + h_warnings + o_warnings
        if all_warnings:
            self.set_status(f"Loaded with {len(all_warnings)} notice(s): {all_warnings[0]}")
            messagebox.showwarning(
                "Data Load Notices",
                "\n".join(all_warnings[:8]),
                parent=self,
            )
        else:
            vehicle_count = len({v.vehicle_id for v in self.vehicles})
            self.set_status(
                f"Loaded {vehicle_count} vehicles ({len(self.vehicles)} schedules), "
                f"{len(self.history)} service logs, and {len(self.odometer_history)} daily mileage entries."
            )

    def set_status(self, message: str) -> None:
        self.status_var.set(message)

    @staticmethod
    def _row_iid(vehicle_id: str, service_type: str) -> str:
        return f"{vehicle_id}::{service_type}"

    @staticmethod
    def _parse_row_iid(iid: str) -> tuple[str | None, str | None]:
        if "::" not in iid:
            return iid, None
        vid, stype = iid.split("::", 1)
        return vid, stype

    def _selected_row(self) -> tuple[str | None, str | None]:
        selection = self.tree.selection()
        if not selection:
            return None, None
        return self._parse_row_iid(selection[0])

    def _selected_vehicle_id(self) -> str | None:
        vid, _ = self._selected_row()
        return vid

    def refresh_queue(
        self,
        select_vehicle_id: str | None = None,
        select_service_type: str | None = None,
    ) -> None:
        sel_vid, sel_stype = self._selected_row()
        target_vid = select_vehicle_id or sel_vid
        target_stype = select_service_type or sel_stype
        target_iid = (
            self._row_iid(target_vid, target_stype)
            if target_vid and target_stype
            else None
        )
        ref_date = date.today()

        self.all_queue_items = build_reminder_queue(
            self.vehicles,
            self.history,
            reference_date=ref_date,
            actionable_only=False,
            odometer_entries=self.odometer_history,
        )
        summary = summarize_queue(self.all_queue_items)
        self.kpi_vars["total"].set(f"{summary['vehicles']} ({summary['total']} tasks)")
        for key in ("overdue", "due_soon", "ok"):
            self.kpi_vars[key].set(str(summary[key]))

        self.callout_body_var.set(
            f"{summary['overdue']} overdue and {summary['due_soon']} due-soon tasks "
            f"need maintenance attention across your {summary['vehicles']}-vehicle fleet."
        )

        selected_service = self.service_filter_var.get()
        query = self.search_var.get().strip().lower()

        items = list(self.all_queue_items)
        if selected_service and selected_service != "All Services":
            items = [item for item in items if item.vehicle.service_type == selected_service]
        if self.actionable_only_var.get():
            items = [item for item in items if item.status in (STATUS_OVERDUE, STATUS_DUE_SOON)]
        if query:
            items = [
                item
                for item in items
                if query in item.vehicle.vehicle_id.lower()
                or query in item.vehicle.vehicle_name.lower()
                or query in item.vehicle.vehicle_type.lower()
                or query in item.vehicle.service_type.lower()
                or query in item.reason.lower()
            ]
        self.visible_items = items
        self.queue_count_var.set(
            f"Showing {len(self.visible_items)} of {summary['total']} service schedules"
        )

        self.tree.delete(*self.tree.get_children())
        for item in self.visible_items:
            v = item.vehicle
            est_days_label = f"{item.est_days_left:.1f} d"
            self.tree.insert(
                "",
                tk.END,
                iid=self._row_iid(v.vehicle_id, v.service_type),
                values=(
                    v.vehicle_id,
                    f"{v.vehicle_name}",
                    v.service_type,
                    item.status,
                    f"{v.current_odometer:,}",
                    f"{v.next_due_miles:,}",
                    v.next_due_date.isoformat(),
                    est_days_label,
                    item.reason,
                ),
                tags=(item.status,),
            )

        if target_iid and self.tree.exists(target_iid):
            self.tree.selection_set(target_iid)
            self.tree.see(target_iid)
        elif target_vid:
            matching_iid = next(
                (
                    self._row_iid(item.vehicle.vehicle_id, item.vehicle.service_type)
                    for item in self.visible_items
                    if item.vehicle.vehicle_id == target_vid
                ),
                None,
            )
            if matching_iid and self.tree.exists(matching_iid):
                self.tree.selection_set(matching_iid)
                self.tree.see(matching_iid)
        elif self.visible_items:
            first = self.visible_items[0].vehicle
            self.tree.selection_set(self._row_iid(first.vehicle_id, first.service_type))

        self._update_selected_detail()

    def _update_selected_detail(self) -> None:
        vid, stype = self._selected_row()
        if not vid:
            self.inspector_title_var.set("Select a schedule row to inspect")
            self.inspector_meta_var.set("")
            self.inspector_note_var.set("")
            return
        match = next(
            (
                item
                for item in self.all_queue_items
                if item.vehicle.vehicle_id == vid
                and (stype is None or item.vehicle.service_type == stype)
            ),
            None,
        )
        if not match:
            return
        v = match.vehicle
        matching_logs = sorted(
            (r for r in self.history if r.vehicle_id.strip().upper() == v.vehicle_id),
            key=lambda r: (r.service_date, r.service_odometer),
        )
        matching_odo = [
            e for e in self.odometer_history if e.vehicle_id.strip().upper() == v.vehicle_id
        ]
        last_note = (
            matching_logs[-1].notes
            if matching_logs and matching_logs[-1].notes
            else "No technician notes recorded."
        )
        source_labels = {
            "daily_entries": f"from {len(matching_odo)} daily entries",
            "service_history": f"from {len(matching_logs)} service logs",
            "combined": "from daily + service logs",
            "fallback": "45.0 fallback (<2 entries)",
        }
        rate_note = f"{match.avg_daily_miles:.1f} mi/day ({source_labels.get(match.rate_source, match.rate_source)})"
        self.inspector_title_var.set(f"{v.vehicle_id} — {v.vehicle_name} ({v.vehicle_type})")
        self.inspector_meta_var.set(
            f"Service: {v.service_type}\n"
            f"Cycle: Every {v.interval_miles:,} mi / {v.interval_days} days\n"
            f"Last Service: {v.last_service_date.isoformat()} @ {v.last_service_odometer:,} mi\n"
            f"Burn Rate: {rate_note}"
        )
        self.inspector_note_var.set(f"Latest Note: {last_note}")

    def _open_vehicle_record(self) -> None:
        if not self.vehicles:
            messagebox.showinfo("No Vehicles", "Add a vehicle to view its service record.", parent=self)
            return
        VehicleServiceRecordDialog(self, preselected_id=self._selected_vehicle_id())

    def _export_selected_vehicle_record(self) -> None:
        vid = self._selected_vehicle_id()
        if not vid:
            messagebox.showinfo("No Vehicle Selected", "Select a vehicle row to export its service record.", parent=self)
            return
        try:
            summary = get_vehicle_service_record(
                self.vehicles,
                self.history,
                vid,
                reference_date=date.today(),
                odometer_entries=self.odometer_history,
            )
            csv_path, txt_path = storage.export_vehicle_record_batch(
                summary,
                export_dir=self.exports_dir,
                export_date=date.today(),
            )
        except (FleetValidationError, OSError) as exc:
            messagebox.showerror("Export Error", f"Failed to export vehicle service record: {exc}", parent=self)
            return

        self.set_status(f"Exported service record for {vid} to {csv_path.name} & {txt_path.name}.")
        messagebox.showinfo(
            "Vehicle Record Exported",
            f"Saved complete service record for {vid}:\n\n"
            f"1. Spreadsheet CSV:\n{csv_path}\n\n"
            f"2. Formatted TXT Dossier:\n{txt_path}",
            parent=self,
        )

    def _open_customize_intervals(self) -> None:
        if not self.vehicles:
            messagebox.showinfo("No Vehicles", "Add a vehicle before customizing intervals.", parent=self)
            return
        CustomizeIntervalsDialog(self, self.vehicles, preselected_id=self._selected_vehicle_id())

    def _open_add_service_schedule(self) -> None:
        if not self.vehicles:
            messagebox.showinfo("No Vehicles", "Add a vehicle before adding a service schedule.", parent=self)
            return
        AddServiceScheduleDialog(self, self.vehicles, preselected_id=self._selected_vehicle_id())

    def _open_log_odometer(self) -> None:
        if not self.vehicles:
            messagebox.showinfo("No Vehicles", "Add a vehicle before logging odometer readings.", parent=self)
            return
        LogOdometerDialog(self, self.vehicles, preselected_id=self._selected_vehicle_id())

    def _open_record_service(self) -> None:
        if not self.vehicles:
            messagebox.showinfo("No Vehicles", "Add a vehicle before recording a service.", parent=self)
            return
        vid, stype = self._selected_row()
        RecordServiceDialog(
            self,
            self.vehicles,
            preselected_id=vid,
            preselected_service=stype,
        )

    def _open_add_vehicle(self) -> None:
        AddVehicleDialog(self)

    def _open_remove_vehicle(self) -> None:
        if not self.vehicles:
            messagebox.showinfo("No Vehicles", "There are no vehicles in the fleet to remove.", parent=self)
            return
        RemoveVehicleDialog(self, self.vehicles, preselected_id=self._selected_vehicle_id())

    def _export_batch(self) -> None:
        try:
            csv_path, txt_path = storage.export_reminder_batch(
                self.all_queue_items,
                export_dir=self.exports_dir,
                export_date=date.today(),
            )
        except OSError as exc:
            messagebox.showerror("Export Error", f"Failed to export reminder batch: {exc}", parent=self)
            return

        self.set_status(f"Exported batch to {csv_path.name} and {txt_path.name}.")
        messagebox.showinfo(
            "Batch Export Complete",
            "Saved reminder batch files:\n\n"
            f"1. Queue CSV:\n{csv_path}\n\n"
            f"2. Dispatch Notices:\n{txt_path}",
            parent=self,
        )


def main() -> None:
    """Launch the Preventive Service & Mileage Reminder Queue desktop application."""
    app = ReminderQueueApp()
    app.mainloop()


if __name__ == "__main__":
    main()
