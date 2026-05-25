import os
import shutil
import subprocess
import time
import clickhouse_connect

OUTPUT_DIR = "./ch_bench_blocks"
CH_DATA_DIR = "./ch_data/data/data/default" # Путь к базе 'default'

SCENARIOS = {
    "1_duplicates": {
        "table": "test_duplicates",
        "query": """
            CREATE TABLE test_duplicates (
                id UInt64,
                payload String CODEC(NONE)
            ) ENGINE = MergeTree() ORDER BY id
            SETTINGS min_rows_for_wide_part = 0, min_bytes_for_wide_part = 0;
        """,
        "insert": """
            INSERT INTO test_duplicates (id, payload)
            SELECT 
                number,
                multiIf(
                    number % 3 == 0, 'КОНСТАНТНЫЙ_ТЕКСТ_ВАРИАНТ_А_А_А_А_А_А_А_А_А_А_А_А_А_А_А',
                    number % 3 == 1, 'ДРУГОЙ_ШАБЛОННЫЙ_БЛОК_ДАННЫХ_КОТОРЫЙ_ПОВТОРЯЕТСЯ_Б_Б_Б_Б_Б',
                    'ТРЕТИЙ_ВАРИАНТ_ТЕКСТА_ДЛЯ_ЗАПОЛНЕНИЯ_СТРАНИЦЫ_В_В_В_В_В_В_В'
                )
            FROM numbers(200000);
        """,
        "target_file": "payload.bin"
    },
    "2_denormalized": {
        "table": "test_denormalized",
        "query": """
            CREATE TABLE test_denormalized (
                id UInt64,
                region String CODEC(NONE),
                manager String CODEC(NONE)
            ) ENGINE = MergeTree() ORDER BY id
            SETTINGS min_rows_for_wide_part = 0, min_bytes_for_wide_part = 0;
        """,
        "insert": """
            INSERT INTO test_denormalized (id, region, manager)
            SELECT 
                number,
                ['Москва', 'СПб', 'Сибирь', 'Урал'][1 + (number % 4)],
                ['Иванов', 'Петров', 'Сидоров'][1 + (number % 3)]
            FROM numbers(200000);
        """,
        "target_file": "region.bin"
    },
    "3_json": {
        "table": "test_json",
        "query": """
            CREATE TABLE test_json (
                id UInt64,
                metadata String CODEC(NONE)
            ) ENGINE = MergeTree() ORDER BY id
            SETTINGS min_rows_for_wide_part = 0, min_bytes_for_wide_part = 0;
        """,
        "insert": """
            INSERT INTO test_json (id, metadata)
            SELECT 
                number,
                '{"user_id": ' || toString(number % 100) || ', "status": "active", "nested": {"dump": "' || repeat('A', 500) || '"}}'
            FROM numbers(10000);
        """,
        "target_file": "metadata.bin"
    },
    "4_binary_compressed": {
        "table": "test_binary",
        "query": """
            CREATE TABLE test_binary (
                id UInt64,
                file_data String CODEC(NONE)
            ) ENGINE = MergeTree() ORDER BY id
            SETTINGS min_rows_for_wide_part = 0, min_bytes_for_wide_part = 0;
        """,
        "insert": """
            INSERT INTO test_binary (id, file_data)
            SELECT 
                number,
                randomString(5000)
            FROM numbers(2000);
        """,
        "target_file": "file_data.bin"
    }
}

def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    # 1. Генерация данных
    client = clickhouse_connect.get_client(host='127.0.0.1', port=8123)
    
    for name, steps in SCENARIOS.items():
        print(f"\n--- Сценарий: {name} ---")
        table_name = steps["table"]
        
        client.command(f"DROP TABLE IF EXISTS {table_name}")
        client.command(steps["query"])
        client.command(steps["insert"])
        
        print(f"    Оптимизация структуры (слияние партов)...")
        client.command(f"OPTIMIZE TABLE {table_name} FINAL")
        
    client.close()
    
    # 2. Безопасная остановка СУБД
    print("\n[+] Синхронизируем данные на диск...")
    subprocess.run("sync", shell=True)
    
    print("[+] Останавливаем ClickHouse...")
    subprocess.run("pkill -15 -f clickhouse-server || pkill -9 -f clickhouse-server || true", shell=True)
    time.sleep(3)
    
    # 3. Сбор файлов колонок
    print("\n[+] Сбор raw-файлов для тестирования дедупликации...")
    for name, steps in SCENARIOS.items():
        table_name = steps["table"]
        table_dir = os.path.join(CH_DATA_DIR, table_name)
        
        if not os.path.exists(table_dir):
            print(f"    Ошибка: Директория таблицы {table_name} не найдена в {CH_DATA_DIR}")
            continue
            
        parts = [d for d in os.listdir(table_dir) if os.path.isdir(os.path.join(table_dir, d)) and d.startswith("all_")]
        if not parts:
            print(f"    Ошибка: Не найдены данные для {table_name}")
            continue
            
        # Находим самый свежий парт по времени изменения
        parts.sort(key=lambda x: os.path.getmtime(os.path.join(table_dir, x)))
        latest_part = parts[-1]
        
        src_file = os.path.join(table_dir, latest_part, steps["target_file"])
        dest_file = os.path.join(OUTPUT_DIR, f"{name}_{steps['target_file']}.raw")
        
        if os.path.exists(src_file):
            shutil.copy(src_file, dest_file)
            size_mb = os.path.getsize(dest_file) / (1024 * 1024)
            print(f"    Сохранено: {dest_file} ({size_mb:.2f} MB) из парта {latest_part}")
        else:
            print(f"    Ошибка: Файл {steps['target_file']} отсутствует в {latest_part}")
            
    # 4. Перезапуск СУБД
    print("\n[+] Перезапуск ClickHouse сервера...")
    subprocess.run("clickhouse-server --config-file=./ch_data/config.xml --daemon", shell=True)
    print("[+] Готово!")

if __name__ == "__main__":
    main()
