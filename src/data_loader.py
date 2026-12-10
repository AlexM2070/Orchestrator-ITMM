import pandas as pd
import os

def load_service_data(service_name: str) -> dict[str, pd.DataFrame]:

    current_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(current_dir)
    base_path = os.path.join(project_root, "data", service_name)

    tables = {}

    if not os.path.exists(base_path):
        print(f"[ОШИБКА] Папка {base_path} не найдена!")
        return tables

    for root, dirs, files in os.walk(base_path):
        for filename in files:
            # Нас интересуют только CSV-файлы (игнорируем скрытые файлы вроде .DS_Store)
            if filename.endswith(".csv"):
                file_path = os.path.join(root, filename)
                table_name = os.path.splitext(filename)[0]

                try:
                    # Читаем CSV с автоопределением разделителя (запятая, табуляция, точка с запятой)
                    df = pd.read_csv(file_path, sep=None, engine='python')
                    tables[table_name] = df
                    print(f"  [OK] Загружена таблица: {table_name} (из {file_path})")
                except Exception as e:
                    print(f"  [ОШИБКА] Не удалось прочитать {file_path}: {e}")

    return tables

def save_service_layers(process_id: str, service_name: str, clean: pd.DataFrame,
                        quarantine: pd.DataFrame, output_root: str = "output",
                        log_callback=None) -> dict[str, str]:
    """
    Args:
        process_id: Идентификатор процесса (для уникальности папки).
        service_name: Название сервиса.
        clean: DataFrame с очищенными данными.
        quarantine: DataFrame с отбракованными данными.
        output_root: Корневая директория для сохранения.
        log_callback: Функция для логирования (например, print).
    Returns:
        Словарь с путями к сохраненным файлам: {"clean": path, "quarantine": path}.
    """

    if log_callback is None:
        log_callback = print


    target_dir = os.path.join(output_root, process_id, service_name)

    os.makedirs(target_dir, exist_ok=True)

    saved_paths = {}

    clean_path = os.path.join(target_dir, f"{service_name}_clean.csv")
    try:
        clean.to_csv(clean_path, index=False, encoding='utf-8')
        saved_paths["clean"] = clean_path
        log_callback(f"[OK] Чистые данные сохранены: {clean_path}")
    except Exception as e:
        log_callback(f"[ОШИБКА] Не удалось сохранить clean данные: {e}")

    if quarantine is not None and not quarantine.empty:
        quarantine_path = os.path.join(target_dir, f"{service_name}_quarantine.csv")
        try:
            quarantine.to_csv(quarantine_path, index=False, encoding='utf-8')
            saved_paths["quarantine"] = quarantine_path
            log_callback(f"[OK] Карантин сохранен: {quarantine_path}")
        except Exception as e:
            log_callback(f"[ОШИБКА] Не удалось сохранить quarantine данные: {e}")
    else:
        log_callback("[INFO] Карантин пуст, файл не создан.")

    return saved_paths
