from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable
import re

import pandas as pd


@dataclass
class ColumnRule:
    name: str
    kind: str = "any"
    required: bool = True
    allow_null: bool = True


@dataclass
class TableSchemaConfig:
    service_name: str
    tables: dict[str, list[ColumnRule]]
    source_id_detector: Callable[[str], int | None] | None = None
    extra_row_validator: (
        Callable[[str, int | None, pd.DataFrame, dict[str, pd.Series]], dict[int, list[str]]]
        | None
    ) = None


@dataclass
class TableValidationResult:
    table_name: str
    source_id: int | None
    total_rows: int
    valid_rows: int
    rejected_rows: int
    clean_df: pd.DataFrame
    quarantine_df: pd.DataFrame
    schema_error: str | None = None


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?)?$")
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_CODE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _is_missing_series(s: pd.Series) -> pd.Series:
    na_mask = s.isna()
    if pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s):
        cleaned = s.astype(str).str.strip().str.lower()
        empty_mask = cleaned.isin({"", "nan", "none", "<na>", "nat", "null"})
        return na_mask | empty_mask
    return na_mask


def _normalize_numeric_series(s: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(s):
        return pd.to_numeric(s, errors="coerce")
    cleaned = (
        s.astype(str)
        .str.strip()
        .str.replace("\u00a0", "", regex=False)
        .str.replace(" ", "", regex=False)
        .str.replace(",", ".", regex=False)
    )
    cleaned = cleaned.where(~_is_missing_series(s), other=None)
    return pd.to_numeric(cleaned, errors="coerce")


def _check_value_kind(series: pd.Series, kind: str) -> pd.Series:
    """Возвращает Series[bool]: True = значение НЕ прошло проверку типа/формата."""
    non_missing = ~_is_missing_series(series)
    bad = pd.Series(False, index=series.index)

    if kind == "any":
        return bad

    if kind == "int":
        num = _normalize_numeric_series(series)
        is_int = num.notna() & ((num % 1) == 0)
        return non_missing & (~is_int)

    if kind == "positive_int":
        num = _normalize_numeric_series(series)
        is_pos_int = num.notna() & ((num % 1) == 0) & (num > 0)
        return non_missing & (~is_pos_int)

    if kind == "float":
        num = _normalize_numeric_series(series)
        return non_missing & num.isna()

    if kind == "positive_float":
        num = _normalize_numeric_series(series)
        return non_missing & (num.isna() | (num <= 0))

    if kind == "date":
        vals = series.astype(str).str.strip()
        ok = vals.str.match(_DATE_RE, na=False)
        parsed = pd.to_datetime(vals, errors="coerce")
        return non_missing & (~(ok & parsed.notna()))

    if kind == "isin":
        vals = series.astype(str).str.strip().str.upper()
        return non_missing & (~vals.str.match(_ISIN_RE, na=False))

    if kind == "code":
        vals = series.astype(str).str.strip()
        return non_missing & (~vals.str.match(_CODE_RE, na=False))

    if kind == "str":
        return pd.Series(False, index=series.index)

    return pd.Series(False, index=series.index)


def _build_quarantine_df(df: pd.DataFrame, row_reasons: dict[int, list[str]]) -> pd.DataFrame:
    if not row_reasons:
        q = df.iloc[0:0].copy()
        q["source_row_num"] = pd.Series(dtype="int64")
        q["error_reason"] = pd.Series(dtype="str")
        return q

    indices = [idx for idx in df.index if idx in row_reasons]
    q = df.loc[indices].copy()
    q["source_row_num"] = [int(i) + 1 for i in indices]
    q["error_reason"] = ["; ".join(row_reasons[i]) for i in indices]
    return q


def validate_table(
    table_name: str,
    df: pd.DataFrame,
    config: TableSchemaConfig,
    source_id_detector: Callable[[str], int | None] | None = None,
) -> TableValidationResult:
    detector = source_id_detector or config.source_id_detector
    source_id = detector(table_name) if detector else None

    if df is None or not isinstance(df, pd.DataFrame):
        empty = pd.DataFrame()
        q = _build_quarantine_df(empty, {})
        return TableValidationResult(
            table_name=table_name,
            source_id=source_id,
            total_rows=0,
            valid_rows=0,
            rejected_rows=0,
            clean_df=empty,
            quarantine_df=q,
            schema_error=f"Таблица '{table_name}' не передана или имеет некорректный тип",
        )

    if "_load_error_" in df.columns and len(df) > 0:
        err_val = str(df["_load_error_"].iloc[0])
        empty = df.iloc[0:0].copy()
        q = _build_quarantine_df(empty, {})
        return TableValidationResult(
            table_name=table_name,
            source_id=source_id,
            total_rows=len(df),
            valid_rows=0,
            rejected_rows=len(df),
            clean_df=empty,
            quarantine_df=q,
            schema_error=f"Ошибка загрузки '{table_name}': {err_val}",
        )

    rules = config.tables.get(table_name, [])
    required_cols = [r.name for r in rules if r.required]
    missing_cols = [col for col in required_cols if col not in df.columns]

    if missing_cols:
        empty = df.iloc[0:0].copy()
        q = _build_quarantine_df(empty, {})
        return TableValidationResult(
            table_name=table_name,
            source_id=source_id,
            total_rows=len(df),
            valid_rows=0,
            rejected_rows=len(df),
            clean_df=empty,
            quarantine_df=q,
            schema_error=f"В таблице '{table_name}' отсутствуют обязательные колонки: {', '.join(missing_cols)}",
        )

    work_df = df.copy()
    row_reasons: dict[int, list[str]] = {}
    missing_masks: dict[str, pd.Series] = {}

    for col in work_df.columns:
        missing_masks[col] = _is_missing_series(work_df[col])

    for rule in rules:
        if rule.name not in work_df.columns:
            continue

        s = work_df[rule.name]
        is_empty = missing_masks[rule.name]

        if not rule.allow_null and is_empty.any():
            for idx in work_df.index[is_empty]:
                row_reasons.setdefault(idx, []).append(f"пустое обязательное поле '{rule.name}'")

        bad_kind = _check_value_kind(s, rule.kind)
        if bad_kind.any():
            for idx in work_df.index[bad_kind]:
                row_reasons.setdefault(idx, []).append(
                    f"некорректное значение '{s.loc[idx]}' в колонке '{rule.name}' (ожидается {rule.kind})"
                )

    if config.extra_row_validator is not None and len(work_df) > 0:
        extra_errors = config.extra_row_validator(table_name, source_id, work_df, missing_masks)
        for idx, reasons in extra_errors.items():
            for reason in reasons:
                row_reasons.setdefault(idx, []).append(reason)

    rejected_indices = set(row_reasons.keys())
    clean_indices = [idx for idx in work_df.index if idx not in rejected_indices]

    clean_df = work_df.loc[clean_indices].copy()
    quarantine_df = _build_quarantine_df(work_df, row_reasons)

    return TableValidationResult(
        table_name=table_name,
        source_id=source_id,
        total_rows=len(work_df),
        valid_rows=len(clean_df),
        rejected_rows=len(quarantine_df),
        clean_df=clean_df,
        quarantine_df=quarantine_df,
        schema_error=None,
    )


def validate_service_tables(
    process_id: str,
    service_name: str,
    tables: dict[str, pd.DataFrame],
    config: TableSchemaConfig,
    log_callback: Callable[[str, str], None] | None = None,
) -> tuple[list[TableValidationResult], list[str], str, str | None]:
    logs: list[str] = []

    def emit(level: str, msg: str) -> None:
        line = f"[{level}] [{service_name}:{process_id}] {msg}"
        logs.append(line)
        if log_callback is not None:
            log_callback(level, line)

    if not tables:
        msg = f"Не переданы входные таблицы для сервиса '{service_name}'"
        emit("ERROR", msg)
        return [], logs, "FAILED", msg

    results: list[TableValidationResult] = []
    has_schema_error = False
    has_quarantine = False
    error_messages: list[str] = []

    for table_name, df in tables.items():
        res = validate_table(table_name, df, config)
        results.append(res)

        if res.schema_error:
            has_schema_error = True
            error_messages.append(res.schema_error)
            emit("ERROR", res.schema_error)
        else:
            emit(
                "INFO",
                f"Таблица '{table_name}': всего={res.total_rows}, чисто={res.valid_rows}, карантин={res.rejected_rows}",
            )
            if res.rejected_rows > 0:
                has_quarantine = True
                emit("WARNING", f"В таблице '{table_name}' отправлено в карантин строк: {res.rejected_rows}")

    if has_schema_error:
        return results, logs, "FAILED", "; ".join(error_messages)
    if has_quarantine:
        return results, logs, "WARNING", "Часть строк отправлена в карантин"
    return results, logs, "SUCCESS", None