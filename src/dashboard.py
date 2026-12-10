from __future__ import annotations

import os
import queue
import sys
import threading
from tkinter import filedialog, ttk
from typing import Callable

try:
    import customtkinter as ctk
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "Не установлен customtkinter. Установите зависимости: "
        "pip install -r requirements.txt"
    ) from exc

import pandas as pd

# Разрешаем запуск файла напрямую (`python src/dashboard.py`) для отладки UI.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

try:
    from src.models import FinalStatus, LogLevel, REPORT_COLUMNS, ServiceStatus
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "Не найден модуль src.models. Убедитесь, что Участник 6 уже создал "
        "src/models.py, и запускайте приложение из корня проекта."
    ) from exc


#  Палитра и константы 

COLOR_BG = "#0f172a"
COLOR_PANEL = "#1e293b"
COLOR_PANEL_2 = "#111827"
COLOR_TEXT = "#e2e8f0"
COLOR_MUTED = "#94a3b8"
COLOR_ACCENT = "#3b82f6"
COLOR_ACCENT_HOVER = "#2563eb"

STATUS_COLORS: dict[str, str] = {
    "SUCCESS": "#34d399",   # зелёный
    "WARNING": "#f59e0b",   # оранжевый
    "FAILED":  "#f87171",   # красный
    "RUNNING": "#facc15",   # жёлтый
}

STATUS_LABELS: dict[str, str] = {
    "SUCCESS": "Успешно",
    "WARNING": "С предупреждениями",
    "FAILED":  "Ошибка",
    "RUNNING": "В работе",
}

LOG_LEVEL_COLORS: dict[str, str] = {
    "INFO":  COLOR_TEXT,
    "WARN":  "#f59e0b",
    "ERROR": "#f87171",
}

LOG_FILTERS = ("Все", "WARN + ERROR", "Только ERROR")

# main.py кладёт в fault_callbacks сценарии + спец-ключ "__reset__".
RESET_FAULT_KEY = "__reset__"


