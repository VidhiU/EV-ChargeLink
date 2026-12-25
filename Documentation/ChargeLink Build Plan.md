# ChargeLink build plan

## Goal and first milestone

ChargeLink lets EV drivers discover a compatible charger, reserve a one-hour slot, and pay. Operators publish stations and chargers, manage availability and bookings, and track earnings. Admins govern listings, handle verification exceptions and appeals, decide escalated complaints, and process withdrawals.

Build one workflow across all three roles first. An operator submits a station and charger. An admin approves each independently. A driver adds a vehicle, finds the approved charger on the map, reserves an hour, pays in test mode, and gets a confirmation. The operator sees the same booking in their dashboard.

This plan draws on the [User module](<EV Charger Platform — User Module Specification.md>), [Operator module](<EV Charger Platform — Operator Module Specification.md>), [Admin v2 module](EV_Charger_Platform___Admin_Module_Specification_v2_AI.md), and [supplied ERD](../Diagrams/ERD-ev-platform-.mmd).

## Proposed stack

| Layer | Choice and responsibility |
| --- | --- |
| Web | Next.js App Router with React and TypeScript. Use one app with separate driver, operator, and admin route areas. Use client components for the map, geolocation, and checkout interactions. [Next.js documentation](https://nextjs.org/docs/app/getting-started/server-and-client-components) |
| API | Python with FastAPI and Pydantic. Use one modular backend for API contracts, authentication and role checks, ownership, approved catalog data, availability, bookings, payments, and admin actions. Generate TypeScript API types from its OpenAPI schema. [FastAPI documentation](https://fastapi.tiangolo.com/features/) |
| Database | PostgreSQL with parameterized SQL through psycopg and versioned SQL migrations. Use constraints and transactions for reservation and money changes. Use PostGIS for nearby discovery and distance queries. [Psycopg query parameters](https://www.psycopg.org/psycopg3/docs/basic/params.html) · [PostgreSQL locking](https://www.postgresql.org/docs/18/explicit-locking.html) · [PostGIS distance queries](https://www.postgis.net/docs/ST_DWithin.html) |
| Map and storage | MapLibre GL JS for map rendering, with tile and geocoding provider selection during the discovery milestone. Use object storage with access controls for operator proofs and complaint photos. [MapLibre documentation](https://maplibre.org/maplibre-gl-js/docs/) |
| Background work | A separate Python worker process from the same backend codebase, with durable jobs in PostgreSQL. Use it for hold expiry, settlement, refunds, verification, and notifications. Record scheduled work in the same transaction as the state change that creates it. |
| Local development | Docker Compose, sample stations and vehicles, email/password driver registration and demo accounts, and a simulated gateway with payment success, failure, and delay. Evaluate Razorpay in test mode for payment callbacks and Route for marketplace transfers before choosing a live provider. [Razorpay Route documentation](https://razorpay.com/docs/payments/route) |

```mermaid
flowchart LR
    U["Driver, operator, admin"] --> W["Next.js web app"]
    W --> A["FastAPI"]
    A --> D[("PostgreSQL + PostGIS")]
    J["Python worker"] <--> D
    G["Payment gateway"] -->|"Signed webhook"| A
    J --> G
    J --> N["Notification and verification providers"]
```

## Core design rules

- **Catalog and visibility.** Track station and charger approvals separately from operational availability. Publish the last approved revision while a change is pending. Operator pauses stop new bookings and preserve confirmed ones. Adopt Admin v2's policy of cancelling and fully refunding upcoming confirmed bookings when an admin suspends or closes a station or revokes approval for the relevant station or charger.
- **Availability and checkout.** Derive one-hour slots from charger operating hours in IST and persist a slot when checkout starts. Store timestamps in UTC. Enforce a unique charger and start time in PostgreSQL. Lock that slot row while checking, creating, expiring, or confirming a reservation so only one live hold or confirmed booking can own it. Enforce the configurable advance window and initialize it to seven days.
- **Payments and settlement.** Give checkout a 15-minute hold and confirm only against a verified successful payment. Deduplicate provider events and make confirmation and refund operations safe to retry. Proposed late-payment policy is to refund a successful charge when the hold is invalid or the slot has been reassigned. Track booking, payment, refund, and complaint states separately. Store amounts in paise and snapshot the rate, commission, settlement rules, and vehicle, charger, and station details on the booking. Initialize commission to 10% and make release eligible five hours after the slot ends, subject to complaints. Reserve the amount when an operator requests a withdrawal so overlapping requests cannot spend the same balance.
- **History and access.** Retain booking snapshots, payment records, state changes, and audit history. Archive referenced records when appropriate. Check role and ownership in FastAPI. Keep precise private-host location details out of discovery responses and grant them through the booked driver's confirmation. Calculate discovery distances and radius filtering from the public map coordinates. Show operators the driver's first name and masked phone number, and limit proof access to the owning operator and admins.

## ERD review and migration decisions

Use the supplied ERD as the starting point. Keep its booking snapshots, archival fields, and separate station and charger approval and availability states. Apply the following changes in the migrations that introduce each feature.

| Area | Proposed schema change |
| --- | --- |
| Accounts and ownership | Add an account identity linked to the driver, operator, or admin profile, with one login per operator. Use that account as the notification recipient so it has an enforceable foreign key. Allow a new driver to have zero vehicles while onboarding is incomplete. Enforce at most one active default vehicle per driver and ensure the selected vehicle belongs to the driver making the booking. |
| Charger schedules | Move `day_of_week`, `start_time`, and `end_time` from `CHARGER` to a weekly operating-hours table. Each charger can have multiple weekday intervals. Validate that each offered one-hour slot fits within an interval. |
| Slots and bookings | Give each charger and start time one slot row. A slot can have many historical booking rows after holds expire or reservations are cancelled. Use a partial unique index to allow at most one pending-payment, confirmed, or completed booking per slot. Checkout locks the slot and expires an overdue hold before inserting a new one. Keep the hold deadline on the booking and derive the charger through the slot. [PostgreSQL partial indexes](https://www.postgresql.org/docs/18/indexes-partial.html) |
| Payments and refunds | Allow zero or one payment summary per booking with multiple payment attempts. Give each attempt its own row so retries and late captures are recorded. Give each provider event a unique ID scoped to its provider and account, and tie refunds to the charge they reverse. Record who cancelled a booking, when, and why so an operator cancellation or admin shutdown can be traced to the refund. |
| Listing approvals | Record submissions against station or charger revisions, covering initial publication and subsequent changes. Keep an explicit published revision and append approval decisions to a separate history table. Associate verification runs with the submitted revision and store flags as separate rows linked to the relevant proof when available. Add an appeal record unique to each rejected decision. |
| Complaints and reviews | Add a complaint-event table for status changes, actor, timestamp, and remarks, including escalation and the admin's final decision. Make booking IDs unique in complaints and reviews and enforce ratings of 1 through 5. A soft-deleted review still counts toward the one-review rule. Use a composite key for the driver and station pair in favorites. |
| Wallet and withdrawals | Create one wallet entry when payment confirms a booking. Use a separate placeholder payout account referenced by each withdrawal. Record the redeemable balance at request time, reserve the requested amount, and save the admin decision and reason when processed. Keep the processor empty until a decision and store the first-withdrawal approval requirement. |
| Proofs and files | Give photos exactly one parent among station, charger, and complaint. Keep the operator account as the owner of verification proofs and record which proofs each submission used. Use private object references and include the verification outcome, model version, and applied settings in the audit history. |

## Build sequence

| Milestone | Scope | Done when |
| --- | --- | --- |
| 1. Foundation | Set up `apps/web`, `apps/api`, local Compose, migration and seed commands, and API health check. Use the reviewed ERD to define the account, vehicle, listing, schedule, and approval migrations. Establish email/password driver registration, operator login, and internally provisioned admin accounts. | A fresh clone can start locally and each role can sign in and access its own area. |
| 2. Listings and bookings | Build operator submissions and schedules, admin review with sample uploads, approved listing revisions, vehicle onboarding, connector-filtered map and place search, station and slot views, test checkout, confirmation, and the operator's availability timeline and booking view. | A seeded three-role flow runs end to end. Two simultaneous requests for one slot yield one hold. Another driver can reserve an expired hold's slot while the old booking stays in history. Payment retries produce one confirmation. |
| 3. Settlement and history | Add release jobs, full refunds, operator pauses and cancellations, admin suspension and closure, and complaint filing, withdrawal, escalation, and resolution. Build the operator wallet, payout requests and admin processing, and driver and operator histories. | A complaint freezes settlement, cancellation refunds once, and concurrent requests cannot overdraw the redeemable balance. |
| 4. AI oversight and remaining v1 features | Add verification results, manual routing, appeals, approval revocation, sampled audits, AI and platform settings, admin dashboards, and searchable operator and read-only user directories. Finish favorites, reviews, directions, history filters, and in-app and push notifications. | Synthetic submissions exercise pass, fail, manual-review, and timeout paths. Admin and AI actions appear in the audit log, and feature flows work for each role. |

## Decisions for review

| Decision | Proposed default |
| --- | --- |
| Demo or production pilot | Start with an end-to-end demo using synthetic proofs, test payments, and placeholder payouts. The Operator spec calls for dummy proofs and Admin v2 calls for real ones. The demo exercises the verification interface and manual workflow before any live document intake. A production pilot needs an agreed document retention policy, verification evaluation, and settlement and refund terms from the payment provider. |
| AI decision precedence | Route the first station, duplicate flags, appeals, uncertain results, and verifier errors to manual review. Admin v2's outcomes table allows exact duplicates to be auto-rejected, while BR51 requires manual review for duplicate flags. Apply BR51 to both exact and suspected duplicates unless changed during review. |
| Multi-charger submissions | Allow up to ten chargers per submission with individual approvals and schedules. Start with three chargers as the maximum batch size eligible for automatic decisions and let the admin adjust it. Freeze the limit, prior approval count and evidence policy at submission time. |
| Operator address search | Use the Photon GeoJSON geocoder for explicit address or landmark searches. Fill station coordinates from the selected result and preserve manual pin adjustments and approval. The public demo endpoint is used for occasional development requests; a regular deployment configures its own endpoint. |
| Listing drafts | Store incomplete initial station and charger form data in private, versioned operator drafts. Create normal station and charger revision records only when the draft is successfully submitted. Retain the submitted station reference to make retries safe. |
| Driver gallery | Keep driver-facing photos in revision-specific records separate from private verification evidence. Normalize still images, strip metadata and publish the complete gallery with the approved station revision. Route gallery changes through manual review while the demo uses synthetic verification. |
| Complaint and cancellation history | Use role-scoped server filtering and paginated complaint lists with complete event histories. In the payment ledgers, use existing booking cancellation timestamps, reasons and audit records to filter the cancellations by actor. |
| Complaint evidence | Allow four optional images per complaint. Keep the exact original file for evidence and provide a metadata-free, authenticated JPEG preview. Retain legacy attachments in the first slot and preserve their original download route. |
| Charger retirement | Use `chargers.archived_at` for permanent operator retirement. Require a reason and completion or cancellation of confirmed reservations whose slots have yet to end, along with completion of pending reviews and appeals. Expire unpaid holds upon retirement and preserve transaction history. |
| Verification visibility | Default new operator explanations to short reason categories. Admins can opt into detailed findings for future submissions. Capture the selection with each verification's other policy settings. |
| Push delivery | Use Web Push with VAPID authentication and the existing notification worker. Create delivery records with each new in-app notice, bind browser subscriptions to active sign-in sessions and display generic alert categories on shared or locked devices. |
| Account security | Give active sign-in sessions separate public identifiers for self-service revocation. Verify the current password before updating credentials, invalidate prior sessions and issue a replacement JWT in one transaction. Preserve the shared development sign-ins and audit security mutations. |
| Account email | Use single-use, purpose-signed links for ownership verification and password reset, with a separate signing secret and PostgreSQL delivery queue. Keep email verification available without changing the demo sign-in prerequisites. Use configured SMTP in a deployment and a local mail capture service for synthetic tests. |
| Payment integration | Keep a locally signed payment and payout simulator as the default. Provide optional Razorpay and RazorpayX test adapters, freeze the booking order and payout destination, validate signed events and provider references, reconcile asynchronous states and refund late captures. Keep live payment modes outside this milestone. |
| Admin provisioning and listing checks | Provision non-demo admin accounts through an interactive internal command. Capture technical review bands and duplicate-location policy with new submissions, record structured outcomes and route flagged listings to human review. |
| Complaint escalation deadline | Give an operator rejection a configurable appeal window. Hold settlement while that window is available or an escalation is open. Agree on the duration and its cutoff relative to the five-hour hold before implementing settlement. |
| Remaining configuration | Use the documented IST, seven-day advance window, 15-minute timeout, five-hour settlement hold, and 10% commission as initial settings. Confirm the minimum withdrawal and AI thresholds during their milestones. |

The first implementation task is to create the local stack, translate the foundation slice of the reviewed ERD into migrations and a permission matrix, and seed one driver, one operator, one admin, and one station with a charger. That dataset is the basis for testing the complete booking flow in milestone 2.
