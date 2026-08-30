#!/bin/bash
set -e

# One system of record. The second database is telemetry only — heartbeats at
# 1.5M devices are ~100M rows a day and cannot share a write path with
# scheduling. ClickHouse is not here: it is derived, rebuildable, and never
# migrated by Django.

for db in ncg ncg_telemetry; do
    echo "Checking database $db..."
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
      -tc "SELECT 1 FROM pg_database WHERE datname = '$db'" | grep -q 1 || \
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
      -c "CREATE DATABASE $db"
done

echo "Enabling TimescaleDB on ncg_telemetry..."
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "ncg_telemetry" <<-EOSQL
    CREATE EXTENSION IF NOT EXISTS timescaledb;
EOSQL

# The replica role exists from day one so dashboard queries are already off the
# primary write path on the day the replica moves to a state data centre.
echo "Creating read-only role..."
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "ncg" <<-EOSQL
    DO \$\$ BEGIN
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ncg_readonly') THEN
            CREATE ROLE ncg_readonly LOGIN PASSWORD '${POSTGRES_PASSWORD}';
        END IF;
    END \$\$;
    GRANT CONNECT ON DATABASE ncg TO ncg_readonly;
    GRANT USAGE ON SCHEMA public TO ncg_readonly;
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO ncg_readonly;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO ncg_readonly;
EOSQL

echo "NCG databases initialised."
