# EV Charger Platform — User Module Specification

Oct 30, 2026 · @Sarvesh

## 1. Overview and scope

The user module lets an EV driver find a compatible charging station, book a fixed one-hour slot, pay, and track sessions, payments and complaints. This document covers version 1.

**In scope**

- Sign-up, login and onboarding with vehicle details
- Location-based map with a sidebar for history and favorites
- Station detail view, slot selection and payment
- Session history, payment history, complaints, refunds
- Ratings and reviews, favorites, directions, notifications

## 2. Sign-up, login and onboarding

A new user cannot see the map until sign-up and the onboarding form are complete.

1. The user registers with name, email address and password. Returning users sign in with the registered email and password. The development build also displays the demo driver's email and password below the sign-in form.
2. The platform displays the registered email and collects basic profile details including a name and optional contact phone number.
3. The onboarding form collects the vehicle details listed in section 3.
4. The app asks for location permission.
5. On approval, the user lands on the map with nearby stations. If denied, the user can search a place or area manually.

Returning users skip onboarding and land directly on the map. Profile and vehicle details stay editable from the sidebar.

## 3. Vehicle profile

Each user has at least one vehicle, and the vehicle's connector type decides which stations are shown by default.

| Field | Purpose |
| --- | --- |
| Make and model | Display and reference |
| Registration number | Shown to the operator in booking details |
| Battery capacity (kWh) | Informs the expected power selection |
| Connector type | Filters compatible stations (CCS2, Type 2, CHAdeMO, etc.) |
| Maximum AC / DC charging rate (kW) | Warns if the chosen charger is slower or faster than the car supports |

A user can add several vehicles and mark one as default. At booking time the user picks which vehicle will charge, and that vehicle is stored on the booking so the operator sees it in the session record.

## 4. Map, discovery and sidebar

The home screen is a map of approved stations near the user's location, with a sidebar for personal history.

**Map**

- Shows only admin-approved, active stations that have at least one approved charger. Suspended and permanently closed stations are not shown.
- Default filter: connector types compatible with the user's selected vehicle. The user can clear or change filters.
- Other filters: charger type (AC / DC fast), power range, facilities, rating, availability today, private or authorized.
- Search by area or place name for users who deny location access.

**Vehicle switching.** The selected vehicle is clearly visible on the map. When the user switches to another vehicle, the connector filter and the stations shown update to that vehicle's connector type, so a user with vehicles on different connectors always sees compatible stations.

**Sidebar**

- Session history (past and upcoming bookings)
- Payment history
- Favorite stations
- My vehicles and profile
- Complaints and their status

## 5. Station detail page

Clicking a pin opens the station page. It shows:

- Station name, photos, address or approximate location (see open items for private hosts)
- Type: authorized station or private (cafe, villa, society)
- Chargers: each with charger type, connector type, power (kW) and price per hour
- Facilities: washroom, cafe, parking, waiting area, etc.
- Average rating and recent reviews
- Availability calendar with date picker and the one-hour slots for each charger
- Buttons: Book slot, Get directions, Save to favorites

Booked slots appear as unavailable to every user, which prevents double booking.

## 6. Slot and pricing rules

Every slot is exactly one hour, and the price is fixed per charger per hour.

- **Slot length:** fixed at 1 hour. No custom durations.
- **Price:** set by the operator per charger, based on charger type and power (kW), and approved by the admin. Price per booking = hourly rate of that charger.
- **Expected power:** the user chooses a charger by its power rating. This selects the charger and its rate; it does not change billing.
- **Slot grid:** slots start on the hour. The operator defines operating hours and which days a charger is available.
- **Advance booking window:** a maximum number of days ahead, configured by the admin (suggested: 7 days).
- **Booked slots:** a charger and slot combination can have only one confirmed booking.
- **Payment hold on selection:** once the user proceeds to payment, the slot is held for 15 minutes. If payment is not completed, the booking stays at pending payment and then expires, releasing the slot.

