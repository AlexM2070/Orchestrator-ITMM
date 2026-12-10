from __future__ import annotations

import pandas as pd

from src.models import REPORT_COLUMNS, ServiceOutput, TableSchemaConfig
from src.validator import validate_service_tables


F0409634_COLS = """
    adb_id adb_update_timestamp pos_date cur_name cur_code cb_rate
    balance_position_cur deriv_position_cur reserve_position_cur
    bal_total_cap_prc bal_total_limit urg_pfi_curr urg_other_curr
    urg_h_risk_curr urg_insgn_curr ovp_total_cap_prc ovp_total_limit
    capital ovp_base_cap_curr ovp_msfo_corr_curr corr_base_cap_curr
    ovp_main_cap_curr corr_main_cap_curr ovp_own_cap_curr corr_own_cap_curr
    insertdate
""".split()

ALLCURVES_COLS = """
    batch_ref rep_part_num value_date itemtype source name quotetype date
    ask bid mid close low high last isin bb_unique reuters oper_date
""".split()

LIVETRADES_COLS = """
    batch_ref rep_part_num value_date trade_id product_id product_type
    product_extendedtype product_subtype tradestatus quantity book
    trade_date book_legal_entity vtb_pricername counterparty_short_name
    maturity_date trade_currency notional_currency product_description
    trade_keyword_sourcesystemid npv npv_base oper_date
""".split()

MORTAGE_COLS = """
    batch_ref rep_part_num value_date position_date calypso_id
    amortization_date amortization_contractual amortization_modelled
    oper_date processed_ts
""".split()

SECURITIES_COLS = """
    batch_ref rep_part_num value_date position_id book product_type
    product_code_isin product_code_bb_unique position_quantity
    product_description trade_currency vtb_nominal current_notional
    quote_name contract_size contract_expiry contract_exchange contract_name
    amortizing_structure counterparty_short_name maturity_date
    underlying_product_code_isin processing_org_short_name trade_settle_date
    vtb_strike vtb_underlying_quotetype vtb_future_contract_ctd_isin
    vtb_future_contract_ctd_maturity_date vtb_future_contract_ctd_current_rate
    settle_cur underlying_security vtb_bond_coupon_type
    vtb_bond_coupon_next_change_date vtb_bond_nearest_offer_date
    vtb_bond_nearest_offer_type issuer_attr_inn issuer_attr_siebel_code
    issuer_attr_ogress_code issuer vtb_mdi_usage_dis vtb_mdi_usage_for
    vtb_mdi_usage_vol vtb_cb_assets vtb_cb_liabilities
    vtb_commodity_resetquotename trade_price vtb_sg_ctd_factor
    vtb_underlying_price is_buy_sell security_name issuer_full_name
    book_legal_entity quantity current_face_value nominal
    pricer_price_bid_vd coupon coupon_frequency coupon_type next_coupon_date
    vtb_underlying_quotename pricer_price_ask_vd oper_date processed_ts
    partition_val
""".split()

CBONDS_STOCKS_COLS = """
    id announced_volume begin_circulation_micex blue_chips currency
    emitent_id emitent_inn emitent_name_eng emitent_name_rus
    end_circulation_micex free_float isin join_other join_other_date
    join_other_id kind_id kod_micex micex nominal_price number_of_emission
    state_reg_number stock_full_name_eng stock_full_name_rus
    stock_name_eng stock_name_rus updating_date date_of_registration
    conversion_ratio row_hash operdate country_id country_name_eng
    country_name_rus country_region_id country_subregion_id created_at
    currency_name cusip depositary_emitents_id description_eng
    description_rus emitent_full_name_eng emitent_full_name_rus emitent_lei
    emitent_registration_country_eng emitent_registration_country_id
    emitent_registration_country_rus innovation_sector_begin_date
    innovation_sector_end_date innovation_sector_flag sedol
    source_created_at source_updated_at underlying_stocks_full_id wkn cfi
    cbr_code
""".split()

