# Этот скрипт создаст 4 разных типа таблиц:
#   - дубликаты, 
#   - денормализованные данные, 
#   - JSON 
#   - бинарные данные. 
# Он принудительно заставит ClickHouse: 
#   - объединить данные в один кусок на диске, 
#   - остановит СУБД и 
#   - заберет файлы конкретных колонок.
import os
import shutil
import subprocess
import time
import clickhouse_connect

OUTPUT_DIR = "./ch_bench_blocks"
CH_DATA_DIR = "./ch_data/data/data/default" # Путь к базе 'default' внутри локального ClickHouse

SCENARIOS = {
    "1_duplicates": {
        "query": """
            CREATE TABLE test_duplicates (
                id UInt64,
                payload String CODEC(NONE)
            ) ENGINE = MergeTree() ORDER BY id;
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
        "target_file": "payload.bin" # Проверяем именно файл колонки payload
    },
    "2_denormalized": {
        "query": """
            CREATE TABLE test_denormalized (
                id UInt64,
                region String CODEC(NONE),
                manager String CODEC(NONE)
            ) ENGINE = MergeTree() ORDER BY id;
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
        "query": """
            CREATE TABLE test_json (
                id UInt64,
                metadata String CODEC(NONE)
            ) ENGINE = MergeTree() ORDER BY id;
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
        "query": """
            CREATE TABLE test_binary (
                id UInt64,
                file_data String CODEC(NONE)
            ) ENGINE = MergeTree() ORDER BY id;
        """,
        "insert": """
            INSERT INTO test_binary (id, file_data)
            SELECT 
                number,
                randomString(5000) -- Генерирует псевдослучайный шум высокой энтропии
            FROM numbers(2000);
        """,
        "target_file": "file_data.bin"
    }
}

def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    # Подключаемся по HTTP интерфейсу (порт 8123 задан во flake.nix)
    client = clickhouse_connect.get_client(host='127.0.0.1', port=8123)
    
    for name, steps in SCENARIOS.items():
        print(f"\n--- Сценарий: {name} ---")
        table_name = f"test_{name.split('_', 1)[1]}"
        
        client.command(f"DROP TABLE IF EXISTS {table_name}")
        client.command(steps["query"])
        client.command(steps["insert"])
        
        # Важно для ClickHouse: заставляем СУБД слить все разрозненные куски (parts) в один большой парт
        print(f"    Оптимизация структуры и сброс на диск...")
        client.command(f"OPTIMIZE TABLE {table_name} FINAL")
        
    # Закрываем сессию клиента перед остановкой сервера
    client.close()
    
    # Останавливаем ClickHouse-server, чтобы безопасно забрать файлы
    print("\n[+] Останавливаем ClickHouse для фиксации файлов...")
    subprocess.run("pkill -f clickhouse-server || true", shell=True)
    time.sleep(2)
    
    print("\n[+] Сбор файлов колонок для алгоритма дедупликации...")
    for name, steps in SCENARIOS.items():
        table_name = f"test_{name.split('_', 1)[1]}"
        table_dir = os.path.join(CH_DATA_DIR, table_name)
        
        # Находим самый свежий укрупненный кусок (директорию парта)
        # Названия партов выглядят как all_1_1_1 или all_1_5_1
        parts = [d for d in os.listdir(table_dir) if os.path.isdir(os.path.join(table_dir, d)) and d.startswith("all_")]
        if not parts:
            print(f"    Ошибка: Не найдены данные для {table_name}")
            continue
            
        latest_part = sorted(parts)[-1]
        src_file = os.path.join(table_dir, latest_part, steps["target_file"])
        dest_file = os.path.join(OUTPUT_DIR, f"{name}_{steps['target_file']}.raw")
        
        if os.path.exists(src_file):
            shutil.copy(src_file, dest_file)
            size_kb = os.path.getsize(dest_file) // 1024
            print(f"    Сохранено: {dest_file} ({size_kb} KB)")
        else:
            print(f"    Ошибка: Файл {steps['target_file']} не найден в парте {latest_part}")
            
    # Запускаем ClickHouse обратно
    print("\n[+] Перезапуск ClickHouse сервера...")
    subprocess.run("clickhouse-server --config-file=./ch_data/config.xml --daemon", shell=True)
    print("[+] Готово!")

if __name__ == "__main__":
    main()