## 7. Booking and payment flow with booking states

Only a paid booking is ever confirmed, and a confirmed booking cannot be cancelled by the user.

&#91;embedded content: booking and payment flow · 3 decisions\]

Booking status and complaint status are tracked separately, so a booking stays confirmed while a complaint is open.

**Booking status**

| Status | Meaning |
| --- | --- |
| Pending payment | Awaiting payment; the slot is held for up to 15 minutes. |
| Expired | The payment deadline passed; the slot is released. |
| Confirmed | Payment successful; the slot shows as booked to everyone and the money sits in escrow. |
| Cancelled | The operator cancelled a confirmed booking and gave a reason; the user is refunded in full automatically. |
| Completed | The booking and escrow process is finished: the hold window ended and the funds were released to the operator or refunded to the user. |

**Complaint status**

| Status | Meaning |
| --- | --- |
| Raised | The user submitted the complaint during the hold window. |
| Under review | The operator or the admin is looking into it. |
| Rejected | The complaint was turned down. After an operator rejection the user can escalate to the admin, which puts it back under review. |
| Resolved | The complaint was accepted and the user is refunded from the held amount. |
| Withdrawn | The user withdrew the complaint before final resolution. It cannot be reopened or resubmitted for the same booking. |

A refund is recorded as a payment entry, not as a booking status. If a complaint is still open when the hold window ends, the funds stay in escrow until it is resolved, rejected or withdrawn.

**Checkout.** The selected vehicle is clearly visible on the checkout screen, together with the station, charger, slot and amount.

**Confirmation page.** After successful payment the user sees a confirmation page as proof of the reservation. It shows:

- Booking reference
- Station name and location
- Charger information
- The one-hour slot
- Selected vehicle
- Amount paid
- Directions, subject to the private-host rule in section 15

## 8. Session and payment history

Both histories live in the sidebar and are available only to returning users with at least one booking.

**Session history** (one row per booking)

| Column | Detail |
| --- | --- |
| Station and charger | Name, charger type, connector |
| Date and slot time | One-hour slot |
| Vehicle | The vehicle used for the booking |
| Status | Booking status (pending payment, expired, confirmed, completed) plus complaint status, if any |
| Actions | Open booking details (directions, rate and review, and complaints are handled there) |

The user can filter by status and date range.

**Booking details page.** Opening a booking from the history shows one page with everything about it, and it is the central place for booking-related actions (directions, raising or withdrawing a complaint, rating and reviewing). It shows:

- Booking ID
- Station details
- Charger details
- Selected vehicle
- Booking date and time
- Amount paid and payment status
- Booking status
- Complaint details, if applicable
- Refund details, if applicable

**Payment history**

- Amount paid, date and time, payment gateway reference
- Booking linked to the payment
- Refund entries, with amount and date, when a complaint is resolved in the user's favor

## 9. Complaints and refunds (user side)

The money stays in escrow until 5 hours after the slot ends, and the user can raise a complaint at any point in that window.

1. On a confirmed booking, a Report an issue button is available from the slot start until the hold window closes.
2. The user picks a category (charger faulty, operator unavailable, other), writes a description, and can attach photos.
3. The operator and the admin both see the complaint, and its status changes to under review once either starts looking at it.
4. If the operator accepts it, the complaint is marked resolved and the user is refunded from the held amount.
5. If the operator rejects it, the complaint is marked rejected and the user can escalate to the admin, which puts it back under review (assumed; see open items).
6. If no complaint is raised before the window ends, the funds are released to the operator, the booking is marked completed, and the user can no longer raise one.

The user sees complaint status at every step: raised, under review, rejected, resolved. One booking can have only one complaint, and the user can withdraw it before it is finally resolved (section 15).

## 10. Ratings and reviews, favorites, navigation

**Ratings and reviews**

- A user can rate a station from 1 to 5 stars and add a written review after a booking is completed.
- One review per booking; only users with a completed booking can review. A submitted review cannot be edited, but its author can delete it (section 15).
- The average rating shows on the map pin and the station page.