CBONDS_EMISSIONS_COLS = """
    all_bond_types announced_volume_new bbgid bbgid_ticker bbgid_144a
    bbgid_composite bond_type cfi_code cfi_code_144a convertable
    coupon_type_id cupon_eng cupon_period cupon_rus currency_id
    currency_name cusip_144a cusip_regs date_of_end_placing
    date_of_start_circulation date_of_start_placing document_eng
    document_rus early_redemption_date emission_cupon_basis_id
    emission_cupon_basis_title emission_emitent_id emitent_country
    emitent_country_region_id emitent_country_subregion_id emitent_id
    emitent_name_eng emitent_name_rus eurobonds_nominal floating_rate
    formal_emitent_id for_qualified_investors guaranteed_bonds guarantor_id
    guarantor_name_eng id indexation_eng indexation_rus integral_multiple
    isin_code isin_code_144a isin_code_3 kind_id kind_name_eng kind_name_rus
    margin maturity_date micex_shortname mortgage_bonds nominal_price
    number_of_emission number_of_emission_eng offert_date
    outstanding_nominal_price perpetual placed_volume precision_emission
    reference_rate_id registration_date remaining_outstand_amount
    restructing restructing_date secured_debt sedol settlement_date
    state_reg_number status_id structured_note subkind_id subordinated_debt
    update_time updating_date vid_id agents_eng agents_rus
    amortization_schedule_eng auction_type_id auction_type_name_eng
    auction_type_name_rus bond_class bond_issue_form
    bond_issue_form_name_eng bond_issue_form_name_rus bond_rank
    bond_rank_name_eng bond_rank_name_rus book_closing_date book_opening_date
    cbrf_listing_lombard_last_date_date cdo_bond common_code
    common_code_144a conversion_date convertible_until convert_cond_eng
    convert_cond_rus coupon_type_name_eng coupon_type_name_rus cup
    curr_coupon_date curr_coupon_rate curr_coupon_sum cutoff_price
    cutoff_yield dcc_code dcc_code_144a decision_date delay_days
    dual_currency_bond emission_cbr_code emission_coupon_rate
    emission_wkn_code emission_wkn_code_144a emitent_adress_eng
    emitent_adress_rus emitent_branch_id emitent_branch_name_eng
    emitent_branch_name_rus emitent_country_name_eng emitent_country_name_rus
    emitent_email emitent_full_name_eng emitent_full_name_rus emitent_inn
    emitent_inn_ua emitent_maxratings_msf_foreign_currency
    emitent_maxratings_msf_local_currency emitent_phone emitent_reg_form_id
    emitent_reg_form_name_eng emitent_reg_form_name_rus emitent_site_eng
    emitent_site_rus emitent_type emitent_type_name_eng emitent_type_name_rus
    first_coupon_end floor foreign_bond formal_emitent_branch_id
    formal_emitent_country formal_emitent_name_eng formal_emitent_name_rus
    formal_emitent_reg_form_id formal_emitent_type geography_breakdown_eng
    gov_program_registration_date gov_program_state_reg_number green_bonds
    has_default has_tap_issue high_coupon_guidance high_yield_guidance
    income_of_primary_placing indexation_type indexation_type_name_eng
    indexation_type_name_rus initial_placement_volume initial_premium
    investors_type_eng investors_type_rus issue_form_id
    issue_form_name_eng issue_form_name_rus lock_up low_coupon_guidance
    low_yield_guidance maturity_period_initial more_eng more_rus ndc_code
    next_replacing_amount next_replacing_date nkd_calc_types_id
    nkd_calc_types_name_eng nkd_calc_types_name_rus number_of_emission_rus
    number_of_trades_on_issue_date offert_date_call offert_date_put
    offert_eng offert_rus order_book outstanding_volume
    payment_currency_id payment_currency_name pik placed_volume_new
    placing_type_id placing_type_name_eng placing_type_name_rus
    price_of_primary_placing private_issue private_offering_id
    private_offering_name_eng private_offering_name_rus purpose_eng
    qgc_rewrite_type rating_emission_1055 rating_emission_1055_date
    rating_emission_1070 rating_emission_1070_date rating_emission_2512
    rating_emission_2512_date rating_emitent_foreign_1055
    rating_emitent_foreign_1055_date rating_emitent_foreign_1070
    rating_emitent_foreign_1070_date rating_emitent_foreign_2512
    rating_emitent_foreign_2512_date rating_emitent_national_1055
    rating_emitent_national_1055_date rating_emitent_national_1070
    rating_emitent_national_1070_date rating_emitent_national_2512
    rating_emitent_national_2512_date redemption_linked redemption_price
    reference_rate_name_eng reference_rate_name_rus reg_s
    report_registration_date restructing_more_eng restructing_more_rus
    resumption_date retail_bond securitisation serial_of_emission
    serial_of_emission_eng settlement_duration show_ru spread_mid_swaps
    spread_us_treasures sp_category_id sp_category_name_eng sp_type_id
    sp_type_name_eng ss_current_trading_grounds ss_tg_countries
    ss_tg_qlists ss_trading_grounds status_issue_form
    status_issue_form_name_eng status_issue_form_name_rus status_name_eng
    status_name_rus subkind_name_eng subkind_name_rus sukuk_bond
    suspension_date trace_eligible_securites tradings_duration
    tradings_indicative_price tradings_maxdate tradings_yield_effect
    trading_grounds_full_eng trading_grounds_full_rus
    trading_ground_name_eng trading_ground_name_rus underlying_class_id
    underlying_class_name_eng underlying_instrument_code underlying_ticker
    usd_volume variable_rate_type_id vid_name_eng vid_name_rus operdate
    row_hash
""".split()


