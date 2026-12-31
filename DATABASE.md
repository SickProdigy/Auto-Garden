# Database setup

All three deployments run the same dashboard. Start with a private garden.json as described in [Dashboard setup](DASHBOARD.md). Use a recent Docker Compose v2 with support for `!reset`. Keep the Compose project name and data directory stable across updates. The Pico needs no database credentials.

| Installation | Compose files | Persistent storage |
| --- | --- | --- |
| SQLite, the default | compose.yaml | ./data/garden.db on the host |
| Existing MariaDB, one application container | compose.yaml + compose.external.yaml | Dedicated database on your server, connection settings in /data/storage.json |
| Bundled MariaDB, two containers | compose.yaml + compose.mariadb.yaml | ./mariadb-data on the host |

**Switching engines does not copy records.** If you already have controllers or history, read the migration instructions before restarting. Use one dashboard instance per database.

## Host directories

The dashboard bind mounts `./data` at `/data`. Set GARDEN_DATA to use another local directory. Create it before starting and allow UID 10001 to write there. For the optional bundled service, GARDEN_MARIADB_DATA controls the MariaDB directory. For an external server, MariaDB owns all its data files. Do not mount its internal directory into the dashboard.

**Upgrading from named volumes** — Stop the previous stack before changing paths. Copy the existing database directory including any journal files, private storage settings and separate configuration to their new locations. For bundled MariaDB, restore a verified dump or migrate the complete stopped data directory with matching versions and ownership. Verify the database and history before retiring old volumes. Starting with an empty directory creates a fresh installation.

## Retention

Select **Forever**, **Days** or **Calendar months** in Database settings and save for restart. Days are rolling 24-hour intervals. Calendar months subtract the selected count in UTC, clamping to the final day of shorter months. A one-month window on March 31 starts on February 28 or 29. Readings and alarm events older than the cutoff are deleted. Forever disables this pruning. Removing a controller still deletes its records. Chart ranges remain separate from retention.

Existing numeric retention_days values remain valid. The default standalone setting is 90 days. Fixed configurations accept `"retention_days": 0` for unlimited or `"retention_months": 12` for a year. Only one interval may be positive. The bundled example defaults to unlimited and accepts either GARDEN_RETENTION_DAYS or GARDEN_RETENTION_MONTHS.

## Existing MariaDB

1. In Adminer or your usual database manager create an empty database such as `auto_garden` and a dedicated user. Grant SELECT, INSERT, UPDATE, DELETE, CREATE and REFERENCES on that database only. Permit connections from the dashboard network. Keep other applications in their own databases.
2. Use the existing external Docker network. The defaults are `homelab`, host `mariadb` and port `3306`. Override with GARDEN_NETWORK, GARDEN_DB_SETUP_HOST and GARDEN_DB_SETUP_PORT. Only the dashboard container joins this network. No additional database server is started.

```sh
export COMPOSE_FILE=compose.yaml:compose.external.yaml
docker compose build dashboard
docker compose up -d --no-build --wait dashboard
```

3. Open the dashboard through loopback, SSH forwarding or a trusted HTTPS proxy. Sign in and choose **Database settings** below the dashboard. Select **MariaDB**, enter the database, username and password, then choose **Test connection**. This checks login and existing table layout without creating tables. Use a trusted private database network. The example does not configure MariaDB transport encryption.
4. Choose the retention period. Shortening this interval causes older records to be pruned after restart.
5. **Save for restart** initializes tables and saves the selection privately. The running process continues with its current store until restart. If starting fresh, run the following with the same Compose files.

```sh
docker compose restart dashboard
docker compose ps
```

6. Check **Database settings** for the active engine before adding controllers. Verify new readings in History. A failed database connection does not switch to SQLite automatically. If the saved connection is wrong, supply a fixed configuration below and recreate the dashboard.

For a stack editor use the same dashboard image with its existing read-only garden.json mount, writable /data directory, external network and database setup variables. The host and port are set by the operator. The web form cannot redirect the server to another host. With web setup enabled, protect the data directory because storage.json contains the database password. The dashboard never returns that password.

## Fixed configuration

To manage storage outside the website, add a top-level `database` object to the private garden.json alongside `password` and `channels`. This overrides the saved settings and makes the database screen read-only. For SQLite use `{"engine":"sqlite","retention_days":90}`. For MariaDB use an object like this one.

```json
{
  "engine": "mariadb",
  "host": "mariadb",
  "port": 3306,
  "name": "auto_garden",
  "user": "auto_garden",
  "password": "replace privately",
  "retention_days": 0
}
```

Recreate the dashboard after replacing the mounted JSON. Keep the external network override for a shared MariaDB service.

## Bundled MariaDB

Set a unique GARDEN_DB_PASSWORD in the deployment environment before starting. Keep it available to Compose for future recreations. Set GARDEN_RETENTION_DAYS if desired. These settings take precedence over saved database settings. Do not change the password of an initialized database only by changing the environment.

```sh
export COMPOSE_FILE=compose.yaml:compose.mariadb.yaml
docker compose build dashboard
docker compose up -d --no-build --wait
```

The database service uses MariaDB 11.8, InnoDB and its own host directory. The dashboard uses the application account. No database port is published. Protect initial database logs containing the generated administrative password.

## Offline SQLite to MariaDB import

Back up both databases and settings first. Stop the dashboard to prevent new samples. Use the same Compose project and data directory that contain garden.db. Configure and save the destination as above without restarting the dashboard. For the bundled deployment start only the database service before running the import.

```sh
docker compose stop dashboard
# Bundled database only
# docker compose up -d --wait db
docker compose run --rm --no-deps dashboard python -m server.migrate
docker compose up -d --no-build --wait dashboard
```

Run each step only after the previous step succeeds. The importer opens SQLite read-only, checks foreign keys, refuses a nonempty destination, copies all nine application tables in batches and verifies row counts before committing. Empty tables may remain after a failed import. Review pending notification deliveries before resuming. The original SQLite file remains in place. Switching back selects its old contents. Later MariaDB writes are not synchronized back.

Retention is independent of backups. Include the dedicated database in your normal MariaDB backup job and verify restoration. For SQLite take a consistent SQLite backup. Protect all copies because device pairing keys are stored in the database. Avoid deleting data directories during upgrades.
