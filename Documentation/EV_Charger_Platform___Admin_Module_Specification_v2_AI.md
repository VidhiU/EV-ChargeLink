# EV Charger Platform — Admin Module Specification (AI-Assisted)

**Updated verification scope.** Authorized company operators must submit business registration and authorized signatory ID. Private hosts must submit identity proof and property ownership or permission. The platform automatically checks only these credentials and reuses the checked versions for listing submissions. Optional station and charger evidence receives exact-duplicate checks. A passing operator credential review with clear duplicate and technical checks allows automatic publication, including the first station. Failed, uncertain, duplicate or technical-risk findings go to manual review. Missing credentials block new submissions. These decisions supersede the earlier photo AI, minimum prior approval and automatic rejection rules in this document; retained historical submissions keep their captured policy.

20 November 2026 · Version 2.0 · Companion to the User and Operator Module Specifications

> **What changed from version 1.0:** the admin no longer reviews every submission by hand. An AI verification engine checks the documents an operator uploads, and it automatically approves, rejects or escalates each station, charger and change request. The admin handles exceptions, oversight, complaints, money and platform settings.

## 1. Overview and scope

The admin is the governing body of the platform. The admin oversees operators, stations and users, handles the exceptions the AI cannot decide, decides escalated complaints, processes withdrawals, and controls the platform and AI settings. The AI verification engine is a platform component that works on the admin's behalf and under the admin's control.

**In scope**

- AI document verification and automatic approval of stations, chargers and change requests
- Revocation of AI decisions and sample-based audit of auto-approvals
- Operator list and the stations under each operator
- Station suspension and permanent closure
- User list
- Complaint oversight and decisions on escalated complaints
- Payments, escrow and commission overview
- Withdrawal requests
- Platform and AI settings, and an audit log


## 2. Admin account

- one admin role with full access. Accounts are created internally, not through public sign-up.
- Every admin action, and every AI decision, is recorded in an audit log (section 14).

## 3. Dashboard

The dashboard shows totals, the work waiting for the admin, and how the AI is performing.

| Group | Items |
| --- | --- |
| AI activity | Auto-approved, auto-rejected and escalated counts for today and for the last 30 days; average processing time; items where the AI failed or timed out |
| Platform totals | Operators, stations, chargers, users, bookings |
| Money | Amount held in escrow, commission earned, total paid out to operators |

## 4. Operator management

The admin sees every registered operator and the stations under each.

- **Operator list:** searchable and filterable, showing operator name, type (authorized company or private host), number of stations, verification status and account status.
- **Operator detail:** the operator's profile summary, uploaded documents with their verification results, and the list of all stations under that operator. For example, a company called Charge Your EV with stations at several locations shows each of them here.
- **Station row:** name, location, approval state, availability state (active, paused, suspended, closed) and number of chargers. Opening a station shows its chargers and their states.
- The admin can suspend or permanently close a station from here (section 7).

## 5. AI verification and approval

Operators upload real documents during onboarding (see section 5.1). Every station, charger and change request that an operator submits is verified by the AI engine before anything reaches the admin.

### 5.1 Documents collected

| Operator type | Required documents |
| --- | --- |
| Authorized company | Business registration or license, authorized signatory ID |
| Private host | Identity proof, property ownership or permission proof, recent utility bill |
| Every station | Photos of the charging setup and installation, with the map pin set |
| Every charger | Charger specification or datasheet, photo of the charger and connector |

The required document types per operator type are an admin setting (section 12). The payout account stays a placeholder in version 1.

### 5.2 What the AI checks

| Check | What it does |
| --- | --- |
| Document authenticity | Looks for tampering, edited or forged text, mismatched fonts, copy-paste artefacts, and low-quality or recycled images |
| Data extraction and cross-check | Reads names, ID numbers, addresses and registration numbers, and compares them with what the operator typed |
| Format and validity | Checks ID and tax number formats, document expiry, and name and address consistency across documents |
| Photo verification | Checks that the photos show a real charger and setup, whether they are stock or internet images, and whether any GPS metadata matches the pinned location |
| Charger plausibility | Checks that power (kW), connector type and price per hour are reasonable for the charger type |
| Duplicate and fraud detection | Detects the same documents, photos or coordinates used by another operator, and patterns of repeated rejected submissions |

Each check produces a result, a severity and a plain-language explanation. The engine combines the checks into an overall **confidence score** and a **risk level** (low, medium, high).

### 5.3 Decision outcomes