def _detect_rr_source_id(table_name: str) -> int:
    name = table_name.lower()
    if "f0409634" in name:
        return 1
    if "allcurvesquotes" in name or "securities_positions" in name:
        return 2
    if "cbonds_emissions" in name or "cbonds_stocks" in name:
        return 3
    if "livetrades" in name or "mortage_amortization" in name or "mortgage_amortization" in name:
        return 4
    return 0


RR_CONFIG = TableSchemaConfig(
    expected_columns={
        "f0409634": F0409634_COLS,
        "allcurvesquotes": ALLCURVES_COLS,
        "livetrades": LIVETRADES_COLS,
        "mortage_amortization": MORTAGE_COLS,
        "securities_positions": SECURITIES_COLS,
        "cbonds_emissions": CBONDS_EMISSIONS_COLS,
        "cbonds_stocks": CBONDS_STOCKS_COLS,
    },
    critical_columns={
        "f0409634": {"adb_id", "pos_date", "cur_name", "cur_code", "insertdate"},
        "allcurvesquotes": {"batch_ref", "value_date", "name", "date", "oper_date"},
        "livetrades": {
            "batch_ref", "value_date", "trade_id", "product_id", "trade_date",
            "trade_currency", "npv", "npv_base", "oper_date",
        },
        "mortage_amortization": {
            "batch_ref", "value_date", "calypso_id", "amortization_date", "oper_date",
        },
        "securities_positions": {
            "value_date", "position_id", "book", "product_type", "position_quantity",
            "trade_currency", "oper_date", "processed_ts",
        },
        "cbonds_stocks": {
            "id", "isin", "currency", "emitent_id", "stock_name_eng", "operdate",
        },
        "cbonds_emissions": {
            "id", "isin_code", "currency_id", "emitent_id", "operdate", "row_hash",
        },
    },
    source_titles={
        1: "Источник 1 (ОВП)",
        2: "Источник 2 (Calypso marketdata)",
        3: "Источник 3 (cbonds)",
        4: "Источник 4 (Calypso livetrades)",
    },
    column_kinds_by_table={
        "f0409634": {
            "adb_id": "int", 
            "pos_date": "date", 
            "cur_name": "str", 
            "cur_code": "str", 
            "insertdate": "date",
            "cb_rate": "float", 
            "balance_position_cur": "float", 
            "deriv_position_cur": "float", 
            "reserve_position_cur": "float",
        },
        "allcurvesquotes": {
            "value_date": "date", 
            "date": "date", 
            "oper_date": "date", 
            "isin": "isin"
        },
        "livetrades": {
            "trade_id": "int", 
            "product_id": "int", 
            "trade_date": "date", 
            "maturity_date": "date", 
            "trade_currency": "currency", 
            "notional_currency": "currency", 
            "npv": "float", 
            "npv_base": "float", 
            "quantity": "float", 
            "oper_date": "date"
        },
        "mortage_amortization": {
            "calypso_id": "int", 
            "amortization_date": "date", 
            "amortization_contractual": "float", 
            "amortization_modelled": "float", 
            "oper_date": "date", 
            "processed_ts": "date"
        },
        "securities_positions": {
            "position_id": "int", 
            "position_quantity": "float", 
            "trade_currency": "currency", 
            "product_code_isin": "isin", 
            "vtb_mdi_usage_vol": "str",  
            "oper_date": "date", 
            "processed_ts": "date"
        },
        "cbonds_stocks": {
            "id": "int", 
            "currency": "str", 
            "emitent_id": "int", 
            "isin": "str",  
            "operdate": "date"
        },
        "cbonds_emissions": {
            "id": "int", 
            "isin_code": "isin", 
            "isin_code_144a": "isin", 
            "currency_id": "int", 
            "emitent_id": "int", 
            "operdate": "date", 
            "row_hash": "str",
            "curr_coupon_date": "str", 
            "number_of_emission": "str",  
        }
    },
    strictly_positive_cols=set(), 
)


