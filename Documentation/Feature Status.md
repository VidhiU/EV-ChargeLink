# ChargeLink feature status

This page describes the local demo. The original module Markdown files are the requirements for the finished product. The [handoff](<Developer Handoff.md>) explains where to make changes and which invariants to test.

## Local workflows

| Module | Available workflow |
| --- | --- |
| Driver | Synthetic phone OTP, editable profile with contact email and verified phone display, vehicle onboarding, vehicle defaults and archival, compatible station discovery, place search, map and filters, station details and directions, one-hour checkout holds, test payments, booking history with status and IST date filters, filterable payment history with separate refund and decline entries, favorites, completed-booking reviews, complaint actions and refund details on each booking, in-app notifications. |
| Operator | Demo account creation with a dummy contact number and payout destination, editable contact and business profile, typed operator documents with previous versions, separate station and charger evidence uploads and submission history, station and charger submissions and revisions, multiple operating intervals, approved schedules, daily charger timelines with closed hours and pauses, filterable station session history, booking details with timestamps and masked driver contact, pause and resume, cancellation with a test refund, station-level complaints and review ratings, complaint resolution or rejection, escrow and redeemable balances, filterable per-booking earnings ledger, demo withdrawals with destination snapshots and payout references, listing appeals. |
| Admin | Platform overview with booking, escrow, commission, refund, and payout totals, verification activity for today and the last 30 days in IST, manual submission queue with exact evidence versions and missing-document checklist, configurable operator-type document requirements, individual synthetic document checks, sampled approvals, appeals and revocation, searchable driver and operator directories with operator type, listing verification and account filters, driver vehicle and booking counts and read-only payment and complaint history, station and charger states, operator documents and listing evidence, station suspension, reactivation and closure, complaint oversight, paginated test payment ledger and whole-platform money totals, withdrawal decisions with destination and history, booking defaults, append-only audit log. |
| Worker | Hold expiry, booking reminders, eligible escrow release, and synthetic per-document verification using captured policy and evidence versions. |

## Demo behavior and defaults

- Authentication uses signed JWT bearer tokens for all three roles. The web app stores them in an HTTP-only cookie, and PostgreSQL session checks enforce expiry, logout and account status. A locally generated JWT secret is kept in the ignored environment file.
- The checkout uses simulated payment attempts and refunds. Operators choose a demo wallet or demo bank transfer. The destination is captured on each withdrawal request, and paid requests receive a synthetic `DEMO-` reference. Test OTP codes work on synthetic numbers.
- The verifier accepts synthetic text markers `CHARGELINK DEMO: PASS` and `CHARGELINK DEMO: FAIL`, optionally followed by a second line of up to 80 ASCII letters, digits, underscores or hyphens as a unique demo reference. Other files and missing required documents go to manual review. Automatic fixture decisions are disabled by default. The worker stores per-file outcome, explanation, model label, score and risk, and checks matching proof bytes across operators, including historical documents.
- The admin overview counts a completed verification without an automatic approval or rejection as escalated. Errors are included in that count. Average time to result runs from submission to completion.
- Bookings start with a 15-minute hold, a 7-day advance window, a 10% platform commission, and escrow release eligibility 5 hours after the slot. The demo starts with a ₹100 minimum withdrawal and a 24-hour operator complaint appeal window. Admins can change these values for future activity.
- Operator-type profile evidence and two documents per station or charger are collected as synthetic uploads. Missing documents can still be sent to human review in the demo. Document versions and applicable verifier settings are captured on submission. Previous uploads remain available to their owner and admins. Existing single-file proofs retain their download routes and appear as uncategorized samples. Complaint attachments and verification files use private PostgreSQL storage.
- The operator directory summarizes station submissions and published approvals. Account status comes from the login record. Listing evidence shows the stored synthetic verification result for each submitted revision.

## Remaining work against the module specs

| Area | Work remaining |
| --- | --- |
| Driver and operator accounts | Live SMS OTP delivery, email and account verification. Production onboarding against the approved verification policy. |
| Verification | Select and configure a live verifier. Implement document authenticity, OCR, photo and coordinate cross-checks, production evidence encryption and retention, maximum batch size and operator-facing explanation settings. Validate decision thresholds and error scenarios with representative samples. |
| Money movement | Connect an approved payment and payout provider. Add signed webhook validation, provider reconciliation, late capture handling, and actual refunds and disbursements. |
| Notifications | Connect and validate push delivery. The local demo exposes the in-app inbox and reminders. |
| Product polish | Finish the remaining Figma interactions and visual details, including any charger-specific IQ or live telemetry shown by the design. Add richer history filters, CSV exports where required, geospatial queries for large catalogs, and the rest of the reporting and proof-review detail. |
