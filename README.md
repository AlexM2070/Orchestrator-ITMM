# Orchestrator-ITMM

Репозиторий команды 3 для разработки оркестратора по кейсу №2.

## Обзор

Учебный проект централизованного локального оркестратора пайплайнов данных на Python. Система координирует работу двух расчётных микросервисов:

1. **`rr_calc`** — оперативный расчёт пруденциального рыночного риска (4 источника, 7 CSV-таблиц).
2. **`krs_load`** — расчёт контрагентской кредитной экспозиции / КРС (4 источника, 10 таблиц).

## Целевая архитектура и путь данных

```text
сырые файлы (raw) → проверка и сортировка (clean / quarantine) → простой расчёт (mart) → запись истории в SQLite
```

Путь данных в проекте:

```text
data/                              # эталонные сырые данные (Участник 1)
data_work/                         # рабочая копия данных, в которую инжектор поломок вносит дефекты
  └── <service>/                   #   (генерируется, в git не хранится)
output/<process_id>/<service>/     # слои прогона (генерируются, в git не хранятся)
  ├── clean/                       #   валидные строки после проверки
  └── quarantine/                  #   отбракованные строки (+ source_row_num, error_reason)
mart (отчёт)                       # сводный DataFrame с колонками REPORT_COLUMNS, показывается в UI
db/orchestrator.db                 # история прогонов пайплайна и запусков сервисов (SQLite)
```

Сервисы читают данные из `data_work/`, если эта папка существует, иначе — из `data/`.

## Основные возможности

* **Параллельный запуск сервисов** через `concurrent.futures.ThreadPoolExecutor` (по потоку на сервис); пайплайн выполняется в фоновом потоке, окно `CustomTkinter` не зависает.
* **Политика ошибок `PIPELINE_POLICY`**: `max_retries` — повторная попытка при неожиданном исключении чтения/обработки, `retry_delay_sec` — пауза между попытками, `fail_fast` — при `True` падение одного сервиса отменяет запуск остальных. Бизнес-/схемные ошибки (статус `FAILED` в `ServiceOutput`) повторно не прогоняются.
* **Три итоговых статуса прогона**: `SUCCESS` (все сервисы успешны), `WARNING` (есть предупреждения/отбраковки), `FAILED` (хотя бы один сервис упал).
* **Сквозная трассировка (Data Lineage)**: уникальный `process_id` вида `PROC-YYYYMMDD-HHMMSS-XXXXXX` на каждый прогон; слои сохраняются в `output/<process_id>/`.
* **История запусков в SQLite**: карточки прогонов (`pipeline_runs`) и сервисов (`service_runs`) в `db/orchestrator.db`, отображаются в UI.
* **Отказ от парсинга логов**: статус, счётчики строк, витрина и слои берутся только из объекта `ServiceOutput`.

## Структура проекта

```text
Orchestrator-ITMM/
├── data/                        # эталонные сырые CSV (Участник 1)
├── data_work/                   # рабочая копия данных + дефекты (генерируется)
├── output/                      # слои clean / quarantine по прогонам (генерируется)
├── db/orchestrator.db           # локальная БД SQLite с историей (генерируется)
├── scripts/
│   └── fault_injector.py        # инжектор неисправностей и сброс рабочих данных (Участник 1)
├── src/
│   ├── __init__.py
│   ├── models.py                # единые контракты данных (dataclass'ы, Literal, REPORT_COLUMNS)
│   ├── storage.py               # слой хранения истории в SQLite (Участник 6)
│   ├── data_loader.py           # чтение raw и сохранение слоёв clean/quarantine (Участник 2)
│   ├── validator.py             # общий модуль проверки таблиц по паспортам (Участники 3 и 4)
│   ├── service_rr.py            # расчёт рыночного риска rr_calc (Участник 3)
│   ├── service_krs.py           # расчёт кредитной экспозиции krs_load (Участник 4)
│   └── dashboard.py             # графический интерфейс CustomTkinter (Участник 5)
├── .gitignore                   # исключения для Git (кэш, venv, data_work/, output/, db/, *.db)
├── pyproject.toml               # конфигурация линтера/форматтера ruff
├── requirements.txt             # список внешних зависимостей проекта
├── README.md                    # документация проекта
└── main.py                      # ядро оркестратора (Участник 6)
```

## Единые контракты данных (`src/models.py`)

| Контракт | Назначение |
| :--- | :--- |
| `ServiceStatus`, `FinalStatus`, `LogLevel` | `Literal`-типы статусов и уровней логов |
| `REPORT_COLUMNS = ["Метрика", "Значение", "Ед. изм."]` | Единый формат витрины (отчёта) |
| `TableSchemaConfig` | Паспорт таблицы, передаваемый в общий `validator.py` |
| `TableValidationResult` | Результат валидации одной таблицы (clean/quarantine, ошибки) |
| `ServiceOutput` | Возврат `process_rr_calc` / `process_krs_load` в `main.py` |
| `ServiceRunResult` | Карточка запуска сервиса для SQLite и UI |

