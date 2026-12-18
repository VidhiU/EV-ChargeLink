# ChargeLink developer handoff

ChargeLink is a three-role EV charging reservation app. The local stack is a Next.js App Router web app, a FastAPI service, PostgreSQL 17, and a Python background worker. The server renders the authenticated workspaces and calls FastAPI with a signed JWT access token. The browser stores the JWT in an HTTP-only session cookie.

## Start here

1. Read the [Driver module](<EV Charger Platform — User Module Specification.md>), [Operator module](<EV Charger Platform — Operator Module Specification.md>), and [Admin module](EV_Charger_Platform___Admin_Module_Specification_v2_AI.md).
2. Read the [build plan](<ChargeLink Build Plan.md>), [feature status](<Feature Status.md>), and [ERD](../Diagrams/ERD-ev-platform-.mmd). The numbered SQL files describe the schema that runs today.
3. Start Docker Desktop or Docker Engine and run `docker compose up --build --wait` from the project root. Open [the web app](http://127.0.0.1:3000) and [the API docs](http://127.0.0.1:8000/docs). The migration service creates or upgrades the schema and seeds the demo.
4. Use the [demo account table and walkthrough](../README.md). A driver can use a synthetic number from `+919000000001` through `+919000000999` and code `424242`. New demo operators can use a `.test` email. Admin accounts come from internal provisioning and the demo seed.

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

## Authentication and JWTs

- Driver OTP verification, operator sign-up, and password login all call `create_session` and return `token`, `token_type` (`bearer`), `expires_at`, and `account`. The JWT is valid for eight hours and contains the account UUID, role, unique token ID, issuer, audience, issued-at time, not-before time, expiry and access-token purpose. Claims carry no contact data or credentials.
- FastAPI verifies the HS256 signature with its configured key, requires the token claims, and checks issuer, audience, type and expiry. Then `current_account` verifies the SHA-256 token digest against an unexpired PostgreSQL session for the same active account and role. Role and ownership guards remain mandatory. Logout deletes the session record. A password change or account disablement should retain these checks. See [PyJWT reference](https://pyjwt.readthedocs.io/en/stable/api.html) and [JWT best practices](https://datatracker.ietf.org/doc/html/rfc8725).
- Use a randomly generated signing key in the ignored `.env` as `CHARGELINK_JWT_SECRET`; Compose passes it to the API as `JWT_SECRET`. The API generates a process-local key when development has no configured key, so restarting that process requires another sign-in. Production startup requires an explicit key. The frontend uses the HTTP-only cookie and the backend authorization header. Sign-in responses contain `Cache-Control: no-store`.
- The existing `auth_sessions` table still stores only the token digest and session lifetime. JWT support requires no new database migration. Tokens issued before this change are rejected when used after the upgrade. Set a stable key for local multi-process tests and production instances.
- Run the focused token tests with `docker compose exec -T api python - < apps/api/tests/test_tokens.py` from the project root. Use synthetic accounts to check sign-in and logout, and avoid placing tokens or secrets in logs or source files.

## Working with a coding assistant

Name the role, screen, requirement, and expected behavior. Give the assistant the relevant specification section and the current route. For a booking change, ask it to test the successful path, conflicting requests, retries, and an older booking. For a frontend change, ask it to verify the matching Figma frame and real interactions against the local stack. Use the feature status to distinguish working workflows from integration work.

## Local operation and sharing

- Inspect failures with `docker compose logs --tail=100 api web worker`. The station and first charger form can accept four synthetic documents of up to 2 MB each. A profile document upload accepts one file. Next.js and FastAPI allow 12 MB total so JSON encoding overhead fits. The client gives a per-file error before submission.
- Drivers can edit contact details from More → My profile. The phone comes from the OTP account. Operators can edit contact and business details and choose a placeholder payout destination from More → Operator profile. Use synthetic numbers beginning `+919000001` for demo operators and `.test` addresses when entering sample emails. The profile and wallet APIs are protected by role, and admin account detail is read-only for drivers.
- In More → Verification documents, company operators see registration and signatory samples and private hosts see identity, ownership or permission, and utility samples. Admins choose which profile document types are required in More → Verification. A station submission also collects setup and installation photos, and a charger submission collects a datasheet and charger/connector photo. The form accepts incomplete samples for manual review. Use the station's Verification evidence tab or the admin review and operator detail screens to inspect the captured evidence. A synthetic pass or fail text file can include a second line with a unique reference to exercise duplicate detection.
- Stop the stack with `docker compose down` to keep the PostgreSQL volume. Use a separate database for integration tests that manipulate booking deadlines or settlement times.
- Share the app source, SQL migrations, package lockfile, diagrams, and Markdown docs. Review any private design links and exported artwork with the project owner before publishing. Keep credentials, real uploads, database dumps, test data exports, logs, and local caches outside the published tree. The README credentials are development fixtures.
