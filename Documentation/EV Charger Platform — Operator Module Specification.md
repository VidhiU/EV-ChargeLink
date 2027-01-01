# EV Charger Platform — Operator Module Specification

**Updated onboarding requirement.** Companies upload synthetic business registration and authorized signatory ID; private hosts upload synthetic identity proof and property permission. The operator dashboard shows missing credentials, automatic verification progress and manual-review findings. New listing submissions require the two consented credentials and may be automatically published when their AI and listing checks pass. Station and charger evidence remains optional and is checked for duplicates. This workflow supersedes the earlier manual-only approval description below.

30 October 2026 · Version 1.0 · Companion to the User Module Specification

## 1. Overview and scope

The operator module lets a charging company or a private host list stations, manage chargers and availability, handle bookings and complaints, and track earnings. Every station and every charger must be approved by the admin before users can see it.

**In scope**

- Operator sign-up and onboarding with dummy data
- Separate admin approval for each station and each charger, and for later changes
- Station and charger management, operating hours, pausing
- Station dashboard with today's availability and session history
- Booking details, operator cancellation with a reason
- Complaint handling, reviews, notifications
- Wallet: pending and redeemable balance, commission, payout history, withdrawal requests

## 2. Operator types and account

| Type | Examples |
| --- | --- |
| Authorized company | A charging company with many stations, each with several charger points |
| Private host | A cafe, villa, society or farmhouse owner with one or a few chargers |

- Each operator account has exactly one login.
- One operator can own many stations at different locations, and each station can have many chargers.
- Both types follow the same approval workflow.

## 3. Onboarding

Onboarding collects only dummy data in version 1. The platform does not accept real identity proofs, ownership documents or banking details.

| Step | Data collected |
| --- | --- |
| Operator profile | Operator type, company or host name, contact name, dummy phone and email |
| Station details | Name, type (authorized or private), address, map pin with coordinates, photos, facilities |
| Charger details | Charger type (AC or DC), connector type, power in kW, price per hour |
| Operating hours | Days and hours when each charger is open |
| Payout account | A placeholder account used for withdrawal requests |

After onboarding, the operator submits the station and its chargers for approval.

## 4. Approval workflow

Approval is separate for every station and for every charger. The same states apply to both.

| State | Meaning | Moves to |
| --- | --- | --- |
| Draft | The operator is still filling in details; the admin cannot see it yet. | Submitted |
| Submitted | Sent to the admin and waiting. | Under review |
| Under review | The admin is checking the details. | Approved or Rejected |
| Approved | The admin approved it; it can go live for users. | Changes go through a change request |
| Rejected | The admin rejected it and gave a written reason. | Resubmitted |
| Resubmitted | The operator fixed the issues and sent it again. | Under review |

**Rules**

- A charger appears on the map only when the charger is approved, its station is approved, and the station is active (not paused, suspended or closed).
- Adding a new charger to an approved station does not take the station offline; only the new charger goes through approval.
- Any change to the price or the charging infrastructure is first approved by the admin and only then becomes visible to users. Until then, users keep seeing the last approved version.
- Existing bookings keep the price and details they were made with.

## 5. Station and charger management

- The operator can add several stations and several chargers per station.
- A station list shows each station's approval state and its availability state: active, paused, suspended (admin) or closed (admin).
- **Operating hours:** the operator sets the days and hours for each charger. Slots are one hour long.
- **Slot creation:** slots are not created in advance. A slot record is created when a user proceeds to book it, and availability is the operating hours minus slots already held or booked.
- **Pausing:** the operator can pause a station or a single charger and resume it later. A pause stops new bookings and hides the charger from users. Confirmed bookings stay valid unless the operator cancels them (section 8).
- Only the admin can suspend or permanently close a station.

## 6. Station dashboard

Clicking a station opens its dashboard. For example, the operator picks a station in Kothrud, Mayur Colony.

