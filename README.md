# ChargeLink

ChargeLink is an EV charging reservation platform with driver, operator, and admin workspaces. It uses Next.js, FastAPI, and parameterized PostgreSQL queries through psycopg. See the [build plan](<Documentation/ChargeLink Build Plan.md>) and [ERD](Diagrams/ERD-ev-platform-.mmd).

Start with the [developer handoff](<Documentation/Developer Handoff.md>) and [feature status](<Documentation/Feature Status.md>) when taking over development.

## Run locally

Start Docker Desktop or another Docker Engine with Compose, then run from the project directory:

```sh
docker compose up --build --wait
```

Compose creates the local database, applies migrations, and seeds the demo data. Open [ChargeLink](http://127.0.0.1:3000) or the [FastAPI docs](http://127.0.0.1:8000/docs). To change the host ports, set `CHARGELINK_WEB_PORT` or `CHARGELINK_API_PORT` before starting Compose.

| Workspace | Local sign-in |
| --- | --- |
| Driver | Phone `+919000000001`, code `424242` |
| Operator | `operator@chargelink.test` / `operator-demo-only` |
| Admin | `admin@chargelink.test` / `admin-demo-only` |

The demo code and accounts work only in development mode. Compose binds the web and API ports to the local machine.

## Try the booking flow

1. Sign in as the operator. Open **My Stations** and submit a station with a CCS2 charger and operating hours. Optional synthetic proofs can be up to 2 MB each.
2. Sign in as admin. Open **Review Queue** after the verification worker finishes and approve the station and charger separately. An operator can revise a rejected item or request a manual appeal.
3. Sign in as the driver. Find the approved station on the map or search for its public area. Pick your vehicle, charger, date, and one-hour slot. If today’s operating hours have passed, pick tomorrow.
4. Continue to checkout and confirm a test payment. The reservation appears under **My Bookings** and the operator’s **Bookings & Slots**. The seeded Pune station is available for trying checkout directly.

A separate worker expires unpaid holds, releases eligible test balances, sends in-app reminders, and processes verification fixtures. Checkout simulates capture and decline. Use **More** in each workspace for relevant payments, complaints, wallets, governance, and notifications. The map loads OpenStreetMap tiles in the browser and the station list works independently. Set `CHARGELINK_MAP_TILE_URL` to use another compatible raster tile URL.

## Development checks

```sh
docker compose exec api python -m app.migrate
curl --fail http://127.0.0.1:8000/health
cd apps/web
npm ci
npm run typecheck
npm run build
```

Run `npm run api:types` from `apps/web` with the API running on port 8000 whenever an API schema changes.

To stop the local stack and retain the database volume, run `docker compose down`.

The local walkthrough uses synthetic verification and simulated money movement. The [feature status](<Documentation/Feature Status.md>) lists provider-dependent work.
