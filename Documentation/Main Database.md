# ChargeLink main database

The running ChargeLink app uses the main PostgreSQL database named `chargelink`. The initial data includes five driver accounts, three company operator accounts, and one administrator account. Each operator owns five approved stations, with one DC and one AC charger at every station. The driver map shows eight Pune-area stations and seven Mumbai stations. Each station has a different generated cover image. The initial data also includes bookings, reviews, complaints, test payments and refunds, operator payouts, and three station updates in the manual review queue.

## Restore a copy of the main database for a teammate

Copy the following files from `local-data/chargelink-showcase/` privately. The project ignores this folder in Git.

- `chargelink-showcase.dump` contains the PostgreSQL schema and the initial data for the main database, including accounts, stations, bookings, gallery images, and uploaded operator documents. Account passwords are stored as hashes in the database.
- `Demo Accounts.md` contains the sign-in details for the nine seeded accounts.
- `operator-documents/` contains the six JPG files for the seeded operators.
- `future-operator-documents/` contains JPGs for two fictional operators whose accounts can be created later.
- `station-photos/` contains the original gallery JPEGs used by the seed command. The restored database already contains gallery images for all 15 stations.

Use the version of ChargeLink that includes the seed script. Copy the dump into the repo root and start a separate Docker Compose project on free host ports. The commands restore a copy into the `chargelink` database on your teammate's machine. The `chargelink-showcase` Compose project needs a fresh volume for the initial restore.

```sh
docker compose -p chargelink-showcase up -d --wait db
docker compose -p chargelink-showcase exec -T db pg_restore \
  -U chargelink -d chargelink --no-owner --no-privileges --exit-on-error --single-transaction \
  < chargelink-showcase.dump
CHARGELINK_WEB_PORT=3100 CHARGELINK_API_PORT=8100 \
  CHARGELINK_PAYMENT_PROVIDER=local_test CHARGELINK_PAYOUT_PROVIDER=local_test \
  docker compose -p chargelink-showcase up -d --build --wait
```

Open [ChargeLink](http://127.0.0.1:3100) and use the corresponding role tab and credentials document. The PostgreSQL dump restores bookings with their original dates, so upcoming bookings eventually move into history.

## Prepare fresh sample data from the source files

Use this path to generate new dates and new passwords. Save the 15 named gallery JPEGs in `local-data/chargelink-showcase/station-photos/`. See the `STATIONS` list in [the seed module](../apps/api/app/showcase_seed.py) for filenames.

```sh
docker compose up -d --wait db
docker compose build migrate
docker compose exec -T db createdb -U chargelink chargelink_showcase
docker compose run --rm --no-deps -T \
  -e DATABASE_URL=postgresql://chargelink:chargelink@db:5432/chargelink_showcase \
  migrate python -m app.migrate
docker compose run --rm --no-deps -T \
  -e DATABASE_URL=postgresql://chargelink:chargelink@db:5432/chargelink_showcase \
  -v "$PWD/local-data/chargelink-showcase:/showcase" \
  migrate python -m app.showcase_seed --assets /showcase --database chargelink_showcase
docker compose exec -T db pg_dump -U chargelink -d chargelink_showcase \
  --format=custom --no-owner --no-privileges > local-data/chargelink-showcase/chargelink-showcase.dump
```

The seed command loads the sample data once into an empty staging database. It inserts passing sample document results locally and records listing approvals. It also builds the account guide and sample document images. The migration service recognizes the seeded data after restore and skips its smaller starter records.
