from __future__ import annotations

import argparse
import shutil
from pathlib import Path

# Импортируем LogLevel из контрактов, чтобы не нарушать типизацию
try:
    from src.models import LogLevel
except ImportError:
    from typing import Literal

    LogLevel = Literal["INFO", "WARN", "ERROR"]


def reset_work_data(source_dir: str = "data", work_dir: str = "data_work") -> str:
    """
    Полностью очищает work_dir и копирует туда эталон из source_dir.
    """
    src_path = Path(source_dir).resolve()
    work_path = Path(work_dir).resolve()

    if not src_path.exists() or not src_path.is_dir():
        return f"ОШИБКА: Исходная папка '{source_dir}' не найдена."

    # Очищаем рабочую папку, если она есть
    if work_path.exists():
        try:
            shutil.rmtree(work_path)
        except Exception as exc:
            return f"ОШИБКА при очистке '{work_dir}': {exc}. Закройте файлы, если они открыты в Excel."

    # Копируем эталон
    try:
        shutil.copytree(src_path, work_path)
    except Exception as exc:
        return f"ОШИБКА при копировании из '{source_dir}' в '{work_dir}': {exc}"

    # Считаем количество скопированных файлов
    file_count = sum(1 for _ in work_path.rglob("*") if _.is_file())
    return f"УСПЕХ: Рабочая папка '{work_dir}' восстановлена из '{source_dir}' ({file_count} файлов)."


def list_scenarios() -> dict[str, str]:
    """Возвращает словарь доступных сценариев поломок."""
    return {
        "bad_values_rr": "Портит trade_date и npv_base в livetrades (rr_calc) -> ожидаем WARNING.",
        "bad_values_krs": "Портит isin и volume в securities_prf (krs_load) -> ожидаем WARNING.",
        "bad_option_type": "Очищает option_type у опционов в olb_rtscontract (krs_load) -> ожидаем WARNING.",
        "missing_critical_col": "Удаляет колонку npv_base из livetrades -> ожидаем FAILED (схема).",
        "broken_csv": "Записывает битые байты в CSV (krs_load) -> ожидаем FAILED (чтение).",
    }


def inject_fault(scenario: str, work_dir: str = "data_work") -> str:
    """
    Вносит дефект в рабочую копию данных.
    Если data_work не существует, сначала вызывает reset_work_data().
    """
    work_path = Path(work_dir).resolve()

    # Если рабочей папки нет — создаём её
    if not work_path.exists():
        msg = reset_work_data(work_dir=work_dir)
        if not msg.startswith("УСПЕХ"):
            return f"Не удалось подготовить рабочую папку. {msg}"

    try:
        if scenario == "bad_values_rr":
            return _scenario_bad_values_rr(work_path)
        elif scenario == "bad_values_krs":
            return _scenario_bad_values_krs(work_path)
        elif scenario == "bad_option_type":
            return _scenario_bad_option_type(work_path)
        elif scenario == "missing_critical_col":
            return _scenario_missing_critical_col(work_path)
        elif scenario == "broken_csv":
            return _scenario_broken_csv(work_path)
        else:
            return f"ОШИБКА: Неизвестный сценарий '{scenario}'. Доступные: {list(list_scenarios().keys())}"
    except FileNotFoundError as exc:
        return f"ОШИБКА: Не найден файл для поломки. {exc}"
    except Exception as exc:
        return f"ОШИБКА при выполнении сценария '{scenario}': {exc}"


# --- Вспомогательные функции ---

def _read_csv_lines(file_path: Path) -> list[str]:
    """Читает файл с учетом BOM (utf-8-sig)."""
    return file_path.read_text(encoding="utf-8-sig").splitlines()


def _write_csv_lines(file_path: Path, lines: list[str]) -> None:
    """Записывает файл, сохраняя корректную кодировку."""
    file_path.write_text("\n".join(lines), encoding="utf-8-sig")


# --- Внутренние функции сценариев ---

def _scenario_bad_values_rr(work_path: Path) -> str:
    """Портит значения в livetrades (разделитель '$')."""
    target_file = next(work_path.rglob("*livetrades*.csv"), None)
    if not target_file:
        return "ОШИБКА: Файл *livetrades*.csv не найден."

    lines = _read_csv_lines(target_file)
    if len(lines) < 2:
        return "ОШИБКА: Файл livetrades слишком мал."

    # В файле разделитель '$'. Ищем индексы колонок.
    header = lines[0].split("$")
    clean_header = [col.strip('" \'').lower() for col in header]

    try:
        trade_date_idx = clean_header.index("trade_date")
        npv_base_idx = clean_header.index("npv_base")
    except ValueError:
        return "ОШИБКА: Не найдены нужные колонки в заголовке livetrades."

    # Портим первую строку с данными
    parts = lines[1].split("$")
    if len(parts) > max(trade_date_idx, npv_base_idx):
        parts[trade_date_idx] = '"BAD_DATE"'
        parts[npv_base_idx] = '"not_a_number"'
        lines[1] = "$".join(parts)

    _write_csv_lines(target_file, lines)
    return f"УСПЕХ: В {target_file.name} внесены bad_values (trade_date, npv_base)."


