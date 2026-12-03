"""Ядро оркестратора: параллельный запуск сервисов, политики ошибок, связка с SQLite и UI."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import pandas as pd

from src.dashboard import OrchestratorUI
from src.data_loader import load_service_data, save_service_layers
from src.models import REPORT_COLUMNS, FinalStatus, LogLevel, ServiceOutput, ServiceRunResult
from src.service_krs import process_krs_load
from src.service_rr import process_rr_calc
from src.storage import (
    create_pipeline_run,
    finish_pipeline_run,
    get_pipeline_history,
    init_db,
    save_service_run,
)

# ---------------------------------------------------------------------------
# Политики выполнения пайплайна
# ---------------------------------------------------------------------------

PIPELINE_POLICY = {
    "max_retries": 1,  # повторная попытка при неожиданном исключении чтения/обработки
    "retry_delay_sec": 0.5,
    "fail_fast": False,  # False = при падении одного сервиса второй завершает работу
}

# Реестр сервисов: имя сервиса -> функция-обработчик (контракт из src/models.py).
SERVICE_HANDLERS: dict[str, Callable[[str, dict[str, pd.DataFrame]], ServiceOutput]] = {
    "rr_calc": process_rr_calc,
    "krs_load": process_krs_load,
}

_TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"

# Блокировка, исключающая одновременный запуск двух пайплайнов поверх одного UI.
_PIPELINE_LOCK = threading.Lock()

# Ссылка на активный экземпляр UI (устанавливается в main() до запуска mainloop()).
_ui_ref: OrchestratorUI | None = None


def _empty_report() -> pd.DataFrame:
    """Пустой итоговый отчёт стандартного формата REPORT_COLUMNS."""
    return pd.DataFrame(columns=REPORT_COLUMNS)


def _failed_output(service_name: str, error_message: str) -> ServiceOutput:
    """Безопасный ServiceOutput со статусом FAILED (неожиданное исключение сервиса)."""
    return ServiceOutput(
        service_name=service_name,
        status="FAILED",
        report_df=_empty_report(),
        clean_tables={},
        quarantine_tables={},
        total_rows=0,
        valid_rows=0,
        rejected_rows=0,
        logs=[f"[ERROR] Сервис {service_name}: {error_message}"],
        error_message=error_message,
    )


def _detect_log_level(message: str) -> LogLevel:
    """Уровень строки лога по префиксу/содержимому (только для отображения в UI)."""
    text = str(message).upper()
    if "[ERROR]" in text or text.startswith("ERROR"):
        return "ERROR"
    if "[WARN]" in text or text.startswith("WARN") or "[СХЕМА]" in text:
        return "WARN"
    return "INFO"


def _status_log_level(status: str) -> LogLevel:
    """Уровень лога для итогового статуса сервиса/пайплайна."""
    if status == "FAILED":
        return "ERROR"
    if status == "WARNING":
        return "WARN"
    return "INFO"


def _resolve_data_root() -> str | None:
    """Сырые данные: data_work/ (подготовлена инжектором неисправностей), иначе data/ по умолчанию."""
    return "data_work" if Path("data_work").is_dir() else None


def run_service(
    process_id: str,
    service_name: str,
    handler: Callable[[str, dict[str, pd.DataFrame]], ServiceOutput],
    ui: OrchestratorUI,
    cancel_event: threading.Event | None = None,
) -> ServiceRunResult:
    """Полный цикл одного сервиса: загрузка, обработка, сохранение слоёв и карточки в SQLite."""
    max_attempts = 1 + PIPELINE_POLICY["max_retries"]
    fail_fast = PIPELINE_POLICY["fail_fast"]

    # fail_fast: другой сервис уже упал и выставил событие отмены — не запускаемся.
    if fail_fast and cancel_event is not None and cancel_event.is_set():
        started_at = datetime.now().strftime(_TIMESTAMP_FORMAT)
        error_message = "запуск пропущен: пайплайн остановлен из-за сбоя другого сервиса (fail_fast)"
        ui.update_service_status(service_name, "FAILED", tables=0, rejected=0, duration=0.0)
        ui.append_log(f"[ERROR] Сервис {service_name}: {error_message}", "ERROR")
        result = ServiceRunResult(
            process_id=process_id,
            service_name=service_name,
            status="FAILED",
            started_at=started_at,
            finished_at=started_at,
            duration_sec=0.0,
            tables_count=0,
            total_rows=0,
            valid_rows=0,
            rejected_rows=0,
            report_df=_empty_report(),
            error_message=error_message,
        )
        save_service_run(result)
        return result

    def log_callback(message: str, level: LogLevel = "INFO") -> None:
        ui.append_log(message, level)

    tables: dict[str, pd.DataFrame] = {}
    output: ServiceOutput

    # Цикл попыток на случай неожиданного исключения чтения/обработки.
    for attempt in range(1, max_attempts + 1):
        started_at = datetime.now().strftime(_TIMESTAMP_FORMAT)
        t0 = time.perf_counter()
        ui.update_service_status(service_name, "RUNNING")
        ui.append_log(
            f"[{process_id}] Старт сервиса {service_name} (попытка {attempt} из {max_attempts})...",
            "INFO",
        )

        try:
            tables = load_service_data(service_name, data_root=_resolve_data_root(), log_callback=log_callback)
            output = handler(process_id, tables)
        except Exception as exc:
            last_error = f"необработанное исключение: {type(exc).__name__}: {exc}"
            if attempt < max_attempts:
                ui.append_log(
                    f"[WARN] Сервис {service_name}: {last_error} — повторный запуск через "
                    f"{PIPELINE_POLICY['retry_delay_sec']} сек (попытка {attempt + 1} из {max_attempts}).",
                    "WARN",
                )
                time.sleep(PIPELINE_POLICY["retry_delay_sec"])
                continue
            # Попытки исчерпаны: формируем безопасный FAILED-результат, поток не падает.
            tables = {}
            output = _failed_output(service_name, last_error)

        # Штатная обработка результата. Бизнес-статус FAILED из ServiceOutput
        # (битый файл, отсутствие критической колонки) повторными попытками не прогоняется.
        for line in output.logs:
            ui.append_log(line, _detect_log_level(line))

        save_service_layers(
            process_id,
            service_name,
            output.clean_tables,
            output.quarantine_tables,
            log_callback=log_callback,
        )

        duration_sec = round(time.perf_counter() - t0, 3)
        finished_at = datetime.now().strftime(_TIMESTAMP_FORMAT)
        result = ServiceRunResult(
            process_id=process_id,
            service_name=service_name,
            status=output.status,
            started_at=started_at,
            finished_at=finished_at,
            duration_sec=duration_sec,
            tables_count=len(tables),
            total_rows=output.total_rows,
            valid_rows=output.valid_rows,
            rejected_rows=output.rejected_rows,
            report_df=output.report_df,
            error_message=output.error_message,
        )
        save_service_run(result)

        ui.update_service_status(
            service_name,
            output.status,
            tables=len(tables),
            rejected=output.rejected_rows,
            duration=duration_sec,
        )
        ui.append_log(
            f"[{process_id}] Сервис {service_name} завершён: статус={output.status}, таблиц={len(tables)}, "
            f"всего строк={output.total_rows}, валидных={output.valid_rows}, "
            f"отбраковано={output.rejected_rows}, время={duration_sec:.3f} сек",
            _status_log_level(output.status),
        )

        if output.status == "FAILED" and fail_fast and cancel_event is not None:
            cancel_event.set()
        return result


def run_pipeline(services: list[str], ui: OrchestratorUI) -> None:
    """Запуск пайплайна: защита от двойного запуска + выполнение в фоновом потоке."""
    if not services:
        ui.append_log("[ERROR] Список сервисов для запуска пуст.", "ERROR")
        return

    if not _PIPELINE_LOCK.acquire(blocking=False):
        ui.append_log("[WARN] Пайплайн уже выполняется — новый запуск отклонён.", "WARN")
        return

    try:
        thread = threading.Thread(target=_run_pipeline_worker, args=(services, ui), daemon=True)
        thread.start()
    except Exception as exc:
        _PIPELINE_LOCK.release()
        ui.append_log(f"[ERROR] Не удалось запустить поток пайплайна: {type(exc).__name__}: {exc}", "ERROR")


def _run_pipeline_worker(services: list[str], ui: OrchestratorUI) -> None:
    """Фоновое выполнение пайплайна с гарантированным снятием блокировки."""
    try:
        _run_pipeline_inner(services, ui)
    except Exception as exc:
        ui.append_log(f"[ERROR] Неожиданная ошибка пайплайна: {type(exc).__name__}: {exc}", "ERROR")
        ui.set_pipeline_status("FAILED", f"{type(exc).__name__}: {exc}")
        ui.refresh_history()
    finally:
        _PIPELINE_LOCK.release()


def _run_pipeline_inner(services: list[str], ui: OrchestratorUI) -> None:
    """Формирование process_id, параллельный запуск сервисов, агрегация и сохранение итога."""
    process_id = f"PROC-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
    mode = "all" if len(services) == len(SERVICE_HANDLERS) else services[0]
    started_at = datetime.now().strftime(_TIMESTAMP_FORMAT)

    create_pipeline_run(process_id, mode, started_at)
    ui.set_process_id(process_id)
    for name in services:
        ui.update_service_status(name, "RUNNING")
    ui.append_log(
        f"[{process_id}] Пайплайн запущен (mode={mode}, сервисы: {', '.join(services)}).",
        "INFO",
    )

    cancel_event = threading.Event()
    outputs: list[ServiceRunResult] = []
    with ThreadPoolExecutor(max_workers=max(1, len(services))) as pool:
        futures = {pool.submit(run_service, process_id, name, SERVICE_HANDLERS[name], ui, cancel_event): name for name in services}
        for future in as_completed(futures):
            service_name = futures[future]
            try:
                outputs.append(future.result())
            except Exception as exc:
                error_message = f"необработанное исключение потока: {type(exc).__name__}: {exc}"
                ui.append_log(f"[ERROR] Сервис {service_name}: {error_message}", "ERROR")
                outputs.append(
                    ServiceRunResult(
                        process_id=process_id,
                        service_name=service_name,
                        status="FAILED",
                        started_at=started_at,
                        finished_at=datetime.now().strftime(_TIMESTAMP_FORMAT),
                        duration_sec=0.0,
                        tables_count=0,
                        total_rows=0,
                        valid_rows=0,
                        rejected_rows=0,
                        report_df=_empty_report(),
                        error_message=error_message,
                    )
                )

    # Сводный отчёт (витрина) из непустых отчётов всех выполненных сервисов.
    non_empty_reports = [r.report_df for r in outputs if r.report_df is not None and not r.report_df.empty]
    combined_report = pd.concat(non_empty_reports, ignore_index=True) if non_empty_reports else _empty_report()

    total_rejected = sum(r.rejected_rows for r in outputs)
    total_duration_sec = round(sum(r.duration_sec for r in outputs), 3)

    if any(r.status == "FAILED" for r in outputs):
        final_status: FinalStatus = "FAILED"
    elif any(r.status == "WARNING" for r in outputs):
        final_status = "WARNING"
    else:
        final_status = "SUCCESS"

    failed_runs = [r for r in outputs if r.status == "FAILED"]
    error_message = "; ".join(f"{r.service_name}: {r.error_message or 'причина не указана'}" for r in failed_runs) if failed_runs else None

    finish_pipeline_run(process_id, final_status, total_duration_sec, total_rejected, error_message)

    ui.show_result_table(combined_report)
    ui.set_pipeline_status(final_status, error_message)
    ui.refresh_history()
    ui.append_log(
        f"[{process_id}] Пайплайн завершён: статус={final_status}, сервисов={len(outputs)}, "
        f"отбраковано строк={total_rejected}, время={total_duration_sec:.3f} сек.",
        _status_log_level(final_status),
    )


def start_pipeline(services: list[str]) -> None:
    """Точка входа для коллбэков UI: запуск пайплайна на активном окне."""
    ui = _ui_ref
    if ui is not None:
        run_pipeline(services, ui)


def _build_fault_callbacks() -> dict[str, Callable[[], str]] | None:
    """Коллбэки поломок из scripts/fault_injector.py (опциональный модуль Участника 1)."""
    try:
        from scripts.fault_injector import inject_fault, list_scenarios, reset_work_data
    except ImportError as exc:
        print(f"[WARN] Модуль scripts.fault_injector не найден ({exc}); кнопки поломок отключены.")
        return None

    callbacks: dict[str, Callable[[], str]] = {"reset": reset_work_data}
    for scenario_key in list_scenarios():
        callbacks[scenario_key] = lambda sc=scenario_key: inject_fault(sc)
    return callbacks


def main() -> None:
    """Сборка приложения: инициализация БД, коллбэки сервисов и поломок, окно UI."""
    global _ui_ref

    init_db()

    def run_all_callback() -> None:
        start_pipeline(list(SERVICE_HANDLERS))

    service_callbacks: dict[str, Callable[[], None]] = {name: (lambda s=name: start_pipeline([s])) for name in SERVICE_HANDLERS}
    history_provider: Callable[[], pd.DataFrame] = get_pipeline_history

    ui = OrchestratorUI(
        run_all_callback=run_all_callback,
        service_callbacks=service_callbacks,
        history_provider=history_provider,
        fault_callbacks=_build_fault_callbacks(),
    )
    _ui_ref = ui
    ui.mainloop()


if __name__ == "__main__":
    main()
