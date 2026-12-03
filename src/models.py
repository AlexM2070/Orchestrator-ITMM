from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import pandas as pd

ServiceStatus = Literal["RUNNING", "SUCCESS", "WARNING", "FAILED"]
FinalStatus = Literal["SUCCESS", "WARNING", "FAILED"]
LogLevel = Literal["INFO", "WARN", "ERROR"]

REPORT_COLUMNS = ["Метрика", "Значение", "Ед. изм."]


@dataclass
class TableSchemaConfig:
    """Паспорт одной таблицы, который сервисы передают в общий validator.py."""

    expected_columns: dict[str, list[str]]
    critical_columns: dict[str, set[str]]
    source_titles: dict[int, str]
    column_kinds_by_table: dict[str, dict[str, str]] = field(default_factory=dict)
    non_negative_cols: set[str] = field(default_factory=set)
    strictly_positive_cols: set[str] = field(default_factory=set)
    named_entity_cols: set[str] = field(default_factory=set)
    extra_row_validator: Callable[[str, int, pd.DataFrame, dict[str, pd.Series]], dict[int, list[str]]] | None = None


@dataclass
class TableValidationResult:
    """Результат валидации одной таблицы из src/validator.py."""

    table_name: str
    source_id: int
    total_rows: int
    valid_rows: int
    rejected_rows: int
    clean_df: pd.DataFrame
    quarantine_df: pd.DataFrame  # исходные столбцы + "source_row_num" + "error_reason"
    critical_errors: list[str] = field(default_factory=list)
    schema_warnings: list[str] = field(default_factory=list)
    row_errors: list[str] = field(default_factory=list)


@dataclass
class ServiceOutput:
    """Контракт возврата из process_rr_calc и process_krs_load в main.py."""

    service_name: str
    status: FinalStatus
    report_df: pd.DataFrame  # колонки строго REPORT_COLUMNS
    clean_tables: dict[str, pd.DataFrame]
    quarantine_tables: dict[str, pd.DataFrame]
    total_rows: int
    valid_rows: int
    rejected_rows: int
    logs: list[str]
    error_message: str | None = None


@dataclass
class ServiceRunResult:
    """Карточка запуска одного сервиса (сохраняется в SQLite и отображается в UI)."""

    process_id: str
    service_name: str
    status: ServiceStatus
    started_at: str
    finished_at: str | None
    duration_sec: float
    tables_count: int
    total_rows: int
    valid_rows: int
    rejected_rows: int
    report_df: pd.DataFrame
    error_message: str | None = None