| AI result | Condition | What happens |
| --- | --- | --- |
| **Pass** | All checks clear and confidence is at or above the auto-approve threshold | The item is approved automatically, recorded as approved by AI, and can go live. The operator is notified. |
| **Fail** | A clear tampering signal, a data mismatch, an exact duplicate, or confidence below the auto-reject threshold | The item is rejected automatically with the reasons, and the operator can fix and resubmit. |
| **AI error** | The engine fails or times out | The item goes to manual review. It is never auto-approved. |

### 5.4 Approval states

The approval states from the operator module stay the same: draft, submitted, under review, approved, rejected and resubmitted.

### 5.6 Change requests

Changes to price, charger type, connector, power, location, facilities and photos go through the same AI verification. A passing change request replaces the previous version for users automatically; until a change is approved, users keep seeing the last approved version.

### 5.7 Rules for all approvals

- Station and charger approvals are separate decisions.
- A charger appears on the map only when the charger is approved, its station is approved, and the station is active.
- Every decision, whether by the AI or an admin, is kept in the approval history with the reason, the decision-maker, the AI score and the time.
- The operator is shown the reasons for a rejection. How much detail the AI's explanation shows is an admin setting (see section 15).

## 6. Manual review queue and AI oversight

### 6.2 Revoking an AI approval

- The admin can revoke any approval at any time, including AI approvals, with a mandatory reason.
- Revoking suspends the station or charger in the same way as section 7.
- Upcoming confirmed bookings are cancelled and refunded in full automatically.
- The operator can fix the issue and resubmit, which sends the item through verification again.


### 6.4 Appeals
A rejected operator can request a manual review once per rejection. The request goes to the manual review queue, and the admin's decision is final.

## 7. Station governance
Only the admin can suspend or permanently close a station. The operator can only pause.

| Action | Effect |
| --- | --- |
| Suspend | Station is hidden from discovery and takes no new bookings; it can be reactivated later |
| Permanently close | Same, but final; the station cannot be reactivated |

- A reason is mandatory for both actions, and the operator is notified.
- Upcoming confirmed bookings at the station are cancelled and the users are refunded automatically in full (assumed; see section 16).
- All past bookings, payments, complaints and reviews are retained.
- Suspended and closed stations stay visible in users' favorites with the status messages defined in the user module.

## 8. User management

- **User list:** searchable list of all registered users showing name, masked or full contact details, join date, number of vehicles and number of bookings.
- **User detail (read only):** profile, vehicles, booking history, payments and complaints.
- The admin cannot edit, suspend or delete users in version 1.

## 9. Complaint oversight

The admin sees every complaint on the platform with its full status history. Complaint statuses are raised, under review, rejected, resolved and withdrawn.

- **Escalations:** when an operator rejects a complaint and the user escalates, it returns to under review and the admin decides.
- **Admin decision:** resolve, which refunds the user from the held amount, or reject, which closes it. A written remark is mandatory.
- Complaints still open when the hold window ends keep the funds in escrow until the complaint is resolved, rejected or withdrawn.
- The admin also sees every booking cancelled by an operator, with the reason.
- Complaint decisions are made by people. The AI does not decide complaints in version 1.

## 10. Payments, escrow and commission

- **Payments list:** every payment with the booking, amount, commission, operator share and escrow state (held, released, refunded).
- **Escrow:** the platform holds each payment until 5 hours after the slot ends. The release is automatic when no complaint is open.
- **Commission:** 10% of each booking goes to the admin; for a ₹500 booking that is ₹50, and ₹450 goes to the operator's pending balance.
- **Totals:** amount currently held, commission earned, refunds issued and amounts paid out.

## 11. Withdrawal requests

| Status | Meaning |
| --- | --- |
| Requested | The operator asked to withdraw from the redeemable balance |
| Paid | The admin processed it to the placeholder payout account and marked it paid |
| Rejected | The admin rejected it with a written reason; the amount returns to the redeemable balance |

The admin sees the operator, amount, redeemable balance at request time and the history of earlier payouts.

## 12. Platform and AI settings

| Setting | Initial value |
| --- | --- |
| Commission rate | 10% |
| Escrow hold after slot end | 5 hours |
| Payment hold on slot selection | 15 minutes |
| Maximum advance booking window | 7 days |
| Minimum withdrawal amount | To be set by the admin |
| Auto-approve confidence threshold | To be set by the admin (start strict) |
| Auto-reject confidence threshold | To be set by the admin |
| Audit sample share of auto-approvals | To be set by the admin |
| Prior approvals before an operator can be auto-approved | 1 (the first station always goes to manual review) |
| Maximum chargers in one submission before manual review | To be set by the admin |
| Required document types per operator type | As in section 5.1 |
| Detail level of AI explanations shown to operators | Short reason categories |

