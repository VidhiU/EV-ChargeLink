# ChargeLink developer handoff

ChargeLink is a three-role EV charging reservation app. The local stack is a Next.js App Router web app, a FastAPI service, PostgreSQL 17, and a Python background worker. The server renders the authenticated workspaces and calls FastAPI with a signed JWT access token. The browser stores the JWT in an HTTP-only session cookie.

## Start here

1. Read the [Driver module](<EV Charger Platform — User Module Specification.md>), [Operator module](<EV Charger Platform — Operator Module Specification.md>), and [Admin module](EV_Charger_Platform___Admin_Module_Specification_v2_AI.md).
2. Read the [build plan](<ChargeLink Build Plan.md>), [feature status](<Feature Status.md>), and [ERD](../Diagrams/ERD-ev-platform-.mmd). The numbered SQL files describe the schema that runs today.
3. Start Docker Desktop or Docker Engine and run `docker compose up --build --wait` from the project root. Open [the web app](http://127.0.0.1:3000) and [the API docs](http://127.0.0.1:8000/docs). The migration service creates or upgrades the schema and seeds the demo.
4. Use the [demo account table and walkthrough](../README.md). Drivers can register with an email and password or sign in with `driver@chargelink.test` and `driver-demo-only`. New demo operators can use a `.test` email. Admin accounts come from internal provisioning and the demo seed.

## Where to work

| Area | Location |
| --- | --- |
| Driver pages | [Discovery, onboarding, vehicles, and bookings](../apps/web/app/driver) |
| Operator pages | [Station setup, schedules, bookings, wallet, and appeals](../apps/web/app/operator) |
| Admin pages | [Review queue, governance, verification, payments, and audit](../apps/web/app/admin) |
| Web forms and API client | [Workflow form](../apps/web/app/workflow-form.tsx), [server actions](../apps/web/app/operations-actions.ts), [HTTP client](../apps/web/lib/api.ts) |
| Sessions and enrollment | [auth.py](../apps/api/app/auth.py), [JWT issuance and validation](../apps/api/app/tokens.py) |
| Submission and publishing | [listings.py](../apps/api/app/listings.py) |
| Discovery, slot locking, and checkout | [bookings.py](../apps/api/app/bookings.py) |
| Cancellation, complaints, escrow, and withdrawals | [operations.py](../apps/api/app/operations.py) |
| Vehicles, favorites, reviews, accounts, and inbox | [engagement.py](../apps/api/app/engagement.py) |
| Synthetic verification, appeals, and revocation | [verification.py](../apps/api/app/verification.py) |
| Document collection, versions, policies and protected downloads | [evidence.py](../apps/api/app/evidence.py), [operator documents](../apps/web/app/operator/documents), [review queue](../apps/web/app/admin/reviews) |
| Worker and event helpers | [worker.py](../apps/api/app/worker.py), [events.py](../apps/api/app/events.py) |
| Infrastructure | [Compose](../compose.yaml), [raw SQL migrations](../apps/api/migrations), [migration runner](../apps/api/app/migrate.py) |

## Database and API changes

Use psycopg 3 with bound values such as `db.execute("SELECT id FROM stations WHERE id = %s", (station_id,))`. Use psycopg’s SQL identifier helpers for variable identifiers from a fixed set. Business invariants belong in constraints and transactions. The migration runner takes an advisory lock, applies numbered SQL files in order, and records their versions in `schema_migrations`. It recognizes existing foundation and booking schemas from the earlier migration runner and adopts those versions in place.

| Migration | Contents |
| --- | --- |
| `0001_foundation.sql` | Accounts, vehicles, stations, chargers, revisions, operating hours, sessions, approval history |
| `0002_booking.sql` | Booking slots and holds, test payment attempts, listing proof storage |
| `0003_operations.sql` | Platform settings, refunds, complaints and event history, withdrawals, favorites, reviews, notifications, audit |
| `0004_verification.sql` | Synthetic verification results and settings, manual appeals |
| `0005_payout_destinations.sql` | Operator demo payout preferences, withdrawal destination snapshots and synthetic payout references. Existing requests retain a default demo-wallet destination, and existing paid requests receive a deterministic demo reference. |
| `0006_verification_evidence.sql` | Categorized listing documents, immutable operator-document versions, per-type requirements, verifier settings snapshots and individual checks. Existing listing proofs retain their IDs and uncategorized sample type. |
| `0007_driver_email_auth.sql` | Enables driver email/password credentials and revokes sessions from legacy phone-only accounts. The development seed upgrades the existing demo driver in place so its ID, vehicles and bookings are preserved. |
| `0008_verification_batch_limit.sql` | Adds the administrator-configurable maximum chargers eligible for automatic decisions. Existing verification snapshots stay intact. |
| `0009_station_setup_drafts.sql` | Stores private, versioned operator station setup drafts and their initial charger form values. Submitted draft IDs retain a reference to the created station for retries. |
| `0010_verification_explanation_detail.sql` | Adds the operator explanation policy setting with short reason categories as the default for future verifications. |

Create the next numbered migration for new schema work. Preserve active bookings and apply status changes to historical references through snapshots or archives. Run the migration and regenerate the TypeScript schema before testing dependent pages:

```sh
docker compose up -d --build --wait api worker
npm --prefix apps/web run api:types
npm --prefix apps/web run typecheck
npm --prefix apps/web run build
docker compose up -d --build --wait
```

## Business rules to protect

- A listing reaches discovery when the station and charger each have a published approval and are active. Pending revisions preserve the published configuration. An operator pause blocks new bookings and preserves confirmed reservations. Admin suspension, closure, or revocation refunds affected upcoming bookings.
- Checkout holds one one-hour slot beginning on the hour in IST. PostgreSQL locks the canonical charger and start slot, and a partial unique index prevents simultaneous active reservations. Expiry releases the slot and preserves the previous hold. Store price, commission, deadline, vehicle, station, and charger details at booking time.
- Store money in paise. Confirmation requires a captured test payment. A cancelled booking or accepted complaint creates one full simulated refund. Open complaints and a live appeal window block escrow release. A requested withdrawal reserves its amount immediately.
- Operator payout preferences are demo-only. Capture the selected destination on the withdrawal row while checking the balance under the profile lock. Later profile changes apply to future requests. The payment ledger uses each booking's original gross amount and commission with the current held, released or refunded state. Whole-platform financial totals come from the database across every payment, independently of ledger pagination.
- Complaint decisions remain with people. The development verifier processes explicit synthetic fixtures. The first station and duplicates go to manual review. Approval revocations and appeal decisions require a reason and produce audit entries.
- `operator_documents.is_current` selects the active profile document per type. Replacing a document leaves the old bytes and ID intact. `verification_operator_documents` captures exactly which versions a verification used, while `listing_verifications.rules_snapshot` freezes the requirements and decision thresholds. Missing requirements or cross-operator duplicate evidence always go to manual review. New policy settings and replacement files apply only to future submissions. `listing_verifications.checks` stores document-level outcomes and reasons.
- Validate actor role and ownership in FastAPI. Private sites expose an approximate area and location before confirmation. Operators receive first names and masked driver numbers. Attached files have authenticated download routes.

## Station location and discovery

- In the driver workspace, `LocationButton` requests browser location permission when clicked. The server action `saveDriverLocation` requires an authenticated driver and stores the coordinates rounded to three decimal places in an HTTP-only, account-scoped session cookie. A new sign-in or sign-out clears the cookie. Location is optional, and drivers can search by station name or public area independently of permission.
- `GET /api/v1/driver/stations` accepts an optional `latitude` and `longitude` pair and `radius_km` greater than zero and at most 100. Supplying coordinates defaults to a 25 km radius. The API returns `distance_km` when nearby search is active and sorts from nearest to farthest. The result is calculated in PostgreSQL with a parameterized great-circle distance expression, and combines with existing compatibility, charging, and availability filters. The UI offers 5, 10, 25, 50, 100 km and All stations.
- `PUBLIC_CATALOG` computes public coordinates separately from the stored booking coordinates. Private stations use two decimal places and authorized stations use six. Both distance and radius use the public values, so repeated nearby searches cannot determine a private station's precise location. The booking snapshot still uses the precise coordinates for a confirmed driver's directions.
- `StationLocationPicker` is shared by operator station creation and editing. Selecting or dragging a pin fills the six-decimal latitude and longitude fields. Operators can type into the same fields when tiles or the map renderer are unavailable. Existing approval rules apply to the submitted location.
- Operator address search calls the role-protected `POST /api/v1/operator/geocode` with `{"query":"street or landmark, city"}`. The server maps Photon GeoJSON coordinates to latitude and longitude and returns up to five labeled matches. The first result fills both coordinate fields and centers the map; the operator can select an alternative, adjust the pin or enter coordinates manually. The typed street address is retained for the listing, and a search alone creates no database records. Requests happen only on a click or Enter, so private addresses or landmarks are sent to the configured geocoder only when explicitly searched.
- `apps/api/app/geocoding.py` defaults to the public [Photon demo server](https://github.com/komoot/photon#demo-server) in development. It caches up to 128 recent queries with five-minute expiry and spaces uncached demo requests by two seconds within the API process. Set `CHARGELINK_GEOCODER_URL` in Compose (or `GEOCODER_URL` for standalone FastAPI) to a self-hosted Photon endpoint for regular or production traffic. Provider failures leave the existing coordinates available. Run `docker compose exec -T api python - < apps/api/tests/test_geocoding.py` to exercise coordinate parsing, throttling, and failure handling without external network calls.
- Both workspaces use the MapLibre base style in `apps/web/lib/map-style.ts`. Configure `CHARGELINK_MAP_TILE_URL` in the local environment for compatible raster tiles. For a seeded database, run the nearby-search regression with `docker compose exec -T api python - < apps/api/tests/test_station_discovery.py`. It rolls back all of its synthetic listing fixtures.
- Driver map pins show the published average review rating when available. The heart control uses the authenticated `PUT` and `DELETE /api/v1/driver/favorites/{station_id}` endpoints, with the map's viewport retained when the results remain the same. The vehicle selector immediately resubmits discovery with the matched-connector filter enabled. A compatible charger booking page displays a power warning when its rated kW differs from the selected vehicle's known AC or DC limit. Booking prices and checkout validation use the existing backend rules.

## Multi-charger submissions

- `POST /api/v1/operator/stations` accepts a station and `chargers` containing one to ten charger inputs. The earlier single `charger` property is still supported. `POST /api/v1/operator/stations/{station_id}/chargers/batch` adds chargers to an owned station, returning their IDs. The earlier single-charger endpoint remains available. Each item carries its own schedule, power, rate and optional documents.
- In `listings.py`, the station and charger revisions, proofs, verification runs and admin notification are created in the same transaction. A malformed item rolls back the entire batch. Existing published chargers remain discoverable while newly added chargers await independent approval.
- `capture_verifications` in `evidence.py` captures the document policy, current profile evidence, the number of chargers in the submission and the operator's prior approved station count together. Admins set `max_auto_chargers` from 1 to 10 under Verification oversight. It defaults to 3. The verifier evaluates evidence for all items and sends the entire oversized submission to manual review, including its station if applicable. Prior approval counts captured at submission keep later charger checks on a first-station submission in manual review even if the station is approved while they are queued. Existing snapshots without these fields retain their legacy single-item semantics.
- `ChargerBatchFields` in the web app provides distinct form and schedule field names for each charger. Each sample must be at most 2 MB and all attachments in one form must total no more than 8 MB. Add further chargers in another submission if needed. The operator's Verification evidence tab displays reasons returned by the verifier.
- Run the isolated API regression with `docker compose exec -T api python - < apps/api/tests/test_charger_batch.py`. The script creates a temporary database, checks atomic failure, separate publication, role and ownership restrictions, policy changes and the first-station rule, and removes its own database.

## Station setup drafts and verification explanations

- Operators use **Save draft** on the new station form to save incomplete station fields and one to ten initial charger rows, with individual operating intervals and uploaded samples. Drafts appear in My Stations and under its Drafts filter. The resume view restores editable values and displays retained sample filenames, with options to replace or remove them. Files remain private in PostgreSQL, and the API returns filename and document-type metadata rather than base64 content.
- `apps/api/app/drafts.py` exposes owner-scoped create, list, read, update, submit and discard routes under `/api/v1/operator/station-drafts`. Draft content uses bounded JSONB so required listing fields can remain empty until submission. Draft versions detect edits from another tab. New uploads and saved samples must satisfy the per-file and 8 MB combined limits.
- Submitting a valid draft calls the same `create_station_records` function as a direct station submission. The listing revisions, verification runs, proof records, notification and submitted-draft reference commit together. Retrying a successfully submitted draft returns the original station ID. Discarded and submitted drafts have their stored form contents cleared. A draft creates no station or charger catalog record until submission, so admins and drivers cannot access incomplete setups.
- Admins set `operator_explanation_detail` to `summary` or `detailed` in Verification oversight. `capture_verifications` stores that policy with the submission. The operator evidence response in `listings.py` uses `operator_verification_findings` to return concise reason categories in summary mode. Full findings, scores and checks remain available to admins and in the audit data. Existing verification snapshots without the new setting retain their earlier detailed explanation behavior.
- The isolated charger-batch regression also checks private draft ownership, version conflicts, retained attachments, atomic and idempotent publication, discard behavior and captured explanation settings.

## Authentication and JWTs

- Driver registration, operator sign-up, and password login all call `create_session` and return `token`, `token_type` (`bearer`), `expires_at`, and `account`. The JWT is valid for eight hours and contains the account UUID, role, unique token ID, issuer, audience, issued-at time, not-before time, expiry and access-token purpose. Claims carry no contact data or credentials.
- Driver registration is available through `POST /api/v1/auth/driver/signup` and the `/driver/signup` page. The API validates email syntax, normalizes the address for case-insensitive sign-in, hashes the password with Argon2, and creates a regular driver account. All roles use `POST /api/v1/auth/password`. The database enforces email uniqueness. Driver login email stays fixed in the profile and contact phone is optional. Phone-only legacy accounts retain their booking history and need separately provisioned email credentials before sign-in. The seeded demo driver is upgraded in place with a known demo email and password.
- FastAPI verifies the HS256 signature with its configured key, requires the token claims, and checks issuer, audience, type and expiry. Then `current_account` verifies the SHA-256 token digest against an unexpired PostgreSQL session for the same active account and role. Role and ownership guards remain mandatory. Logout deletes the session record. A password change or account disablement should retain these checks. See [PyJWT reference](https://pyjwt.readthedocs.io/en/stable/api.html) and [JWT best practices](https://datatracker.ietf.org/doc/html/rfc8725).
- Use a randomly generated signing key in the ignored `.env` as `CHARGELINK_JWT_SECRET`; Compose passes it to the API as `JWT_SECRET`. The API generates a process-local key when development has no configured key, so restarting that process requires another sign-in. Production startup requires an explicit key. The frontend uses the HTTP-only cookie and the backend authorization header. Sign-in responses contain `Cache-Control: no-store`.
- The existing `auth_sessions` table still stores only the token digest and session lifetime. JWT support requires no new database migration. Tokens issued before this change are rejected when used after the upgrade. Set a stable key for local multi-process tests and production instances.
- Run the focused token tests with `docker compose exec -T api python - < apps/api/tests/test_tokens.py` and driver registration tests with `docker compose exec -T api python - < apps/api/tests/test_driver_auth.py` from the project root. Use synthetic accounts to check sign-in and logout, and avoid placing tokens or secrets in logs or source files.

## Working with a coding assistant

Name the role, screen, requirement, and expected behavior. Give the assistant the relevant specification section and the current route. For a booking change, ask it to test the successful path, conflicting requests, retries, and an older booking. For a frontend change, ask it to verify the matching Figma frame and real interactions against the local stack. Use the feature status to distinguish working workflows from integration work.

## Local operation and sharing

- Inspect failures with `docker compose logs --tail=100 api web worker`. A station and charger batch accepts synthetic documents up to 2 MB each with an 8 MB aggregate form limit. A profile document upload accepts one file. Next.js and FastAPI allow 12 MB total so JSON encoding overhead fits. The client gives a per-file or aggregate error before submission.
- Drivers can edit their name and optional contact number from More → My profile. The registered email is displayed as their login identity. Operators can edit contact and business details and choose a placeholder payout destination from More → Operator profile. Use synthetic numbers beginning `+919000001` for demo operators and `.test` addresses when entering sample emails in development. The profile and wallet APIs are protected by role, and admin account detail is read-only for drivers.
- In More → Verification documents, company operators see registration and signatory samples and private hosts see identity, ownership or permission, and utility samples. Admins choose which profile document types are required in More → Verification. A station submission also collects setup and installation photos, and a charger submission collects a datasheet and charger/connector photo. The form accepts incomplete samples for manual review. Use the station's Verification evidence tab or the admin review and operator detail screens to inspect the captured evidence. A synthetic pass or fail text file can include a second line with a unique reference to exercise duplicate detection.
- Stop the stack with `docker compose down` to keep the PostgreSQL volume. Use a separate database for integration tests that manipulate booking deadlines or settlement times.
- Share the app source, SQL migrations, package lockfile, diagrams, and Markdown docs. Review any private design links and exported artwork with the project owner before publishing. Keep credentials, real uploads, database dumps, test data exports, logs, and local caches outside the published tree. The README credentials are development fixtures.
