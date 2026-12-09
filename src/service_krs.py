from __future__ import annotations

import pandas as pd

from src.models import REPORT_COLUMNS, ServiceOutput, TableSchemaConfig
from src.validator import validate_service_tables

PRF_COLS = [
    "rec_num",
    "ucr_subject_id",
    "isin",
    "report_date",
    "issuer",
    "volume",
    "amount",
    "currency",
    "odsprocessed_dt",
    "odseffective_from_dt",
]

OPT_COLS = [
    "key",
    "instr_short",
    "isin",
    "class",
    "mat_date",
    "last_trade_date",
    "operdate",
    "actualdate",
    "cur",
    "lot",
    "step_price",
    "go_buy",
    "go_sell",
    "option_type",
]


def _detect_krs_source_id(table_name: str) -> int:
    name = table_name.lower()
    if "securities_prf" in name or "portfolio" in name:
        return 1
    if "olb_rtscontract" in name or "rtscontract" in name:
        return 4
    if name.startswith("olb_"):
        return 4
    return 0


def _validate_krs_business_rules(
    table_name: str,
    source_id: int,
    df: pd.DataFrame,
    missing_masks: dict[str, pd.Series],
) -> dict[int, list[str]]:
    errors: dict[int, list[str]] = {}
    if source_id == 4 and "class" in df.columns and "option_type" in df.columns:
        is_option = df["class"].astype(str).str.strip().str.lower().str.contains("опцион", na=False)
        opt_missing = missing_masks.get(
            "option_type",
            df["option_type"].isna() | (df["option_type"].astype(str).str.strip() == ""),
        )
        for idx in df.index[is_option & opt_missing]:
            errors.setdefault(idx, []).append("пропуск 'option_type' для контракта класса Опцион")
    return errors


KRS_CONFIG = TableSchemaConfig(
    expected_columns={
        "ads_tis_securities_portfolio_securities_prf": PRF_COLS,
        "olb_rtscontract": OPT_COLS,
    },
    critical_columns={
        "ads_tis_securities_portfolio_securities_prf": {"isin", "report_date", "amount"},
        "olb_rtscontract": {"key", "class", "lot"},
    },
    source_titles={
        1: "Портфель ценных бумаг (source_1)",
        4: "Контракты РТС / ОЛБ (source_4)",
    },
    column_kinds_by_table={
        "ads_tis_securities_portfolio_securities_prf": {
            "isin": "isin",
            "report_date": "date",
            "amount": "float",
            "volume": "float",
            "currency": "currency",
            "odsprocessed_dt": "date",
            "odseffective_from_dt": "date",
        },
        "olb_rtscontract": {
            "key": "str",
            "class": "str",
            "lot": "positive_int",
            "mat_date": "date",
            "last_trade_date": "date",
            "operdate": "date",
            "actualdate": "date",
            "cur": "currency",
            "step_price": "float",
            "go_buy": "float",
            "go_sell": "float",
            "option_type": "str",
        },
    },
    strictly_positive_cols={"lot"},
    extra_row_validator=_validate_krs_business_rules,
)


def _calc_krs_metric(clean_tables: dict[str, pd.DataFrame], logs: list[str]) -> float:
    prf_df = None
    for name, df in clean_tables.items():
        if "ads_tis_securities_portfolio_securities_prf" in name.lower():
            prf_df = df
            break

    if prf_df is None or prf_df.empty or "amount" not in prf_df.columns:
        logs.append("[WARN] [krs_load] Таблица securities_prf отсутствует или пуста, метрика объёма = 0.0")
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

    return round(float(amounts.sum()), 2) if not amounts.empty else 0.0


def _build_report_df(
    total_rows: int,
    valid_rows: int,
    rejected_rows: int,
    metric_value: float,
) -> pd.DataFrame:
    rows = [
        {"Метрика": "krs_load: Всего проверено строк", "Значение": int(total_rows), "Ед. изм.": "шт."},
        {"Метрика": "krs_load: Валидных строк", "Значение": int(valid_rows), "Ед. изм.": "шт."},
        {"Метрика": "krs_load: Отбраковано строк", "Значение": int(rejected_rows), "Ед. изм.": "шт."},
        {
            "Метрика": "krs_load: Суммарный объём портфеля ЦБ (securities_prf)",
            "Значение": float(metric_value),
            "Ед. изм.": "RUB",
        },
    ]
    return pd.DataFrame(rows, columns=REPORT_COLUMNS)


def process_krs_load(
    process_id: str,
    tables: dict[str, pd.DataFrame],
) -> ServiceOutput:
    results, logs, status, error_message = validate_service_tables(
        process_id=process_id,
        service_name="krs_load",
        tables=tables,
        config=KRS_CONFIG,
        source_detector=_detect_krs_source_id,
    )

    clean_tables = {r.table_name: r.clean_df for r in results}
    quarantine_tables = {r.table_name: r.quarantine_df for r in results}

    total_rows = sum(r.total_rows for r in results)
    valid_rows = sum(r.valid_rows for r in results)
    rejected_rows = sum(r.rejected_rows for r in results)
    metric_value = _calc_krs_metric(clean_tables, logs)
    report_df = _build_report_df(total_rows, valid_rows, rejected_rows, metric_value)

    return ServiceOutput(
        service_name="krs_load",
        status=status,
        report_df=report_df,
        clean_tables=clean_tables,
        quarantine_tables=quarantine_tables,
        total_rows=total_rows,
        valid_rows=valid_rows,
        rejected_rows=rejected_rows,
        logs=logs,
        error_message=error_message,
    )