- **Today:** the first view, showing today's availability for each charger as a timeline of one-hour slots, marked available, held, booked, outside operating hours or paused.
- **Session history:** all past sessions for the station, with sorting and filters by date range, charger, booking status, payment status and complaint status.
- **Complaints:** complaints on this station's bookings.
- **Reviews:** ratings and reviews for this station.
- **Chargers:** the chargers at this station with their approval and availability states.

## 7. Booking and session details

Each booking opens a details page for the operator.

| Group | Fields shown |
| --- | --- |
| Booking | Booking ID, booking status, slot date and time, all timestamps (created, paid, confirmed, completed or cancelled) |
| User | First name only, phone number masked |
| Vehicle | Registration number, make and model |
| Charging | Charger type, connector type, power in kW |
| Payment | Amount paid, 10% commission, operator share, payment status |
| Complaint and refund | Complaint details and refund details, if applicable |

The user's full name and phone number are never shown. This also reduces off-platform deals between users and operators.

## 8. Operator cancellation

An operator cannot cancel without giving a reason, but can cancel a confirmed booking when something goes wrong, such as a charger breakdown.

1. The operator opens a confirmed booking and chooses Cancel booking.
2. The operator must pick a reason category and write a short explanation.
3. The booking status becomes Cancelled.
4. The user is refunded in full automatically from the held amount, with no complaint needed.
5. The operator's pending balance for that booking is removed.
6. The user is notified with the reason, and the admin can see the cancellation and its reason.

Rules: only confirmed bookings can be cancelled, and only before the slot ends. A cancelled booking cannot receive a complaint or a review. Users still cannot cancel their own bookings.

## 9. Complaints

The operator sees every complaint raised on bookings at their stations, across all stations.

- Each complaint shows the booking, the user's first name, category, description, photos and status history.
- The operator accepts or rejects it. A rejection needs a written remark.
- Accepting refunds the user from the held amount and marks the complaint Resolved.
- After a rejection the user can escalate to the admin, which puts the complaint back under review.
- Withdrawn complaints stay visible with the Withdrawn status.
- The five complaint statuses are the same as in the user module: raised, under review, rejected, resolved, withdrawn.
- Operators cannot raise support tickets or complaints of their own to the admin in version 1.

## 10. Wallet and payouts

The wallet tab shows the money side of every booking. Example: a ₹500 booking gives a ₹50 commission to the admin and a ₹450 operator share.

| Item | Meaning |
| --- | --- |
| Pending balance | Operator shares still in escrow; not withdrawable |
| Redeemable balance | Shares released after the hold window; available to withdraw |
| Commission | How much commission went to the admin, per booking and in total |
| Payout history | Every withdrawal request and its outcome |
| Withdrawal request | The operator requests an amount from the redeemable balance |

- The operator share enters the pending balance when the user pays.
- It moves to the redeemable balance when the hold window ends with no complaint, or when a complaint is closed in the operator's favor.
- A refund or an operator cancellation removes that booking's share from the pending balance.
- A withdrawal cannot exceed the redeemable balance and must meet a minimum amount set by the admin.
- The admin processes withdrawals to the placeholder payout account and marks them paid.

## 11. Reviews

- The operator sees all ratings and reviews for their stations and the average rating.
- A review deleted by its author disappears and the average is recalculated.
- Replying to reviews is not available in version 1.

## 12. Notifications

| Event | Sent to |
| --- | --- |
| New booking confirmed | Operator |
| Booking cancelled by the operator | Operator (confirmation) and user |
| Complaint raised, withdrawn or escalated | Operator |
| Station, charger or change request approved or rejected, with reason | Operator |
| Balance moved from pending to redeemable | Operator |
| Withdrawal request paid or rejected | Operator |
| Station suspended or closed by the admin | Operator |

Channels are in-app and push, the same as the user module.

## 13. Historical data preservation

