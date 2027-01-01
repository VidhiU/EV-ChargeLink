# ChargeLink main database

ChargeLink stores its application records in the PostgreSQL database named `chargelink`. A database backup includes the schema, account password hashes, stations, gallery photos, bookings, and associated records.

## Export a backup

Run the following commands from the ChargeLink project directory while the database container is running:

```sh
docker compose exec -T db pg_dump -U chargelink -d chargelink --format=custom --no-owner --no-privileges --exclude-table-data=public.auth_sessions --exclude-table-data=public.otp_challenges --exclude-table-data=public.account_email_links --exclude-table-data=public.push_subscriptions --exclude-table-data=public.push_deliveries -f /tmp/chargelink-main.dump
docker compose cp db:/tmp/chargelink-main.dump ./chargelink-main.dump
```

Share the database dump and the corresponding account guide privately with the project team. Session records and push subscriptions are excluded from this export.

## Restore on another computer

Install Git and Docker Desktop. Clone the project and place the backup file in the project folder as `chargelink-main.dump`. Copy `.env.example` to `.env` and set the local configuration. Use a fresh Compose project and available ports for the initial restore.

```dotenv
CHARGELINK_WEB_PORT=3100
CHARGELINK_API_PORT=8100
CHARGELINK_APP_PUBLIC_ORIGIN=http://localhost:3100
CHARGELINK_PAYMENT_PROVIDER=local_test
CHARGELINK_PAYOUT_PROVIDER=local_test
```

Generate an independent random `CHARGELINK_JWT_SECRET` in the local `.env`.

Start PostgreSQL, copy the backup into its container, then restore the records:

```sh
docker compose -p chargelink-friend up -d --wait db
docker compose -p chargelink-friend cp ./chargelink-main.dump db:/tmp/chargelink-main.dump
docker compose -p chargelink-friend exec -T db pg_restore -U chargelink -d chargelink --no-owner --no-privileges --exit-on-error --single-transaction /tmp/chargelink-main.dump
docker compose -p chargelink-friend up -d --build --wait
```

Open [ChargeLink](http://localhost:3100) and sign in using the account details supplied with the backup. The restore requires an empty database. The booking dates and saved verification results are retained from the backup.

Keep `.env`, database dumps, account credentials, and any uploaded documents out of Git.
