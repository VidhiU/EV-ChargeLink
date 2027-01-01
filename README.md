# ChargeLink

ChargeLink is an EV charging station discovery and reservation platform with separate driver, operator, and administrator workspaces.

## Features

| Driver | Operator | Administrator |
| --- | --- | --- |
| Account registration and vehicle profiles | Station and charger registration | Operator and listing review |
| Map search and compatible charger filters | Scheduling and booking management | Platform payments and withdrawal review |
| Slot booking and test payments | Verification documents, complaints and wallet | Complaint oversight and audit history |
| Booking history, reviews and notifications | Listing revisions and payouts | Platform settings and verification monitoring |

## Technology stack

- Frontend — Next.js, React and TypeScript
- Backend — Python and FastAPI
- Database — PostgreSQL with parameterized SQL through psycopg
- Maps — MapLibre, OpenStreetMap and Photon
- Document verification — Tesseract OCR and NVIDIA Nemotron
- Payment integration — local simulator and optional Razorpay Test Mode
- Background tasks — Python workers
- Local environment — Docker Compose

## Getting started

Install Git and Docker Desktop (or Docker Engine with Compose). Open a terminal in the project directory and start Docker.

Copy `.env.example` to `.env`. On macOS or Linux, use the following command:

```sh
cp .env.example .env
```

For Windows PowerShell, use:

```powershell
Copy-Item .env.example .env
```

Set `CHARGELINK_JWT_SECRET` in the local `.env` to a randomly generated value. You can generate one with `openssl rand -hex 32` if OpenSSL is installed. Keep the default `local_test` payment and payout settings for the local demonstration.

Start the application:

```sh
docker compose up -d --build --wait
```

| Service | URL |
| --- | --- |
| ChargeLink | http://localhost:3000 |
| FastAPI documentation | http://localhost:8000/docs |
| API health check | http://localhost:8000/health |

Compose starts the web app, API, PostgreSQL database, and background workers. It initializes the database schema during startup. Use the [main database guide](<Documentation/Main Database.md>) to restore the supplied accounts, stations, photos, and bookings into a fresh local database. Account details are shared privately with the project team.

Drivers and operators can sign up from the corresponding role tab. To provision an administrator, run:

```sh
docker compose exec api python -m app.provision_admin --email admin@example.test --name "Administrator"
```

Enter a unique password at the hidden prompt.

## Optional service configuration

Set the relevant values in the ignored local `.env` file.

- For automatic document verification, configure `CHARGELINK_NVIDIA_API_KEY`. The local workflow evaluates sample credentials using OCR, the configured model, and validation rules. Uncertain results go to the manual review queue.
- For Razorpay Test Mode, set `CHARGELINK_PAYMENT_PROVIDER=razorpay_test` and configure the test key ID, key secret and webhook secret. The default simulator works without external payment credentials.
- For email verification and recovery, use the account email and SMTP settings in `.env.example`. The local Mailpit service can be started using `docker compose --profile mail-preview up -d --build --wait`.
- For browser notifications, run `python3 scripts/configure_web_push.py --subject https://github.com/VidhiU/EV-ChargeLink` with Python and the API dependencies installed.

Rebuild or restart the relevant containers after changing configuration. The supplied accounts, sample documents, and payments are intended for a local project demonstration.

## Application walkthrough

1. Sign in or register as an operator. Upload the required credentials under **More → Verification documents**.
2. Create a station, set its location, add gallery photographs, and configure the individual chargers and operating hours. Submit for verification.
3. Sign in as an administrator to inspect flagged submissions and make manual decisions.
4. Sign in as a driver, select a vehicle, find a compatible approved charger on the map, and reserve a slot.
5. Complete a test payment. View the booking from the driver and operator workspaces.

## Project documentation

- [Driver module requirements](<Documentation/EV Charger Platform — User Module Specification.md>)
- [Operator module requirements](<Documentation/EV Charger Platform — Operator Module Specification.md>)
- [Administrator module requirements](Documentation/EV_Charger_Platform___Admin_Module_Specification_v2_AI.md)
- [Database restore instructions](<Documentation/Main Database.md>)
- [Input validation rules](<Documentation/Input Validation.md>)
- [Original entity relationship diagram](Diagrams/ERD-ev-platform-.mmd)

## Stop the application

```sh
docker compose down
```

The PostgreSQL volume persists when the application is stopped. Keep database backups, account credentials, uploaded sample files, and API keys private.