**Favorites**

- A heart icon on the station page and map pin saves the station.
- Saved stations appear in the sidebar, with quick access to the station page.

**Navigation and directions**

- A Get directions button opens the maps app with the station coordinates.
- For private hosts, directions are available once the booking is confirmed.

## 11. Notifications

| Event | When it is sent |
| --- | --- |
| Booking confirmation | Right after successful payment |
| Slot reminder | 1 hour before the slot starts |
| Payment pending | Once the user proceeds to payment, with the 15-minute deadline |
| Booking expired | When the 15-minute payment window passes without payment |
| Complaint status update | On every status change of a complaint |
| Refund credited | When a refund is processed |

Channels: in-app and push. There is no notification history page in version 1. The user is also notified, with the reason, when an operator cancels a booking.

## 12. Business rules summary

| # | Rule |
| --- | --- |
| BR1 | A user must complete onboarding, including at least one vehicle, before booking. |
| BR2 | Only admin-approved stations and chargers appear on the map. |
| BR3 | Every slot is one hour; price equals the charger's hourly rate. |
| BR4 | One charger and slot combination can have only one confirmed booking. |
| BR5 | A slot is held for 15 minutes after the user proceeds to payment; unpaid bookings expire. |
| BR6 | Users cannot cancel or reschedule a confirmed booking. The operator can cancel it with a mandatory reason, and the user is then refunded in full automatically. |
| BR7 | Payment is held in escrow until 5 hours after the slot ends. |
| BR8 | A complaint can be raised only during the hold window, once per booking. |
| BR9 | An accepted complaint refunds the user from the held amount. |
| BR10 | A review is allowed only for a completed booking, once per booking. |

## 13. Assumptions and open items to confirm

These items were not decided yet, so the document uses the default shown. Please confirm or change each one.

| # | Item | Assumed in this document |
| --- | --- | --- |
| 1 | Vehicles per user | Multiple, one marked default |
| 2 | Login method | Email and password, with public driver registration and a development demo account |
| 3 | Private host address visibility | Approximate location before booking, exact address and directions after confirmation |
| 4 | Complaint rejected by operator | User can escalate to the admin |
| 5 | Advance booking window | 7 days, configurable by the admin |
| 6 | Time zone | All slots in IST |
| 7 | Pending payment expiry | 15 minutes, then the booking expires and the slot is released |

## 14. Entities and attributes for ERD (user-side preview)

These are the entities this module needs. Operator and admin entities will be added when we document those modules.

| Entity | Key attributes | Relationships |
| --- | --- | --- |
| User | user\_id, name, optional phone, unique email, password\_hash, created\_at | Has many vehicles, bookings, favorites, reviews, complaints |
| Vehicle | vehicle\_id, user\_id, make, model, registration\_no, battery\_kwh, connector\_type, max\_ac\_kw, max\_dc\_kw, is\_default | Belongs to a user; used in bookings |
| Station | station\_id, operator\_id, name, type (authorized or private), lat, lng, facilities, status | Has many chargers, reviews |
| Charger | charger\_id, station\_id, charger\_type, connector\_type, power\_kw, price\_per\_hour, status | Belongs to a station; has many slots and bookings |
| Slot | slot\_id, charger\_id, start\_time, end\_time, status (available, held, booked) | Belongs to a charger; at most one confirmed booking |
| Booking | booking\_id, user\_id, vehicle\_id, charger\_id, slot\_id, amount, status, hold\_expires\_at, created\_at | Has one payment and at most one complaint and review |
| Payment | payment\_id, booking\_id, gateway\_ref, amount, commission, status, escrow\_release\_at | Belongs to a booking; has refund entries |
| Refund | refund\_id, payment\_id, complaint\_id, amount, refunded\_at | Linked to payment and complaint |
| Complaint | complaint\_id, booking\_id, user\_id, category, description, status, raised\_at | Belongs to a booking; has photos |
| Review | review\_id, booking\_id, user\_id, station\_id, rating, comment | One per completed booking |
| Favorite | user\_id, station\_id | Links users to stations |
| Notification | notification\_id, user\_id, type, message, read, sent\_at | Belongs to a user |

