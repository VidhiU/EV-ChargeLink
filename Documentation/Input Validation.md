# ChargeLink input validation

The forms show a message when a required field is empty, a value has the wrong format, or a request fails a business rule. FastAPI checks submissions again. A form can report several invalid fields together. PostgreSQL enforces uniqueness for account emails and contact numbers.

## Contact numbers and accounts

| Role | Contact number | Sign-in and registration |
| --- | --- | --- |
| Driver | Optional. Include `+` and the country code, then digits only. The full number contains 8 to 15 digits, and its first digit is 1 to 9. For India, enter `+91` followed by the 10 digits of the number. Spaces, hyphens and brackets inside the number are invalid. | Sign in with the registered email and password. Signup requires a name, a valid email, and matching passwords. |
| Operator | The development signup form requires `+919000001` followed by three digits, such as `+919000001001`. A development operator can remove the number in their profile. When supplied again, it must use the same format and be available. | Sign in with the registered email and password. Development signup requires a contact name, business or host name, operator type, and a valid address ending in `.test`. |
| Admin | The admin workspace does not ask for a contact number. | Administrators sign in with their provisioned email and password. |

There is no shared phone number. A saved number must be unique across all accounts. The sample accounts in the main database start with blank contact numbers. ChargeLink checks the number's format and uniqueness. Sign-in uses email, with no phone OTP.

New passwords must be 12 to 256 characters and include a non-space character. Confirmations must match where shown. Changing a password also requires the current password and a different replacement.

## Main form rules

| Form | Rules |
| --- | --- |
| Driver and operator profiles | Required names must contain text, up to 120 characters. The registered sign-in email is shown as read-only. |
| Vehicles | Make and model are required and can be up to 80 characters each. Registration is 3 to 32 characters. Select a supported connector and enter a positive battery capacity. Optional AC and DC limits must be positive when entered. Capacity and power accept up to two decimal places. |
| Stations | Enter a name, station type, street address, public area, and coordinates. The street address allows up to 300 characters. Latitude allows −90 to 90, longitude −180 to 180, with up to six decimal places. Users can enter coordinates, search for an address, or place a pin. |
| Chargers | Select a charging mode and supported connector, and enter positive rated power and hourly price. On submission, include at least one operating interval and no more than 28 intervals per week. Each interval needs a full one-hour slot starting on the hour, and intervals on the same day cannot overlap. A batch supports one to ten chargers. Drafts can be saved before all required details are ready. |
| Documents and photos | Profile verification accepts JPEG, PNG, WebP and readable, unencrypted PDFs up to five pages. Gallery and complaint photos accept JPEG, PNG and WebP. The file limit is 2 MB per file and 8 MB per form, with up to four gallery or complaint photos. |
| Booking and search | The slot must be open, within the booking window, compatible with the selected vehicle, and still available at checkout. Date ranges must be in order. Minimum charger power may not exceed maximum charger power. |
| Reviews, decisions and payouts | Reviews use ratings from 1 to 5. Complaints need a category and description. Cancellation and review decisions require a reason where marked on the form. Withdrawal amounts must meet the configured minimum and fit the operator's redeemable balance. Admin settings are checked against their field limits. |