A changed setting applies only to future bookings and future verifications. Existing bookings and past decisions keep the values they were made with.

## 13. Notifications

**Admin notifications**

| Event |
| --- |
| An item sent to the manual review queue |
| An appeal from a rejected operator |
| AI failed or timed out on a submission |
| An auto-approved item flagged by the audit sample |
| Complaint escalated to the admin |
| New withdrawal request |
| Booking cancelled by an operator |

**Operator notifications from the AI flow:** approved by AI, rejected by AI with reasons, sent to manual review, and approval revoked by the admin.

As in the other modules, historical data stays accessible after any status change.

## 14. Audit log

Every admin action and every AI decision (approval, rejection, escalation, revocation, suspension, closure, complaint decision, withdrawal decision, settings change) is recorded with who or what made it, what, when and the reason. For AI decisions, the record includes the confidence score, risk level, flags and model version. Records are never edited or deleted.

## 15. Privacy, security and AI governance

- Uploaded documents are visible only to the admin and the owning operator, and are stored with access control and encryption.
- A retention period for documents is set by the platform. The period and deletion rules should follow applicable data-protection law (for example India's DPDP Act).
- The AI is limited to the checks in section 5.2. It does not make decisions about users.
- Every model version used is recorded with each decision so past decisions can be explained and reviewed.
- Because verification has no government database check in version 1, the AI cannot confirm that a well-made forgery is genuine. The safeguards in sections 5.5, 6.2, 6.3 and 11 exist for this reason.
- Showing operators detailed AI reasons helps honest operators fix problems but also lets bad actors tune forgeries, so the detail level is an admin setting.

## 16. Business rules summary

Numbering continues from the operator module (BR1 to BR33). Version 1.0 BR34, BR39 to BR44 are retained or updated; new AI rules are added.

| # | Rule |
| --- | --- |
| BR34 | Stations, chargers and change requests are approved by the AI engine or by the admin; there is no other approver. |
| BR35 | Every rejection needs a written reason, either from the admin or generated by the AI. |
| BR36 | Only the admin can suspend or permanently close a station, and a reason is mandatory. |
| BR37 | A permanently closed station cannot be reactivated; a suspended one can. |
| BR38 | Suspension or closure cancels upcoming confirmed bookings with a full automatic refund. |
| BR39 | The admin decides complaints escalated after an operator rejection. |
| BR40 | The admin processes withdrawal requests and can only pay from the operator's redeemable balance. |
| BR41 | The commission rate, escrow hold, payment hold, booking window, minimum withdrawal and AI thresholds are admin settings and apply to future bookings and verifications only. |
| BR42 | The admin has read-only access to user data in version 1. |
| BR43 | Every admin action and AI decision is written to the audit log, which cannot be edited. |
| BR44 | Admin and AI decisions never alter or remove past bookings, payments, complaints or reviews. |
| BR45 | Operators must upload the required documents before submitting a station or charger. |
| BR46 | The AI engine verifies every submission and every change request before it can go live. |
| BR47 | The AI may auto-approve a pass and auto-reject a clear fail; uncertain results go to the admin. |
| BR48 | Every AI decision is stored with its score, reasons, model version and time. |
| BR49 | If the AI fails or times out, the item goes to manual review and is never auto-approved. |
| BR50 | The admin can revoke any approval, including an AI approval, with a mandatory reason. |
| BR51 | The first station of a new operator, duplicate-flagged items and appeals always go to manual review. |
| BR52 | A share of auto-approvals is sampled for admin audit. |
| BR53 | A rejected operator can appeal once per rejection; the admin's decision is final. |
| BR54 | The first withdrawal of an AI-approved operator needs the admin's approval. |
| BR55 | Uploaded documents are visible only to the admin and the owning operator. |

## 18. Assumptions and open items to confirm

| # | Item | Assumed in this document |
| --- | --- | --- |
| 1 | Station suspended or closed with upcoming confirmed bookings | Cancelled and refunded in full automatically (this also answers the open question in the user module) |
| 2 | Admin roles | One admin role with full access |
| 3 | Admin access to user contact details | Shown in the user list; masking can be added if you prefer |
| 4 | Suspended station | Can be reactivated; permanently closed cannot |
| 5 | Settings changes | Apply to future bookings and verifications only |
| 6 | Minimum withdrawal amount | Left for the admin to set |
| 7 | Going live after an AI pass | Immediately, with no extra operator step |
| 8 | Auto-reject by the AI | Allowed for clear fails; all other non-passes go to the admin |
| 9 | First withdrawal of an AI-approved operator | Needs the admin's approval |
| 10 | Thresholds for auto-approve and auto-reject | Set by the admin; start strict and loosen as accuracy is proven |
| 11 | Document types per operator type | As in section 5.1; adjustable in settings |
| 12 | Document retention period | To be decided with legal advice |
| 13 | Detail of AI reasons shown to operators | Short reason categories, adjustable in settings |
| 14 | Government database verification | Not in version 1 |

## 19. Entities and attributes for ERD (admin-side preview)

| Entity | Key attributes | Relationships |
| --- | --- | --- |
| Admin | admin\_id, name, email, login credentials, status | Performs manual approvals, revocations, decisions and audit entries |
| AuditLog | log\_id, actor\_type (admin or AI), actor\_id, action, entity\_type, entity\_id, reason, created\_at | Written for every admin action and AI decision |
| PlatformSetting | setting\_key, value, updated\_by, updated\_at | Read by booking, escrow, wallet and verification logic |
| Document | document\_id, owner\_type, owner\_id, document\_type, file\_reference, status, uploaded\_at | Belongs to an operator, station or charger; has verification results |
| VerificationResult | result\_id, entity\_type, entity\_id, risk\_level, confidence\_score, outcome (pass, uncertain, fail, error), model\_version, created\_at | One per verification run; has many flags |
| VerificationFlag | flag\_id, result\_id, document\_id, check\_type, severity, explanation, evidence\_reference | Belongs to a verification result |
| ApprovalRecord (additions) | decided\_by\_type (AI or admin), verification\_result\_id, overridden\_ai (yes or no) | Extends the operator-module approval record |
| Appeal | appeal\_id, approval\_record\_id, operator\_id, reason, status, decided\_by, decided\_at | Created when a rejected operator asks for manual review |
| Station (additions) | suspended\_or\_closed\_by, status\_reason, status\_changed\_at, approved\_by\_type | Extends the operator-module station |
| Complaint (additions) | escalated\_at, admin\_decision, admin\_remark | Extends the complaint entity |
| WithdrawalRequest (additions) | processed\_by, reject\_reason, requires\_admin\_approval | Extends the operator-module withdrawal request |

## 20. Cross-module entity list for the ERD

One list of every entity across the three modules, to start the ERD from.

| Entity | Module | Main relationships |
| --- | --- | --- |
| User | User | Has many vehicles, bookings, favorites, reviews, complaints, notifications |
| Vehicle | User | Belongs to a user; used by bookings |
| Station | Operator | Belongs to an operator; has many chargers, reviews, documents |
| Charger | Operator | Belongs to a station; has many slots, bookings and documents |
| Slot | User and Operator | Belongs to a charger; at most one confirmed booking |
| Booking | User | Links user, vehicle, charger, slot; has one payment, at most one complaint and review |
| Payment | User | Belongs to a booking; has refunds and a wallet entry |
| Refund | User | Linked to a payment and, if any, a complaint or cancellation |
| Complaint | User | Belongs to a booking; has a status history |
| Review | User | One per completed booking |
| Favorite | User | Links a user and a station |
| Notification | All | Belongs to a user, operator or admin |
| Operator | Operator | Has many stations, documents, wallet entries, withdrawal requests |
| ApprovalRecord | Operator and Admin | Decision history for stations and chargers, by AI or admin |
| ChangeRequest | Operator and Admin | Pending price or infrastructure changes; verified by the AI |
| Document | Operator and Admin | Uploaded proofs and photos; has verification results |
| VerificationResult | Admin | AI outcome, score and model version per submission |
| VerificationFlag | Admin | Individual findings from a verification run |
| Appeal | Operator and Admin | Request for manual review after a rejection |
| WalletEntry | Operator | One per booking; pending, redeemable, reversed or withdrawn |
| WithdrawalRequest | Operator and Admin | Belongs to an operator; processed by an admin |
| Admin | Admin | Makes decisions and audit entries |
| AuditLog | Admin | One entry per admin action or AI decision |
| PlatformSetting | Admin | Key and value settings, including AI thresholds |