## 15. Historical data and edge cases (addendum, 30 October 2026)

Historical data takes priority over deletion: deleting, suspending or closing an entity never removes or alters past transactions.

**Historical data preservation**

- Use soft deletion or archival for any record that a past booking refers to.
- A booking keeps a snapshot of the vehicle, station, charger and price as they were at booking time.
- Users can always open past bookings, payments, complaints and reviews, even if the station or vehicle is no longer active.

**Vehicle deletion**

- A user can delete a vehicle from the vehicle profile. It leaves the active list and is not offered for new bookings.
- Past bookings keep showing the vehicle's make, model, registration number and specifications.
- An upcoming confirmed booking stays valid if its vehicle is deleted.

**Station suspension and permanent closure**

- Only the admin can suspend a station or close it permanently. Station status is one of active, suspended or permanently closed.
- Suspended and closed stations do not appear in discovery and cannot take new bookings.
- Their earlier bookings, payments, complaints and reviews stay visible to users, and the station data is retained.

**Favorites with inactive stations**

| Station status | Shown in favorites | Bookable from favorites |
| --- | --- | --- |
| Active | Normal | Yes |
| Suspended | Greyed out with the message "This charging station is temporarily unavailable." | No |
| Permanently closed | Greyed out with the message "This charging station has been permanently closed." and a remove button | No |

An inactive station stays in favorites until the user removes it.

**Reviews**

- One review per completed booking, with a 1 to 5 star rating and written text.
- A submitted review cannot be edited. The author can delete it, which does not delete the booking.
- The station's average rating is recalculated when a review is deleted.

**Complaint withdrawal**

- A user can withdraw a complaint while it is under investigation and not finally resolved. Its status becomes Withdrawn and the withdrawal is recorded in the complaint history.
- A withdrawn complaint cannot be reopened or resubmitted for the same booking.
- A complaint that already led to a refund or final resolution cannot be withdrawn.
- If the complaint is withdrawn before the escrow release deadline, the held funds can be released to the operator under the original escrow rules.
- The user gets a notification confirming the withdrawal.

**Notification history.** Version 1 has no notification history page or archive. Users get in-app and push notifications for booking, payment, complaint and refund events.

**Station location accuracy.** Station coordinates are verified before approval, so every approved station has valid coordinates. Directions use the stored coordinates. For private stations, the exact location is revealed only after booking confirmation.

**Additional business rules**

| # | Rule |
| --- | --- |
| BR11 | Deleting a vehicle must not affect historical bookings. |
| BR12 | Suspending or closing a station must not delete historical transactions. |
| BR13 | Inactive stations remain visible in favorites with a status indicator. |
| BR14 | Users can remove inactive stations from their favorites. |
| BR15 | Submitted reviews cannot be edited but can be deleted by their authors. |
| BR16 | Users can withdraw complaints before final resolution. |
| BR17 | Withdrawn complaints cannot be reopened or resubmitted for the same booking. |
| BR18 | Historical booking and payment information must remain accessible. |
| BR19 | Station coordinates must be verified before station approval. |

**Database considerations for the ERD**

| Entity | Consideration |
| --- | --- |
| Vehicle | Active or deleted status, or a soft-delete timestamp. |
| Booking | Snapshot of vehicle and station details at booking time. |
| Station | Statuses: active, suspended, permanently closed. |
| Favorite | Keep the user and station link even if the station becomes inactive. |
| Review | Deletable without deleting the booking. |
| Complaint | Withdrawn status; preserve complaint history. |

**Open question.** The addendum does not cover upcoming confirmed bookings at a station that is suspended or closed. A decision is needed on whether those bookings are cancelled with an automatic refund or stay valid.