def _calc_rr_metric(clean_tables: dict[str, pd.DataFrame], logs: list[str]) -> float:
    target_df = None
    for name, df in clean_tables.items():
        if "livetrades" in name.lower():
            target_df = df
            break

    if target_df is None or target_df.empty or "npv_base" not in target_df.columns:
        logs.append("[WARN] [rr_calc] Таблица livetrades отсутствует или пуста, метрика NPV = 0.0")
        return 0.0

    npv_series = (
        target_df["npv_base"]
        .astype(str)
        .str.strip()
        .str.replace("\u00a0", "", regex=False)
        .str.replace(" ", "", regex=False)
        .str.replace(",", ".", regex=False)
    )
    
    npv_numeric = pd.to_numeric(npv_series, errors="coerce").dropna()
    return round(float(npv_numeric.sum()), 2) if not npv_numeric.empty else 0.0


def _build_report_df(
    total_rows: int, 
    valid_rows: int, 
    rejected_rows: int, 
    metric_value: float
) -> pd.DataFrame:
    rows = [
        {
            "Метрика": "rr_calc: Всего проверено строк", 
            "Значение": int(total_rows), 
            "Ед. изм.": "шт."
        },
        {
            "Метрика": "rr_calc: Валидных строк", 
            "Значение": int(valid_rows), 
            "Ед. изм.": "шт."
        },
        {
            "Метрика": "rr_calc: Отбраковано строк", 
            "Значение": int(rejected_rows), 
            "Ед. изм.": "шт."
        },
        {
            "Метрика": "rr_calc: Суммарный NPV сделок (livetrades)", 
            "Значение": float(metric_value), 
            "Ед. изм.": "RUB"
        },
    ]
    return pd.DataFrame(rows, columns=REPORT_COLUMNS)


def process_rr_calc(
    process_id: str,
    tables: dict[str, pd.DataFrame],
) -> ServiceOutput:
    results, logs, status, error_message = validate_service_tables(
        process_id=process_id,
        service_name="rr_calc",
        tables=tables,
        config=RR_CONFIG,
        source_detector=_detect_rr_source_id,
    )

    clean_tables = {r.table_name: r.clean_df for r in results}
    quarantine_tables = {r.table_name: r.quarantine_df for r in results}

    total_rows = sum(r.total_rows for r in results)
    valid_rows = sum(r.valid_rows for r in results)
    rejected_rows = sum(r.rejected_rows for r in results)
    
    metric_value = _calc_rr_metric(clean_tables, logs)
    report_df = _build_report_df(
        total_rows, valid_rows, rejected_rows, metric_value
    )

    return ServiceOutput(
        service_name="rr_calc",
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