- Pausing, suspending, closing, deleting a charger or changing a price never alters or removes past bookings, payments, complaints or reviews.
- A booking keeps a snapshot of the station, charger and price as they were when it was made.
- Chargers and stations referenced by past bookings are soft-deleted or archived, never physically deleted.
- The operator can always open past sessions, wallet entries and complaints.

## 14. Business rules summary

Numbering continues from the user module (BR1 to BR19).

| # | Rule |
| --- | --- |
| BR20 | Each station and each charger needs separate admin approval before going live. |
| BR21 | Approval states are draft, submitted, under review, approved, rejected and resubmitted. |
| BR22 | A price or infrastructure change is visible to users only after admin approval. |
| BR23 | The operator can pause their own station or charger; pausing stops new bookings only. |
| BR24 | Slots are one hour long, inside the operator's operating hours, and created when a user starts booking. |
| BR25 | The operator can cancel a confirmed booking only with a mandatory reason; the user is refunded in full automatically. |
| BR26 | The operator sees the user's first name and a masked phone number only. |
| BR27 | Operators cannot raise support tickets; they handle complaints on their own bookings. |
| BR28 | Each operator account has one login. |
| BR29 | A 10% commission is deducted from every booking; the rest goes to the operator's pending balance. |
| BR30 | Pending balance cannot be withdrawn until released after the hold window. |
| BR31 | Withdrawals come only from the redeemable balance and must meet the minimum amount. |
| BR32 | Onboarding uses dummy data only; no real proofs or bank details. |
| BR33 | Historical data stays accessible after any change, pause, suspension or deletion. |

## 15. Assumptions and open items to confirm

| # | Item | Assumed in this document |
| --- | --- | --- |
| 1 | When an operator can cancel | Any confirmed booking, until the slot ends |
| 2 | Pausing with upcoming bookings | Confirmed bookings stay valid unless the operator cancels them |
| 3 | Admin suspends or closes a station with upcoming confirmed bookings | Those bookings are cancelled and refunded automatically |
| 4 | Which changes need admin approval | Price, charger type, connector, power, location, facilities and photos |
| 5 | Withdrawal handling | Admin marks it paid; statuses are requested, paid and rejected; the minimum amount is an admin setting |
| 6 | Slot record creation | Created when the user proceeds to payment (held) and becomes booked after payment |
| 7 | Booking status for operator cancellation | A new status, Cancelled, is added to the four in the user module |

## 16. Entities and attributes for ERD (operator-side preview)

| Entity | Key attributes | Relationships |
| --- | --- | --- |
| Operator | operator\_id, type, name, contact details, login credentials, status | Has many stations and withdrawal requests |
| Station | station\_id, operator\_id, name, type, address, lat, lng, facilities, photos, approval\_status, availability\_status | Has many chargers; belongs to an operator |
| Charger | charger\_id, station\_id, charger\_type, connector\_type, power\_kw, price\_per\_hour, operating days and hours, approval\_status, availability\_status | Belongs to a station |
| ApprovalRecord | record\_id, entity\_type, entity\_id, status, admin\_id, reason, created\_at | One per approval decision on a station or charger |
| ChangeRequest | request\_id, entity\_type, entity\_id, old\_values, new\_values, status, reason, created\_at | Created when an approved record is edited |
| Booking (additions) | cancelled\_by, cancel\_reason\_category, cancel\_reason\_text, cancelled\_at | Extends the user-module booking |
| WalletEntry | entry\_id, operator\_id, booking\_id, gross\_amount, commission, operator\_share, status (pending, redeemable, reversed, withdrawn), released\_at | One per booking |
| WithdrawalRequest | request\_id, operator\_id, amount, status, requested\_at, processed\_at, payout\_reference | Belongs to an operator |
| Complaint (additions) | operator\_remark, decided\_by, decided\_at | Extends the user-module complaint |

Balances shown on the wallet are calculated from WalletEntry and WithdrawalRequest rows.
