# ChargeLink feature status

This page describes the local demo. The original module Markdown files are the requirements for the finished product. The [handoff](<Developer Handoff.md>) explains where to make changes and which invariants to test.

## Local workflows

| Module | Available workflow |
| --- | --- |
| Driver | Synthetic phone OTP, profile and vehicle onboarding, vehicle defaults and archival, compatible station discovery, place search, map and filters, station details and directions, one-hour checkout holds, test payments, booking history with status and IST date filters, payment history, favorites, completed-booking reviews, complaints and escalation, in-app notifications. |
| Operator | Demo account creation, station and charger submissions and revisions, multiple operating intervals, approved schedules, availability, filterable station session history, booking details with timestamps and masked driver contact, pause and resume, cancellation with a test refund, complaint resolution or rejection, escrow and redeemable balances, demo withdrawals, station reviews, listing appeals. |
| Admin | Platform overview, manual submission queue, synthetic verification results and settings, sampled approvals, appeals and revocation, read-only driver and operator directories, station suspension, reactivation and closure, complaint oversight, test payments and escrow, withdrawal decisions, booking defaults, append-only audit log. |
| Worker | Hold expiry, booking reminders, eligible escrow release, and synthetic verification. |

## Demo behavior and defaults

- The checkout uses simulated payment attempts and refunds. Admins mark payouts against a demo destination. Test OTP codes work on synthetic numbers.
- The verifier recognizes only the exact test contents `CHARGELINK DEMO: PASS` and `CHARGELINK DEMO: FAIL`. Other files go to manual review in development. Automatic fixture decisions are disabled by default. The worker records the outcome and a model label and checks for exactly matching proof bytes across operators.
- Bookings start with a 15-minute hold, a 7-day advance window, a 10% platform commission, and escrow release eligibility 5 hours after the slot. The demo starts with a ₹100 minimum withdrawal and a 24-hour operator complaint appeal window. Admins can change these values for future activity.
- Optional listing and complaint attachments use private PostgreSQL storage for the demo. Existing approvals from before the verification migration can enter manual review directly.

## Remaining work against the module specs

| Area | Work remaining |
| --- | --- |
| Driver and operator accounts | Live SMS OTP delivery and account verification. Complete the remaining profile and operator onboarding screens and business-proof collection against the approved production policy. |
| Verification | Select and configure a live verifier. Implement document authenticity, OCR, photo and coordinate cross-checks, per-operator document requirements, retention, and evidence storage. Validate the decision thresholds and error scenarios with representative samples. |
| Money movement | Connect an approved payment and payout provider. Add signed webhook validation, provider reconciliation, late capture handling, and actual refunds and disbursements. |
| Notifications | Connect and validate push delivery. The local demo exposes the in-app inbox and reminders. |
| Product polish | Finish the remaining Figma interactions and visual details, including any charger-specific IQ or live telemetry shown by the design. Add richer history filters, CSV exports where required, geospatial queries for large catalogs, and the rest of the reporting and proof-review detail. |