def _scenario_bad_values_krs(work_path: Path) -> str:
    """Портит значения в securities_prf (разделитель ';')."""
    target_name = "ads_tis_securities_portfolio_securities_prf.csv"
    target_file = next(work_path.rglob(target_name), None)
    if not target_file:
        return f"ОШИБКА: Файл {target_name} не найден."

    lines = _read_csv_lines(target_file)
    if len(lines) < 2:
        return "ОШИБКА: Файл securities_prf слишком мал."

    header = lines[0].split(";")
    clean_header = [col.strip('" \'').lower() for col in header]

    try:
        isin_idx = clean_header.index("isin")
        # Ищем именно "volume", чтобы случайно не зацепить "volume_pzt..."
        volume_idx = next(i for i, col in enumerate(clean_header) if col == "volume")
    except (ValueError, StopIteration):
        return "ОШИБКА: Не найдены колонки isin или volume в securities_prf."

    parts = lines[1].split(";")
    if len(parts) > max(isin_idx, volume_idx):
        parts[isin_idx] = '"INVALID_ISIN_123"'
        parts[volume_idx] = '"-99.99"'
        lines[1] = ";".join(parts)

    _write_csv_lines(target_file, lines)
    return f"УСПЕХ: В {target_name} внесены bad_values (isin, volume)."


def _scenario_bad_option_type(work_path: Path) -> str:
    """Очищает option_type у опционов в olb_rtscontract (разделитель ';')."""
    target_file = next(work_path.rglob("*olb_rtscontract*.csv"), None)
    if not target_file:
        return "ОШИБКА: Файл *olb_rtscontract*.csv не найден."

    lines = _read_csv_lines(target_file)
    if len(lines) < 2:
        return "ОШИБКА: Файл olb_rtscontract слишком мал."

    header = lines[0].split(";")
    clean_header = [col.strip('" \'').lower() for col in header]

    try:
        class_idx = clean_header.index("class")
        option_type_idx = clean_header.index("option_type")
    except ValueError:
        return "ОШИБКА: Не найдены колонки 'class' или 'option_type' в olb_rtscontract."

    modified_count = 0
    for i in range(1, len(lines)):
        parts = lines[i].split(";")
        if len(parts) > max(class_idx, option_type_idx):
            # Проверяем, есть ли в колонке class слово "опцион"
            class_val = parts[class_idx].lower()
            if "опцион" in class_val or "option" in class_val:
                # Затираем option_type
                parts[option_type_idx] = '""'
                lines[i] = ";".join(parts)
                modified_count += 1
                if modified_count >= 3:  # Портим только 3 строки для наглядности
                    break

    if modified_count == 0:
        return "ПРЕДУПРЕЖДЕНИЕ: Не найдено строк со словом 'опцион' в колонке class."

    _write_csv_lines(target_file, lines)
    return f"УСПЕХ: В {target_file.name} очищена колонка option_type у {modified_count} опционов."


def _scenario_missing_critical_col(work_path: Path) -> str:
    """Удаляет колонку npv_base из livetrades."""
    target_file = next(work_path.rglob("*livetrades*.csv"), None)
    if not target_file:
        return "ОШИБКА: Файл *livetrades*.csv не найден."

    lines = _read_csv_lines(target_file)
    if not lines:
        return "ОШИБКА: Файл пуст."

    header = lines[0].split("$")
    clean_header = [col.strip('" \'').lower() for col in header]

    try:
        idx = clean_header.index("npv_base")
    except ValueError:
        return "ОШИБКА: Колонка npv_base не найдена в заголовке."

    new_lines = []
    for line in lines:
        parts = line.split("$")
        if len(parts) > idx:
            del parts[idx]
        new_lines.append("$".join(parts))

    _write_csv_lines(target_file, new_lines)
    return f"УСПЕХ: Из {target_file.name} удалена колонка npv_base."


def _scenario_broken_csv(work_path: Path) -> str:
    """Записывает битые байты в один из CSV (KRS)."""
    target_file = next(work_path.rglob("krs_load/*.csv"), None)
    if not target_file:
        return "ОШИБКА: Не найдено ни одного CSV в krs_load для поломки."

    # Записываем бинарный мусор, который вызовет UnicodeDecodeError
    target_file.write_bytes(b"\xff\xfe\x00\x00InvalidUTF8AndGarbage\xff\xfe")
    return f"УСПЕХ: Файл {target_file.name} испорчен бинарными байтами (broken_csv)."


# --- CLI ---

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Инжектор поломок для Оркестратора.")
    parser.add_argument("--scenario", type=str, help="Сценарий поломки.")
    parser.add_argument("--reset", action="store_true", help="Сбросить рабочую папку к эталону.")
    parser.add_argument("--list", action="store_true", help="Показать доступные сценарии.")

    args = parser.parse_args()

    if args.list:
        print("Доступные сценарии:")
        for k, v in list_scenarios().items():
            print(f"  {k}: {v}")
    elif args.reset:
        print(reset_work_data())
    elif args.scenario:
        print(inject_fault(args.scenario))
    else:
        parser.print_help()