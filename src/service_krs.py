from __future__ import annotations

from typing import Callable

import pandas as pd

from src.models import REPORT_COLUMNS, ServiceOutput
from src.validator import ColumnRule, TableSchemaConfig, validate_service_tables


def _detect_source_id(table_name: str) -> int | None:
    name = table_name.lower()
    if "securities_prf" in name or "portfolio" in name:
        return 1
    if "olb_rtscontract" in name or "rtscontract" in name:
        return 4
    if name.startswith("olb_"):
        return 4
    return None


def _validate_krs_business_rules(
    table_name: str,
    source_id: int | None,
    df: pd.DataFrame,
    missing_masks: dict[str, pd.Series],
) -> dict[int, list[str]]:
    errors: dict[int, list[str]] = {}

    if source_id == 4 and "class" in df.columns and "option_type" in df.columns:
        class_series = df["class"].astype(str).str.strip().str.lower()
        is_option = class_series.str.contains("опцион", na=False)
        opt_missing = missing_masks.get("option_type")
        if opt_missing is None:
            opt_missing = df["option_type"].isna() | (df["option_type"].astype(str).str.strip() == "")

        bad_option_rows = df.index[is_option & opt_missing]
        for idx in bad_option_rows:
            errors.setdefault(idx, []).append(
                "для инструмента класса 'опцион' не заполнен обязательный параметр 'option_type'"
            )

    return errors


KRS_CONFIG = TableSchemaConfig(
    service_name="krs_load",
    source_id_detector=_detect_source_id,
    extra_row_validator=_validate_krs_business_rules,
    tables={
        "ads_tis_securities_portfolio_securities_prf": [
            ColumnRule(name="rec_num", kind="str", required=False, allow_null=True),
            ColumnRule(name="ucr_subject_id", kind="str", required=False, allow_null=True),
            ColumnRule(name="isin", kind="isin", required=True, allow_null=False),
            ColumnRule(name="report_date", kind="date", required=True, allow_null=False),
            ColumnRule(name="issuer", kind="str", required=False, allow_null=True),
            ColumnRule(name="volume", kind="float", required=False, allow_null=True),
            ColumnRule(name="amount", kind="float", required=True, allow_null=False),
            ColumnRule(name="currency", kind="str", required=False, allow_null=True),
            ColumnRule(name="odsprocessed_dt", kind="date", required=False, allow_null=True),
            ColumnRule(name="odseffective_from_dt", kind="date", required=False, allow_null=True),
        ],
        "olb_rtscontract": [
            ColumnRule(name="key", kind="str", required=True, allow_null=False),
            ColumnRule(name="instr_short", kind="str", required=False, allow_null=True),
            ColumnRule(name="isin", kind="str", required=False, allow_null=True),
            ColumnRule(name="class", kind="str", required=True, allow_null=False),
            ColumnRule(name="mat_date", kind="date", required=False, allow_null=True),
            ColumnRule(name="last_trade_date", kind="date", required=False, allow_null=True),
            ColumnRule(name="operdate", kind="date", required=False, allow_null=True),
            ColumnRule(name="actualdate", kind="date", required=False, allow_null=True),
            ColumnRule(name="cur", kind="str", required=False, allow_null=True),
            ColumnRule(name="lot", kind="positive_int", required=True, allow_null=False),
            ColumnRule(name="step_price", kind="float", required=False, allow_null=True),
            ColumnRule(name="go_buy", kind="float", required=False, allow_null=True),
            ColumnRule(name="go_sell", kind="float", required=False, allow_null=True),
            ColumnRule(name="option_type", kind="str", required=False, allow_null=True),
        ],
    },
)


def _calc_krs_metric(clean_tables: dict[str, pd.DataFrame]) -> float:
    prf_df = clean_tables.get("ads_tis_securities_portfolio_securities_prf")
    if prf_df is None or prf_df.empty or "amount" not in prf_df.columns:
        return 0.0

    amounts = pd.to_numeric(
        prf_df["amount"]
        .astype(str)
        .str.strip()
        .str.replace("\u00a0", "", regex=False)
        .str.replace(" ", "", regex=False)
        .str.replace(",", ".", regex=False),
        errors="coerce",
    ).dropna()

    return float(amounts.sum()) if not amounts.empty else 0.0


def _build_report_df(metric_value: float) -> pd.DataFrame:
    row = {
        "Метрика": "Суммарный объём портфеля ценных бумаг (по чистым строкам)",
        "Значение": round(metric_value, 2),
        "Ед. изм.": "руб.",
    }
    report = pd.DataFrame([row])
    for col in REPORT_COLUMNS:
        if col not in report.columns:
            report[col] = ""
    return report[REPORT_COLUMNS]


def process_krs_load(
    process_id: str,
    tables: dict[str, pd.DataFrame],
    log_callback: Callable[[str, str], None] | None = None,
) -> ServiceOutput:
    results, validation_logs, status, error_message = validate_service_tables(
        process_id=process_id,
        service_name="krs_load",
        tables=tables,
        config=KRS_CONFIG,
        log_callback=log_callback,
    )

    clean_tables: dict[str, pd.DataFrame] = {r.table_name: r.clean_df for r in results}
    quarantine_tables: dict[str, pd.DataFrame] = {r.table_name: r.quarantine_df for r in results}

    total_rows = sum(r.total_rows for r in results)
    valid_rows = sum(r.valid_rows for r in results)
    rejected_rows = sum(r.rejected_rows for r in results)
    metric_value = _calc_krs_metric(clean_tables)
    report_df = _build_report_df(metric_value=metric_value)

    return ServiceOutput(
        service_name="krs_load",
        status=status,
        report_df=report_df,
        clean_tables=clean_tables,
        quarantine_tables=quarantine_tables,
        total_rows=total_rows,
        valid_rows=valid_rows,
        rejected_rows=rejected_rows,
        logs=validation_logs,
        error_message=error_message,
    )