class OrchestratorUI(ctk.CTk):
    """Главное окно оркестратора."""

    POLL_INTERVAL_MS = 50

    #  Инициализация 

    def __init__(
        self,
        run_all_callback: Callable[[], None],
        service_callbacks: dict[str, Callable[[], None]],
        history_provider: Callable[[], pd.DataFrame],
        fault_callbacks: dict[str, Callable[[], str]] | None = None,
    ) -> None:
        super().__init__()

        self._run_all_callback = run_all_callback
        self._service_callbacks = dict(service_callbacks)
        self._history_provider = history_provider
        self._fault_callbacks = dict(fault_callbacks or {})

        self._events: "queue.Queue[tuple]" = queue.Queue()
        self._log_records: list[tuple[LogLevel, str]] = []
        self._log_filter: str = LOG_FILTERS[0]
        self._last_report: pd.DataFrame | None = None
        self._run_buttons: list[ctk.CTkButton] = []
        self._service_status_rows: dict[str, dict[str, ctk.CTkLabel]] = {}
        self._closing = False

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(self.POLL_INTERVAL_MS, self._poll_events)

    #  UI 

    def _build_ui(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Orchestrator-ITMM")
        self.geometry("1180x840")
        self.minsize(1080, 720)
        self.configure(fg_color=COLOR_BG)

        # Заголовок + Process ID
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(18, 6))
        ctk.CTkLabel(
            header,
            text="Orchestrator-ITMM",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(side="left")
        self._pid_label = ctk.CTkLabel(
            header,
            text="Process ID: —",
            font=ctk.CTkFont(size=14),
            text_color=COLOR_MUTED,
        )
        self._pid_label.pack(side="right")

        self._build_launch_panel()
        self._build_pipeline_status()
        self._build_services_table()
        self._configure_treeview_style()
        self._build_tabs()

    def _build_launch_panel(self) -> None:
        launch = ctk.CTkFrame(self, fg_color=COLOR_PANEL, corner_radius=14)
        launch.pack(fill="x", padx=20, pady=8)

        buttons_row = ctk.CTkFrame(launch, fg_color="transparent")
        buttons_row.pack(fill="x", padx=16, pady=(14, 6))

        btn_all = ctk.CTkButton(
            buttons_row,
            text="▶  Запустить всё",
            height=40, width=200,
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self._on_run_all_click,
        )
        btn_all.pack(side="left", padx=(0, 10))
        self._run_buttons.append(btn_all)

        for service_name in self._service_callbacks:
            btn = ctk.CTkButton(
                buttons_row,
                text=f"▶  Только {service_name}",
                height=40, width=200,
                fg_color="#334155", hover_color="#475569",
                command=self._make_service_runner(service_name),
            )
            btn.pack(side="left", padx=(0, 10))
            self._run_buttons.append(btn)

        if self._fault_callbacks:
            self._build_fault_panel(launch)

    def _build_fault_panel(self, parent) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(0, 14))

        ctk.CTkLabel(
            row, text="Симуляция сбоя:", text_color=COLOR_MUTED,
        ).pack(side="left", padx=(0, 8))

        scenario_keys = [k for k in self._fault_callbacks if k != RESET_FAULT_KEY]
        self._fault_var = ctk.StringVar(value=scenario_keys[0] if scenario_keys else "—")
        self._fault_menu = ctk.CTkOptionMenu(
            row,
            values=scenario_keys or ["—"],
            variable=self._fault_var,
            width=280,
            fg_color="#334155", button_color="#475569",
        )
        self._fault_menu.pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            row, text="Применить", width=120,
            fg_color="#b45309", hover_color="#92400e",
            command=self._on_apply_fault_click,
        ).pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            row, text="Сбросить данные", width=150,
            fg_color="#475569", hover_color="#334155",
            command=self._on_reset_fault_click,
        ).pack(side="left")

    def _build_pipeline_status(self) -> None:
        box = ctk.CTkFrame(self, fg_color=COLOR_PANEL, corner_radius=14)
        box.pack(fill="x", padx=20, pady=8)
        self._pipeline_status_label = ctk.CTkLabel(
            box,
            text="●  Ожидание запуска",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=COLOR_MUTED,
            anchor="w",
        )
        self._pipeline_status_label.pack(fill="x", padx=16, pady=12)

    def _build_services_table(self) -> None:
        box = ctk.CTkFrame(self, fg_color=COLOR_PANEL, corner_radius=14)
        box.pack(fill="x", padx=20, pady=8)

        ctk.CTkLabel(
            box, text="Статус сервисов",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=COLOR_TEXT, anchor="w",
        ).pack(fill="x", padx=16, pady=(12, 4))

        head = ctk.CTkFrame(box, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(0, 2))
        self._make_services_cell(head, "Сервис", width=150, bold=True)
        self._make_services_cell(head, "Статус", width=170, bold=True)
        self._make_services_cell(head, "Таблиц", width=90, bold=True)
        self._make_services_cell(head, "Отбраковано", width=120, bold=True)
        self._make_services_cell(head, "Время (с)", bold=True, expand=True)

        for service_name in self._service_callbacks:
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=2)
            cells: dict[str, ctk.CTkLabel] = {}
            cells["name"]     = self._make_services_cell(row, service_name, width=150)
            cells["status"]   = self._make_services_cell(
                row, "● —", width=170, color=COLOR_MUTED
            )
            cells["tables"]   = self._make_services_cell(row, "—", width=90)
            cells["rejected"] = self._make_services_cell(row, "—", width=120)
            cells["duration"] = self._make_services_cell(row, "—", expand=True)
            self._service_status_rows[service_name] = cells

        ctk.CTkFrame(box, fg_color="transparent", height=8).pack()

    def _make_services_cell(
        self,
        parent,
        text: str,
        *,
        bold: bool = False,
        expand: bool = False,
        width: int = 0,
        color: str | None = None,
    ) -> ctk.CTkLabel:
        label = ctk.CTkLabel(
            parent,
            text=text,
            text_color=color or COLOR_TEXT,
            anchor="w",
            width=width or 0,
            font=ctk.CTkFont(size=13, weight="bold" if bold else "normal"),
        )
        if expand:
            label.pack(side="left", padx=4, fill="x", expand=True)
        else:
            label.pack(side="left", padx=4)
        return label

    def _configure_treeview_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Treeview",
            background=COLOR_PANEL_2,
            fieldbackground=COLOR_PANEL_2,
            foreground=COLOR_TEXT,
            rowheight=26,
            borderwidth=0,
        )
        style.configure(
            "Treeview.Heading",
            background=COLOR_PANEL,
            foreground=COLOR_TEXT,
            relief="flat",
        )
        style.map("Treeview", background=[("selected", "#1d4ed8")])

    def _build_tabs(self) -> None:
        self._tabs = ctk.CTkTabview(self, fg_color=COLOR_PANEL, corner_radius=14)
        self._tabs.pack(fill="both", expand=True, padx=20, pady=(8, 18))
        self._tabs.add("Выполнение")
        self._tabs.add("История запусков")

        self._build_execution_tab(self._tabs.tab("Выполнение"))
        self._build_history_tab(self._tabs.tab("История запусков"))

    def _build_execution_tab(self, tab) -> None:
        # Фильтр логов
        filter_row = ctk.CTkFrame(tab, fg_color="transparent")
        filter_row.pack(fill="x", padx=12, pady=(12, 4))
        ctk.CTkLabel(
            filter_row, text="Фильтр логов:", text_color=COLOR_MUTED,
        ).pack(side="left", padx=(0, 8))
        self._filter_var = ctk.StringVar(value=LOG_FILTERS[0])
        for level in LOG_FILTERS:
            ctk.CTkRadioButton(
                filter_row,
                text=level,
                variable=self._filter_var,
                value=level,
                command=self._apply_log_filter,
                text_color=COLOR_TEXT,
            ).pack(side="left", padx=8)

        # Лог
        self._log_box = ctk.CTkTextbox(
            tab, fg_color=COLOR_PANEL_2, text_color=COLOR_TEXT, corner_radius=10,
        )
        self._log_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._log_box.configure(state="disabled")
        for level, color in LOG_LEVEL_COLORS.items():
            self._log_box._textbox.tag_config(level, foreground=color)

        # Отчёт
        report_box = ctk.CTkFrame(tab, fg_color=COLOR_PANEL_2, corner_radius=10)
        report_box.pack(fill="x", padx=12, pady=(0, 12))

        header_row = ctk.CTkFrame(report_box, fg_color="transparent")
        header_row.pack(fill="x", padx=12, pady=(10, 6))
        ctk.CTkLabel(
            header_row,
            text="Итоговый отчёт",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(side="left")
        ctk.CTkButton(
            header_row,
            text="💾  Сохранить отчёт",
            width=160, height=32,
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self._on_save_report_click,
        ).pack(side="right")

        self._report_tree = self._create_treeview(
            report_box,
            columns=REPORT_COLUMNS,
            titles={"Метрика": "Метрика", "Значение": "Значение", "Ед. изм.": "Ед. изм."},
            widths={"Метрика": 520, "Значение": 180, "Ед. изм.": 120},
            height=6,
        )
        self._report_tree.tag_configure("rejected", foreground="#f59e0b")

    def _build_history_tab(self, tab) -> None:
        header = ctk.CTkFrame(tab, fg_color="transparent")
        header.pack(fill="x", padx=12, pady=(12, 6))
        ctk.CTkLabel(
            header,
            text="История запусков",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=COLOR_TEXT,
        ).pack(side="left")
        ctk.CTkButton(
            header,
            text="⟳  Обновить",
            width=120, height=32,
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self._on_refresh_history_click,
        ).pack(side="right")

        cols = (
            "process_id", "mode", "status", "started_at",
            "duration_sec", "total_rejected_rows", "error_message",
        )
        titles = {
            "process_id": "Process ID",
            "mode": "Режим",
            "status": "Статус",
            "started_at": "Начало",
            "duration_sec": "Длит., с",
            "total_rejected_rows": "Отбраковано",
            "error_message": "Ошибка",
        }
        widths = {
            "process_id": 200, "mode": 100, "status": 110, "started_at": 160,
            "duration_sec": 90, "total_rejected_rows": 120, "error_message": 240,
        }
        self._history_tree = self._create_treeview(
            tab, columns=cols, titles=titles, widths=widths, height=18,
        )
        for status, color in STATUS_COLORS.items():
            self._history_tree.tag_configure(status, foreground=color)

    def _create_treeview(
        self,
        parent,
        columns: tuple[str, ...],
        titles: dict[str, str] | None = None,
        widths: dict[str, int] | None = None,
        height: int = 8,
    ) -> ttk.Treeview:
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        tree = ttk.Treeview(frame, columns=columns, show="headings", height=height)
        titles = titles or {}
        widths = widths or {}
        for col in columns:
            tree.heading(col, text=titles.get(col, col))
            tree.column(col, width=widths.get(col, 140), anchor="w")

        vsb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        return tree

    #  Обработчики кнопок 

    def _on_run_all_click(self) -> None:
        self._set_running(True)
        self._set_pipeline_running()
        try:
            self._run_all_callback()
        except Exception as exc:
            self.append_log(f"Ошибка вызова запуска: {exc}", "ERROR")
            self._set_running(False)

    def _make_service_runner(self, service_name: str) -> Callable[[], None]:
        def runner() -> None:
            self._set_running(True)
            self._set_pipeline_running()
            try:
                self._service_callbacks[service_name]()
            except Exception as exc:
                self.append_log(
                    f"Ошибка вызова {service_name}: {exc}", "ERROR",
                )
                self._set_running(False)
        return runner

    def _on_apply_fault_click(self) -> None:
        scenario = self._fault_var.get()
        callback = self._fault_callbacks.get(scenario)
        if callback is None:
            self.append_log(f"Сценарий «{scenario}» не поддерживается", "WARN")
            return
        self.append_log(f"Применение сценария сбоя: {scenario}…", "INFO")
        threading.Thread(
            target=self._run_fault_async,
            args=(scenario, callback),
            daemon=True,
        ).start()

    def _on_reset_fault_click(self) -> None:
        callback = self._fault_callbacks.get(RESET_FAULT_KEY)
        if callback is None:
            self.append_log(
                "Коллбэк сброса данных не передан (fault_callbacks['__reset__'])",
                "WARN",
            )
            return
        self.append_log("Сброс данных к эталону…", "INFO")
        threading.Thread(
            target=self._run_fault_async,
            args=(RESET_FAULT_KEY, callback),
            daemon=True,
        ).start()

    def _run_fault_async(
        self, name: str, callback: Callable[[], str],
    ) -> None:
        try:
            result = callback()
            self.append_log(f"Сбой «{name}»: {result}", "WARN")
        except Exception as exc:
            self.append_log(f"Не удалось применить «{name}»: {exc}", "ERROR")

    def _on_refresh_history_click(self) -> None:
        self.refresh_history()

    def _on_save_report_click(self) -> None:
        if self._last_report is None or self._last_report.empty:
            self.append_log("Нет отчёта для сохранения", "WARN")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV-файл", "*.csv")],
            initialfile="report.csv",
            title="Сохранить итоговый отчёт",
        )
        if not path:
            return
        try:
            self._last_report.to_csv(path, index=False, encoding="utf-8-sig")
            self.append_log(f"Отчёт сохранён: {path}", "INFO")
        except Exception as exc:
            self.append_log(f"Не удалось сохранить отчёт: {exc}", "ERROR")

    def _apply_log_filter(self) -> None:
        self._log_filter = self._filter_var.get()
        self._log_box.configure(state="normal")
        self._log_box._textbox.delete("1.0", "end")
        for level, message in self._log_records:
            if self._is_log_visible(level):
                self._log_box._textbox.insert(
                    "end", f"[{level}] {message}\n", level,
                )
        self._log_box._textbox.see("end")
        self._log_box.configure(state="disabled")

    #  Публичное thread-safe API для main.py 

    def set_process_id(self, process_id: str) -> None:
        self._events.put(("set_process_id", process_id))

    def append_log(self, message: str, level: LogLevel = "INFO") -> None:
        self._events.put(("append_log", message, level))

    def update_service_status(
        self,
        service_name: str,
        status: ServiceStatus,
        tables: int = 0,
        rejected: int = 0,
        duration: float = 0.0,
    ) -> None:
        self._events.put(
            ("update_service_status", service_name, status, tables, rejected, duration)
        )

    def show_result_table(self, df: pd.DataFrame) -> None:
        self._events.put(("show_result_table", df))

    def set_pipeline_status(
        self, status: FinalStatus, message: str | None = None,
    ) -> None:
        self._events.put(("set_pipeline_status", status, message))

    def refresh_history(self) -> None:
        self._events.put(("refresh_history",))

    #  Очередь событий 

    def _poll_events(self) -> None:
        if self._closing:
            return
        try:
            while True:
                self._dispatch_event(self._events.get_nowait())
        except queue.Empty:
            pass
        except Exception:
            pass
        try:
            self.after(self.POLL_INTERVAL_MS, self._poll_events)
        except Exception:
            pass

    def _dispatch_event(self, event: tuple) -> None:
        kind = event[0]
        if kind == "set_process_id":
            self._handle_set_process_id(event[1])
        elif kind == "append_log":
            self._handle_append_log(event[1], event[2])
        elif kind == "update_service_status":
            self._handle_update_service_status(*event[1:])
        elif kind == "show_result_table":
            self._handle_show_result_table(event[1])
        elif kind == "set_pipeline_status":
            self._handle_set_pipeline_status(event[1], event[2])
        elif kind == "refresh_history":
            self._handle_refresh_history()

    #  Обработчики событий 

    def _handle_set_process_id(self, process_id: str) -> None:
        self._pid_label.configure(text=f"Process ID: {process_id}")

    def _handle_append_log(self, message: str, level: LogLevel) -> None:
        self._log_records.append((level, message))
        if not self._is_log_visible(level):
            return
        self._log_box.configure(state="normal")
        self._log_box._textbox.insert("end", f"[{level}] {message}\n", level)
        self._log_box._textbox.see("end")
        self._log_box.configure(state="disabled")

    def _is_log_visible(self, level: LogLevel) -> bool:
        if self._log_filter == "Все":
            return True
        if self._log_filter == "WARN + ERROR":
            return level in ("WARN", "ERROR")
        if self._log_filter == "Только ERROR":
            return level == "ERROR"
        return True

    def _handle_update_service_status(
        self,
        service_name: str,
        status: ServiceStatus,
        tables: int,
        rejected: int,
        duration: float,
    ) -> None:
        cells = self._service_status_rows.get(service_name)
        if cells is None:
            return
        color = STATUS_COLORS.get(status, COLOR_MUTED)
        cells["status"].configure(
            text=f"● {STATUS_LABELS.get(status, status)}",
            text_color=color,
        )
        if status == "RUNNING":
            cells["tables"].configure(text="—")
            cells["rejected"].configure(text="—")
            cells["duration"].configure(text="—")
        else:
            cells["tables"].configure(text=str(tables))
            cells["rejected"].configure(text=str(rejected))
            cells["duration"].configure(text=f"{duration:.2f}")

    def _handle_show_result_table(self, df: pd.DataFrame | None) -> None:
        self._last_report = df.copy() if df is not None else None
        tree = self._report_tree
        for item in tree.get_children():
            tree.delete(item)
        if df is None or df.empty:
            return
        for _, row in df.iterrows():
            values = [self._safe_str(row.get(col, "")) for col in REPORT_COLUMNS]
            tags: tuple[str, ...] = ()
            metric = self._safe_str(row.get("Метрика", ""))
            try:
                val = float(row.get("Значение", 0))
            except (TypeError, ValueError):
                val = 0.0
            if "Отбраковано" in metric and val > 0:
                tags = ("rejected",)
            tree.insert("", "end", values=values, tags=tags)

    def _handle_set_pipeline_status(
        self, status: FinalStatus, message: str | None,
    ) -> None:
        color = STATUS_COLORS.get(status, COLOR_MUTED)
        label = STATUS_LABELS.get(status, status)
        text = f"●  {label}"
        if message:
            text += f" — {message}"
        self._pipeline_status_label.configure(text=text, text_color=color)
        self._set_running(False)

    def _handle_refresh_history(self) -> None:
        try:
            df = self._history_provider()
        except Exception as exc:
            self.append_log(f"Не удалось получить историю: {exc}", "ERROR")
            return
        tree = self._history_tree
        for item in tree.get_children():
            tree.delete(item)
        if df is None or df.empty:
            return
        for _, row in df.iterrows():
            status = self._safe_str(row.get("status", ""))
            try:
                dur = float(row.get("duration_sec") or 0)
            except (TypeError, ValueError):
                dur = 0.0
            values = [
                self._safe_str(row.get("process_id", "")),
                self._safe_str(row.get("mode", "")),
                status,
                self._safe_str(row.get("started_at", "")),
                f"{dur:.2f}",
                self._safe_str(row.get("total_rejected_rows", "")),
                self._safe_str(row.get("error_message", "")),
            ]
            tags = (status,) if status in STATUS_COLORS else ()
            tree.insert("", "end", values=values, tags=tags)

    #  Вспомогательное 

    def _set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        for btn in self._run_buttons:
            try:
                btn.configure(state=state)
            except Exception:
                pass

    def _set_pipeline_running(self) -> None:
        self._pipeline_status_label.configure(
            text="●  Выполняется…", text_color=STATUS_COLORS["RUNNING"],
        )

    @staticmethod
    def _safe_str(value) -> str:
        if value is None:
            return ""
        try:
            if pd.isna(value):
                return ""
        except (TypeError, ValueError):
            pass
        return str(value)

    def _on_close(self) -> None:
        self._closing = True
        self.destroy()


