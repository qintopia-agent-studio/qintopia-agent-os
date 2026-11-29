-- Run once through the approved DBA connection. Login membership is provisioned on-host.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'qt_sensor_history_reader') THEN
        CREATE ROLE qt_sensor_history_reader NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'qt_sensor_history_writer') THEN
        CREATE ROLE qt_sensor_history_writer NOLOGIN;
    END IF;
END $$;
GRANT USAGE ON SCHEMA qintopia_environment TO qt_sensor_history_reader, qt_sensor_history_writer;
GRANT SELECT ON qintopia_environment.observations, qintopia_environment.coverage,
    qintopia_environment.progress, qintopia_environment.sync_failures TO qt_sensor_history_reader;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA qintopia_environment TO qt_sensor_history_writer;
GRANT UPDATE (value,unit,source) ON qintopia_environment.observations TO qt_sensor_history_writer;
GRANT UPDATE (setting) ON qintopia_environment.unit_reports TO qt_sensor_history_writer;
GRANT UPDATE (next_ms,area,cloud_floor_ms,updated_at) ON qintopia_environment.progress TO qt_sensor_history_writer;
GRANT UPDATE, DELETE ON qintopia_environment.sync_failures TO qt_sensor_history_writer;
