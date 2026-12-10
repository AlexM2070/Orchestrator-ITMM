from __future__ import annotations

from collections.abc import Callable
import re

import pandas as pd

from src.models import FinalStatus, TableSchemaConfig, TableValidationResult

_DATE_RE = re.compile(r"^(?:\d{4}-\d{2}-\d{2}(?:[T\s]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?|\d{2}\.\d{2}\.\d{4}|\d{8}|\d{10}(?:\.0+)?)$")
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_CODE_RE = re.compile(r"^[A-Za-z0-9.*_-]{1,64}$") 
_CURRENCY_RE = re.compile(r"^(?:[A-Z]{3}|\d{3})$")


def _is_missing_series(s: pd.Series) -> pd.Series:
    na_mask = s.isna()
    if pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s):
        cleaned = s.astype(str).str.strip().str.lower()
        empty_mask = cleaned.isin({"", "nan", "none", "<na>", "nat", "null", "(none)"})
        return na_mask | empty_mask
    return na_mask


def _normalize_numeric_series(s: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(s):
        return pd.to_numeric(s, errors="coerce")
    cleaned = (
        s.astype(str)
        .str.strip()
        .str.replace("\ufeff", "", regex=False)
        .str.replace("\u00a0", "", regex=False)
        .str.replace(" ", "", regex=False)
        .str.replace(",", ".", regex=False)
    )
    cleaned = cleaned.where(~_is_missing_series(s), other=None)
    return pd.to_numeric(cleaned, errors="coerce")


def _resolve_schema_key(table_name: str, config: TableSchemaConfig) -> str | None:
    if table_name in config.expected_columns:
        return table_name
    low = table_name.lower()
    for key in config.expected_columns:
        if low == key.lower() or low.startswith(f"{key.lower()}_"):
            return key
    for key in config.expected_columns:
        if key.lower() in low:
            return key
    return None


def _check_value_kind(series: pd.Series, kind: str) -> pd.Series:
    non_missing = ~_is_missing_series(series)
    bad = pd.Series(False, index=series.index)

    if kind in {"any", "str", "text"}:
        return bad

    if kind in {"int", "integer"}:
        num = _normalize_numeric_series(series)
        ok = num.notna() & ((num % 1) == 0)
        return non_missing & (~ok)

    if kind in {"positive_int", "strictly_positive_int"}:
        num = _normalize_numeric_series(series)
        ok = num.notna() & ((num % 1) == 0) & (num > 0)
        return non_missing & (~ok)

    if kind in {"float", "numeric", "number"}:
        num = _normalize_numeric_series(series)
        return non_missing & num.isna()

    if kind in {"positive_float", "strictly_positive"}:
        num = _normalize_numeric_series(series)
        return non_missing & (num.isna() | (num <= 0))

    if kind in {"non_negative", "non_negative_float"}:
        num = _normalize_numeric_series(series)
        return non_missing & (num.isna() | (num < 0))

    if kind == "date":
        vals = series.astype(str).str.strip()
        ok = vals.str.match(_DATE_RE, na=False)
        
        is_unix = vals.str.match(r"^\d{10}(?:\.0+)?$", na=False)
        parsed = pd.to_datetime(vals.where(~is_unix), errors="coerce")
        
        valid_date = ok & (parsed.notna() | is_unix)
        return non_missing & (~valid_date)

    if kind == "isin":
        vals = series.astype(str).str.strip().str.upper()
        return non_missing & (~vals.str.match(_ISIN_RE, na=False))

    if kind in {"code", "string_code", "account"}:
        vals = series.astype(str).str.strip()
        return non_missing & (~vals.str.match(_CODE_RE, na=False))

    if kind in {"currency", "cur"}:
        vals = series.astype(str).str.strip().str.upper()
        return non_missing & (~vals.str.match(_CURRENCY_RE, na=False))

    return bad


def _build_quarantine_df(df: pd.DataFrame, row_reasons: dict[int, list[str]]) -> pd.DataFrame:
    if not row_reasons:
        q = df.iloc[0:0].copy()
        q["source_row_num"] = pd.Series(dtype="int64")
        q["error_reason"] = pd.Series(dtype="str")
        return q

    indices = [idx for idx in df.index if idx in row_reasons]
    q = df.loc[indices].copy()
    q["source_row_num"] = [int(i) + 2 for i in indices]
    q["error_reason"] = ["; ".join(row_reasons[i]) for i in indices]
    return q


def validate_table(
    table_name: str,
    df: pd.DataFrame,
    config: TableSchemaConfig,
    source_detector: Callable[[str], int],
) -> TableValidationResult:
    source_id = int(source_detector(table_name))

    if df is None or not isinstance(df, pd.DataFrame):
        empty = pd.DataFrame()
        msg = f"Таблица '{table_name}' не передана или имеет некорректный тип"
        return TableValidationResult(
            table_name=table_name,
            source_id=source_id,
            total_rows=0,
            valid_rows=0,
            rejected_rows=0,
            clean_df=empty,
            quarantine_df=_build_quarantine_df(empty, {}),
            critical_errors=[msg],
        )

    err_col = next((c for c in ("__load_error__", "_load_error_") if c in df.columns), None)
    if err_col and len(df) > 0:
        err_val = str(df[err_col].iloc[0])
        msg = f"Ошибка загрузки '{table_name}': {err_val}"
        q_all = df.copy()
        q_all["source_row_num"] = [i + 2 for i in range(len(q_all))]
        q_all["error_reason"] = msg
        return TableValidationResult(
            table_name=table_name,
            source_id=source_id,
            total_rows=len(df),
            valid_rows=0,
            rejected_rows=len(df),
            clean_df=df.iloc[0:0].copy(),
            quarantine_df=q_all,
            critical_errors=[msg],
        )

    schema_key = _resolve_schema_key(table_name, config)
    expected_cols = config.expected_columns.get(schema_key, []) if schema_key else []
    critical_cols = set(config.critical_columns.get(schema_key, set())) if schema_key else set()

    schema_warnings: list[str] = []
    if expected_cols:
        missing_expected = [c for c in expected_cols if c not in df.columns]
        extra_cols = [c for c in df.columns if c not in expected_cols]
        if missing_expected:
            schema_warnings.append(
                f"В таблице '{table_name}' отсутствуют колонки: {', '.join(missing_expected)}"
            )
        if extra_cols:
            schema_warnings.append(
                f"В таблице '{table_name}' есть лишние колонки: {', '.join(extra_cols[:10])}"
            )

    missing_critical = [c for c in critical_cols if c not in df.columns]
    if missing_critical:
        msg = (
            f"В таблице '{table_name}' отсутствуют критические колонки: "
            f"{', '.join(sorted(missing_critical))}"
        )
        q_all = df.copy()
        q_all["source_row_num"] = [i + 2 for i in range(len(q_all))]
        q_all["error_reason"] = msg
        return TableValidationResult(
            table_name=table_name,
            source_id=source_id,
            total_rows=len(df),
            valid_rows=0,
            rejected_rows=len(df),
            clean_df=df.iloc[0:0].copy(),
            quarantine_df=q_all,
            critical_errors=[msg],
            schema_warnings=schema_warnings,
        )

    work_df = df.copy()
    row_reasons: dict[int, list[str]] = {}
    row_errors: list[str] = []
    missing_masks: dict[str, pd.Series] = {col: _is_missing_series(work_df[col]) for col in work_df.columns}

    col_kinds = config.column_kinds_by_table.get(schema_key or "", {}) if schema_key else {}

    for col in work_df.columns:
        s = work_df[col]
        is_empty = missing_masks[col]

        if col in critical_cols and is_empty.any():
            for idx in work_df.index[is_empty]:
                reason = f"пустое критическое поле '{col}'"
                row_reasons.setdefault(idx, []).append(reason)
                row_errors.append(f"строка {int(idx) + 2}: {reason}")

        kind = col_kinds.get(col, "any")
        bad_kind = _check_value_kind(s, kind)
        if bad_kind.any():
            for idx in work_df.index[bad_kind]:
                reason = f"некорректное значение '{s.loc[idx]}' в колонке '{col}' (ожидается {kind})"
                row_reasons.setdefault(idx, []).append(reason)
                row_errors.append(f"строка {int(idx) + 2}: {reason}")

        if col in config.non_negative_cols:
            num = _normalize_numeric_series(s)
            bad_non_neg = (~is_empty) & (num.isna() | (num < 0))
            if bad_non_neg.any():
                for idx in work_df.index[bad_non_neg]:
                    reason = f"значение '{s.loc[idx]}' в '{col}' должно быть >= 0"
                    row_reasons.setdefault(idx, []).append(reason)
                    row_errors.append(f"строка {int(idx) + 2}: {reason}")

        if col in config.strictly_positive_cols:
            num = _normalize_numeric_series(s)
            bad_pos = (~is_empty) & (num.isna() | (num <= 0))
            if bad_pos.any():
                for idx in work_df.index[bad_pos]:
                    reason = f"значение '{s.loc[idx]}' в '{col}' должно быть > 0"
                    row_reasons.setdefault(idx, []).append(reason)
                    row_errors.append(f"строка {int(idx) + 2}: {reason}")

    if config.extra_row_validator is not None and len(work_df) > 0:
        extra_errors = config.extra_row_validator(table_name, source_id, work_df, missing_masks)
        for idx, reasons in extra_errors.items():
            for reason in reasons:
                row_reasons.setdefault(idx, []).append(reason)
                row_errors.append(f"строка {int(idx) + 2}: {reason}")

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
        critical_errors=[],
        schema_warnings=schema_warnings,
        row_errors=row_errors,
    )


