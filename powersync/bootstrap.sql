\getenv replication_password PS_REPLICATION_PASSWORD
\getenv storage_password PS_STORAGE_PASSWORD

BEGIN;

SELECT 'CREATE ROLE powersync_replication'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'powersync_replication')
\gexec
ALTER ROLE powersync_replication WITH LOGIN REPLICATION PASSWORD :'replication_password';

SELECT 'CREATE ROLE powersync_storage'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'powersync_storage')
\gexec
ALTER ROLE powersync_storage WITH LOGIN PASSWORD :'storage_password';

GRANT CONNECT ON DATABASE :"DBNAME" TO powersync_replication, powersync_storage;
GRANT USAGE ON SCHEMA public TO powersync_replication;

CREATE SCHEMA IF NOT EXISTS powersync AUTHORIZATION powersync_storage;

SELECT 'CREATE PUBLICATION powersync'
WHERE NOT EXISTS (SELECT FROM pg_publication WHERE pubname = 'powersync')
\gexec

COMMIT;