## Хранилище истории (`src/storage.py`)

Локальная БД SQLite на стандартной библиотеке `sqlite3` (без ORM):

* Таблица `pipeline_runs`: `process_id`, `mode` (`all` / имя сервиса), `status`, `started_at`, `duration_sec`, `total_rejected_rows`, `error_message`.
* Таблица `service_runs`: `process_id`, `service_name`, `status`, `started_at`, `finished_at`, `duration_sec`, `tables_count`, `total_rows`, `valid_rows`, `rejected_rows`, `error_message`.
* Потокобезопасность: `threading.Lock()` + короткоживущие соединения на каждую операцию (сервисы выполняются параллельно).
* Публичные функции: `init_db`, `create_pipeline_run`, `finish_pipeline_run`, `save_service_run`, `get_pipeline_history`, `get_service_runs`.

---

## Установка и запуск

Требуется **Python 3.11+**.

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows (PowerShell)
source .venv/bin/activate     # macOS / Linux
pip install -r requirements.txt
python main.py
```

*(Windows PowerShell: при ошибке прав выполните `Set-ExecutionPolicy Unrestricted -Scope Process`.)*

## Демонстрация поломок и восстановления (`scripts/fault_injector.py`)

Участник 1 предоставляет инжектор неисправностей для демонстрации устойчивости пайплайна:

```python
reset_work_data(source_dir="data", work_dir="data_work")  # копирование эталонных данных в рабочую папку
list_scenarios()                                          # доступные сценарии поломок
inject_fault(scenario, work_dir="data_work")              # внесение дефекта в рабочие данные
```

Сценарий демонстрации:

1. `reset_work_data()` — подготовить чистые рабочие данные (пайплайн начинает читать `data_work/`).
2. `inject_fault("<сценарий>")` — внести поломку (битый файл, отсутствие критической колонки, мусорные значения).
3. Запустить `python main.py` и нажать кнопку запуска: сервис вернёт статус `WARNING`/`FAILED`, отбракованные строки попадут в `output/<process_id>/<service>/quarantine/`, история прогона — в `db/orchestrator.db`.
4. `reset_work_data()` — восстановить данные и показать успешный прогон.

Кнопки сценариев поломок также доступны в окне приложения (UI получает коллбэки через `fault_callbacks`).

## Распределение ролей в команде и контракты

Разработка ведётся параллельно по методологии **Contract-Driven Development**. Эталон контрактов — `src/models.py`.

| Роль | Зона ответственности (Файлы) | Контракт (Вход → Выход) |
| :--- | :--- | :--- |
| **Участник 1**<br>*Data Engineer* | `data/`, `data_work/`, `scripts/fault_injector.py` | `reset_work_data(...)`, `inject_fault(...)`, `list_scenarios()` |
| **Участник 2**<br>*Data Loader* | `src/data_loader.py`, `output/` | `load_service_data(service_name, data_root=None, log_callback=None) -> dict[str, pd.DataFrame]`; `save_service_layers(process_id, service_name, clean, quarantine, output_root="output", log_callback=None) -> dict[str, str]` |
| **Участники 3 и 4**<br>*ETL + Validator* | `src/validator.py`, `src/service_rr.py`, `src/service_krs.py` | `process_rr_calc(process_id, tables) -> ServiceOutput`; `process_krs_load(process_id, tables) -> ServiceOutput`; валидатор работает по `TableSchemaConfig` и возвращает `TableValidationResult` |
| **Участник 5**<br>*Frontend / UI* | `src/dashboard.py` | `OrchestratorUI(run_all_callback, service_callbacks, history_provider, fault_callbacks=None)` с методами `set_process_id`, `append_log(msg, level)`, `update_service_status`, `show_result_table`, `set_pipeline_status`, `refresh_history` |
| **Участник 6**<br>*Team Lead / Core* | `src/models.py`, `src/storage.py`, `main.py`, `.gitignore`, `README.md` | Контракты данных, SQLite-хранилище, параллельная оркестрация с политиками ошибок |

### Важные правила для разработчиков:

1. **Не меняйте контракты** (имена функций, сигнатуры, `Literal`-типы и имена полей `dataclass`'ов из `src/models.py`) без согласования с командой.
2. **Не переименовывайте папки и CSV-файлы** в `data/` без согласования с Участником 1.
3. Линтер/форматтер запускайте **только точечно на своих файлах** (`ruff check src/<ваш_модуль>.py`), не по всему репозиторию.
4. В git не должны попадать `data_work/`, `output/`, `db/`, `*.db`, `.venv/`, `__pycache__/` (исключения — в `.gitignore`).
