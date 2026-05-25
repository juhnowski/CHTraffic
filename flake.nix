{
  description = "Стенд для сбора сырого трафика колоночных блоков ClickHouse";

  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux"; # Замените на aarch64-linux / x86_64-darwin при необходимости
      pkgs = import nixpkgs { inherit system; };
      
      pythonEnv = pkgs.python3.withPackages (ps: [
        ps.clickhouse-connect # Официальный легковесный клиент для ClickHouse
      ]);
    in
    {
      devShells.${system}.default = pkgs.mkShell {
        buildInputs = [
          pkgs.cargo
          pkgs.rustc
          pkgs.clickhouse
          pythonEnv
        ];

        shellHook = ''
          export CH_ROOT="$PWD/ch_data"
          export CH_CONFIG="$CH_ROOT/config.xml"
          export CH_USERS="$CH_ROOT/users.xml"
          
          mkdir -p "$CH_ROOT/data" "$CH_ROOT/log" "$CH_ROOT/tmp" "$CH_ROOT/format"

          # Генерируем минимальный конфигурационный файл сервера (без сжатия по умолчанию)
          if [ ! -f "$CH_CONFIG" ]; then
            echo "[Nix] Создание локальной конфигурации ClickHouse..."
            
            cat <<EOF > "$CH_CONFIG"
<clickhouse>
    <logger>
        <level>information</level>
        <log>$CH_ROOT/log/server.log</log>
    </logger>
    <http_port>8123</http_port>
    <tcp_port>9000</tcp_port>
    <listen_host>127.0.0.1</listen_host>
    <path>$CH_ROOT/data/</path>
    <tmp_path>$CH_ROOT/tmp/</tmp_path>
    <user_directories>
        <users_xml>
            <path>$CH_USERS</path>
        </users_xml>
    </user_directories>
    <!-- Отключаем встроенное сжатие данных на уровне сервера -->
    <compression>
        <case>
            <method>none</method>
        </case>
    </compression>
</clickhouse>
EOF

            cat <<EOF > "$CH_USERS"
<clickhouse>
    <users>
        <default>
            <password></password>
            <networks>
                <ip>::/0</ip>
            </networks>
            <profile>default</profile>
            <quota>default</quota>
        </default>
    </users>
    <profiles>
        <default />
    </profiles>
    <quotas>
        <default />
    </quotas>
</clickhouse>
EOF
          fi

          echo "--------------------------------------------------------"
          echo " Доступные команды ClickHouse-стенда:"
          echo "   start-ch    - Запустить локальный ClickHouse-сервер"
          echo "   stop-ch     - Остановить локальный ClickHouse-сервер"
          echo "   run-bench   - Сгенерировать данные и собрать блоки"
          echo "   run-entropy - Вычислить энтропию"
          echo "--------------------------------------------------------"

          alias start-ch="clickhouse-server --config-file=\$CH_CONFIG --daemon"
          alias stop-ch="pkill -f clickhouse-server || true"
          alias run-bench="python collect_clickhouse_blocks.py"
          alias run-entropy="cargo run --release --manifest-path=$PWD/entropy_analyzer/Cargo.toml --"
        '';
      };
    };
}