def validate_service_tables(
    process_id: str,
    service_name: str,
    tables: dict[str, pd.DataFrame],
    config: TableSchemaConfig,
    source_detector: Callable[[str], int],
) -> tuple[list[TableValidationResult], list[str], FinalStatus, str | None]:
    logs: list[str] = []

    def emit(level: str, msg: str) -> None:
        logs.append(f"[{level}] [{service_name}:{process_id}] {msg}")

    if not tables:
        msg = f"Не переданы входные таблицы для сервиса '{service_name}'"
        emit("ERROR", msg)
        return [], logs, "FAILED", msg

    results: list[TableValidationResult] = []
    critical_messages: list[str] = []
    has_warnings = False

    for table_name, df in tables.items():
        res = validate_table(table_name, df, config, source_detector)
        results.append(res)

        if res.critical_errors:
            critical_messages.extend(res.critical_errors)
            for err in res.critical_errors[:30]:
                emit("ERROR", err)
            continue

        emit(
            "INFO",
            f"Таблица '{table_name}': всего={res.total_rows}, чисто={res.valid_rows}, карантин={res.rejected_rows}",
        )

        if res.schema_warnings:
            has_warnings = True
            for w in res.schema_warnings[:30]:
                emit("WARN", w)

        if res.rejected_rows > 0:
            has_warnings = True
            emit("WARN", f"В таблице '{table_name}' отправлено в карантин строк: {res.rejected_rows}")
            for r_err in res.row_errors[:30]:
                emit("WARN", r_err)

    if critical_messages:
        return results, logs, "FAILED", "; ".join(critical_messages)
    if has_warnings:
        return results, logs, "WARNING", "Часть строк или колонок требует внимания"
    return results, logs, "SUCCESS", None