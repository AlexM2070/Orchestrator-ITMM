"""Слой хранения истории запусков в локальной БД SQLite (db/orchestrator.db).

Потокобезопасность: сервисы rr_calc и krs_load выполняются параллельно в потоках
ThreadPoolExecutor, поэтому используется глобальная блокировка threading.RLock()
и короткоживущие соединения — одно соединение на операцию, без разделения
Connection между потоками.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pandas as pd

from src.models import FinalStatus, ServiceRunResult

_DEFAULT_DB_PATH = "db/orchestrator.db"

# Активный путь к БД: устанавливается init_db(), используется всеми функциями модуля.
_active_db_path = _DEFAULT_DB_PATH
_lock = threading.RLock()

_CREATE_PIPELINE_RUNS = """
CREATE TABLE IF NOT EXISTS pipeline_runs (
    process_id TEXT PRIMARY KEY,
    mode TEXT,
    status TEXT,
    started_at TEXT,
    duration_sec REAL,
    total_rejected_rows INTEGER,
    error_message TEXT
)
"""

_CREATE_SERVICE_RUNS = """
CREATE TABLE IF NOT EXISTS service_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    process_id TEXT,
    service_name TEXT,
    status TEXT,
    started_at TEXT,
    finished_at TEXT,
    duration_sec REAL,
    tables_count INTEGER,
    total_rows INTEGER,
    valid_rows INTEGER,
    rejected_rows INTEGER,
    error_message TEXT
)
"""

PIPELINE_RUNS_COLUMNS = [
    "process_id",
    "mode",
    "status",
    "started_at",
    "duration_sec",
    "total_rejected_rows",
    "error_message",
]

SERVICE_RUNS_COLUMNS = [
    "id",
    "process_id",
    "service_name",
    "status",
    "started_at",
    "finished_at",
    "duration_sec",
    "tables_count",
    "total_rows",
    "valid_rows",
    "rejected_rows",
    "error_message",
]


def _init_locked(db_path: str) -> None:
    """Создание родительской директории и таблиц (вызывать только под _lock)."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(_CREATE_PIPELINE_RUNS)
        conn.execute(_CREATE_SERVICE_RUNS)


def init_db(db_path: str = "db/orchestrator.db") -> None:
    """Инициализация БД и установка db_path путём по умолчанию для модуля."""
    global _active_db_path
    with _lock:
        _active_db_path = db_path
        _init_locked(db_path)


def create_pipeline_run(process_id: str, mode: str, started_at: str) -> None:
    """Регистрация нового прогона пайплайна со статусом RUNNING."""
    with _lock:
        _init_locked(_active_db_path)
        with sqlite3.connect(_active_db_path) as conn:
            conn.execute(
                "INSERT INTO pipeline_runs "
                "(process_id, mode, status, started_at, duration_sec, total_rejected_rows, error_message) "
                "VALUES (?, ?, 'RUNNING', ?, 0.0, 0, NULL)",
                (process_id, mode, started_at),
            )


def finish_pipeline_run(
    process_id: str,
    status: FinalStatus,
    duration_sec: float,
    total_rejected: int,
    error_message: str | None = None,
) -> None:
    """Фиксация итога прогона пайплайна в pipeline_runs."""
    with _lock:
        _init_locked(_active_db_path)
        with sqlite3.connect(_active_db_path) as conn:
            conn.execute(
                "UPDATE pipeline_runs SET status = ?, duration_sec = ?, total_rejected_rows = ?, error_message = ? WHERE process_id = ?",
                (status, duration_sec, total_rejected, error_message, process_id),
            )


def save_service_run(result: ServiceRunResult) -> None:
    """Сохранение карточки запуска одного сервиса в service_runs."""
    with _lock:
        _init_locked(_active_db_path)
        with sqlite3.connect(_active_db_path) as conn:
            conn.execute(
                "INSERT INTO service_runs "
                "(process_id, service_name, status, started_at, finished_at, duration_sec, "
                "tables_count, total_rows, valid_rows, rejected_rows, error_message) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    result.process_id,
                    result.service_name,
                    result.status,
                    result.started_at,
                    result.finished_at,
                    result.duration_sec,
                    result.tables_count,
                    result.total_rows,
                    result.valid_rows,
                    result.rejected_rows,
                    result.error_message,
                ),
            )


def get_pipeline_history(limit: int = 50) -> pd.DataFrame:
    """История прогонов пайплайна: последние `limit` записей по started_at DESC."""
    with _lock:
        _init_locked(_active_db_path)
        with sqlite3.connect(_active_db_path) as conn:
            rows = conn.execute(
                "SELECT process_id, mode, status, started_at, duration_sec, total_rejected_rows, error_message "
                "FROM pipeline_runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return pd.DataFrame(rows, columns=PIPELINE_RUNS_COLUMNS)


def get_service_runs(process_id: str) -> pd.DataFrame:
    """Карточки запусков сервисов для указанного прогона (по id ASC)."""
    with _lock:
        _init_locked(_active_db_path)
        with sqlite3.connect(_active_db_path) as conn:
            rows = conn.execute(
                "SELECT id, process_id, service_name, status, started_at, finished_at, duration_sec, "
                "tables_count, total_rows, valid_rows, rejected_rows, error_message "
                "FROM service_runs WHERE process_id = ? ORDER BY id ASC",
                (process_id,),
            ).fetchall()
    return pd.DataFrame(rows, columns=SERVICE_RUNS_COLUMNS)