#  Автономная отладка UI (без main.py) 

if __name__ == "__main__":
    import time

    def _demo_run_all() -> None:
        def worker() -> None:
            ui.set_process_id(f"demo-{int(time.time())}")
            for svc in ("rr_calc", "krs_load"):
                ui.update_service_status(svc, "RUNNING")
            time.sleep(0.8)
            ui.append_log("Пайплайн запущен", "INFO")
            time.sleep(0.5)
            ui.update_service_status("rr_calc", "SUCCESS", tables=7, rejected=0, duration=1.23)
            ui.update_service_status("krs_load", "WARNING", tables=10, rejected=4, duration=1.61)
            ui.append_log("rr_calc: 4 строки отправлены в карантин", "WARN")
            report = pd.DataFrame(
                [
                    ["rr_calc: Всего проверено строк", 100, "шт."],
                    ["rr_calc: Валидных строк", 96, "шт."],
                    ["rr_calc: Отбраковано строк", 4, "шт."],
                    ["rr_calc: Суммарный NPV сделок (livetrades)", 123456.78, "RUB"],
                ],
                columns=REPORT_COLUMNS,
            )
            ui.show_result_table(report)
            ui.set_pipeline_status("WARNING", "часть строк в карантине")
            ui.refresh_history()
        threading.Thread(target=worker, daemon=True).start()

    def _demo_single(name: str) -> None:
        def worker() -> None:
            ui.append_log(f"Запуск только {name}", "INFO")
            ui.update_service_status(name, "RUNNING")
            time.sleep(0.6)
            ui.update_service_status(name, "SUCCESS", tables=5, rejected=0, duration=0.62)
            ui.set_pipeline_status("SUCCESS", f"{name} выполнен")
        threading.Thread(target=worker, daemon=True).start()

    def _demo_history() -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "process_id": "demo-1", "mode": "full", "status": "SUCCESS",
                    "started_at": "2025-01-01 10:00:00", "duration_sec": 2.10,
                    "total_rejected_rows": 0, "error_message": None,
                },
                {
                    "process_id": "demo-2", "mode": "full", "status": "WARNING",
                    "started_at": "2025-01-01 10:05:00", "duration_sec": 2.61,
                    "total_rejected_rows": 4, "error_message": None,
                },
            ]
        )

    ui = OrchestratorUI(
        run_all_callback=_demo_run_all,
        service_callbacks={
            "rr_calc": lambda: _demo_single("rr_calc"),
            "krs_load": lambda: _demo_single("krs_load"),
        },
        history_provider=_demo_history,
        fault_callbacks={
            "bad_values_rr":        lambda: "испорчены 2 ячейки в livetrades",
            "bad_values_krs":       lambda: "испорчены 2 ячейки в securities_prf",
            "missing_critical_col": lambda: "удалён столбец npv_base",
            "broken_csv":           lambda: "записан битый CSV",
            RESET_FAULT_KEY:        lambda: "данные восстановлены из эталона",
        },
    )
    ui.mainloop()
