# Database schema

## SQLite (Django ORM)
| Table (model) | Key fields |
|---|---|
| `auth_user` | Django user (username, email, password hash, is_active) |
| `accounts_userprofile` | user (1:1), role `ADMIN/OPERATOR/ANALYST`, organization, phone, bio |
| `accounts_useractivitylog` | user, action, detail, ip, timestamp (logins, commands, CRUD, denied access) |
| `satellites_satellite` | satellite_id (unique), name, status, orbital elements, hardware config, alert thresholds, **simulated state** (mode, payload, power saving, scenario, battery SoC, temperatures, health, reboot count, anomaly_streak) |
| `satellites_subsystemconfig` | satellite, subsystem (POWER/THERMAL/COMM/ADCS/PAYLOAD/OBC), status, restart_until |
| `missions_mission` | code (unique), name, objective, satellite, status, start/end time, created_by |
| `missions_missionassignment` | mission, user, duty (unique together) |
| `commands_command` | satellite, command_type (11 types), issued_by, status (SUCCESS/REJECTED), result_message, issued_at, executed_at |
| `alerts_alert` | satellite, rule, dedupe_key, category, severity, status (OPEN/ACKNOWLEDGED/RESOLVED), title, message, value, threshold, first/last seen, occurrences, ack/resolve user+time |
| `ground_station_groundstation` | code, name, latitude, longitude, altitude, min_elevation, antenna diameter, active, is_primary |
| `telemetry_simulationstate` | singleton: is_running, speed, sim_clock, last tick |

## MongoDB (database `satguard_ai`)
| Collection | Document (main fields) | Indexes |
|---|---|---|
| `telemetry_data` | satellite_id, timestamp (UTC), sim_time_unix, battery_voltage/pct, current_a, power_consumption_w, solar_voltage/current/power_w, temp_internal/external/battery, signal_strength_dbm, snr_db, comm_status, data_rate_kbps, altitude_km, velocity_kms, latitude, longitude, roll, pitch, yaw, angular_velocity, in_eclipse, operating_mode, payload_active, power_saving, scenario, ground_station, station_elevation_deg | (satellite_id, timestamp↓), (timestamp↓), (satellite_id, comm_status, timestamp↓), (satellite_id, operating_mode, timestamp↓) |
| `anomaly_analysis` | satellite_id, timestamp, anomaly_score, threshold, is_anomaly, subsystem, subsystem_health, health_score, top_parameters [{parameter, value, z, subsystem}] | (satellite_id, timestamp↓), (is_anomaly, timestamp↓), (satellite_id, is_anomaly, timestamp↓) |
| `ai_conversations` | user_id, conversation_id, role, content, timestamp, source (`llm`/`demo`), provider, model, fallback_reason, satellite_id | (user_id, timestamp) |
| `simulation_events` | satellite_id, event_type, message, timestamp (+ extras) | (satellite_id, timestamp↓), (event_type, timestamp↓) |
| `communication_logs` | satellite_id, station_code, event (AOS/LOS), elevation_deg, signal_dbm, message, timestamp | (satellite_id, timestamp↓), (station_code, timestamp↓) |
