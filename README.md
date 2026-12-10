# Allygrin Pharma Sales Management

A self-contained Python application with CRM, Daily Call Report (DCR), and order workflows using a responsive browser interface and persistent SQLite storage. The CRM manages farm records, multiple in-charges and phone numbers, category capacities, billing and delivery addresses, and farm profiles. DCR visits link to those same CRM farm records. No sample customer records are created.

## Run

Requires Python 3.10 or newer; there are no third-party package dependencies.

```bash
python crm_server.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The database is created at `data/crm.sqlite3`. Set `CRM_DB_PATH` to use a shared database location, or set `CRM_HOST` and `CRM_PORT` to change the server binding and port. DCR uses India's states and union territories by default. Set `DCR_REGIONS` to a comma-separated list to replace those options. `DCR_REPRESENTATIVE_ID` is retained for legacy deployments without registered users; authenticated sessions attribute new activity to the signed-in user.

### Persistent storage on Render

Render's normal application filesystem is temporary. For a Render deployment, add a persistent disk in the service's **Disks** settings, mount it at `/var/data`, and set `CRM_DB_PATH` to `/var/data/crm.sqlite3`. When running on Render without an explicit `CRM_DB_PATH`, the application now uses that path by default. The persistent disk must be attached before deployment; otherwise `/var/data` is not durable storage. Before switching an existing service to a new disk, copy its current `crm.sqlite3` database to the disk so existing accounts and records are retained. User registrations are saved as pending approval and remain in the database until an Admin changes their account status.

## Home dashboard

The Home page loads its DCR status, monthly and current-quarter submitted-order totals, and five most recent submitted orders from `GET /api/dashboard`. Draft orders are excluded. The dashboard compares the current calendar month with the previous month; when previous-month sales are zero it reports that no comparison is available. The quarterly chart uses the three calendar months in the current quarter.

When authentication is enabled, dashboard metrics and new activity are tied to the authenticated representative. DCR has no separate draft status in the current workflow; a saved DCR report is treated as completed.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/dashboard` | Read current DCR status, submitted sales summaries, and recent submitted orders for the configured representative (or unassigned records). |

## Shared client API

The CRM farm ID is the stable client identifier. Other application modules should store and refer to this ID rather than maintaining their own client list.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/farms?q=<farm-name>` | Search the shared directory by farm name; returns up to 500 farms, including the primary contact and location. |
| `GET` | `/api/farms/<farm-id>` | Retrieve a complete farm profile for client selection or detail views. |
| `POST` | `/api/farms` | Register a farm. |
| `PUT` | `/api/farms/<farm-id>` | Update an existing farm without changing its ID. |
| `GET` | `/api/farms/<farm-id>/orders` | Read orders linked to a farm. |

Farm create and update requests accept `farm_name`, optional `company_name`, `farm_address` (`address_line_1`, optional `address_line_2` and `landmark`, `country`, `state`, `district`, `city`, `locality`, and `pin_code`), `in_charges` (each with `full_name`, `role`, and `phone_numbers`), `categories` (category names mapped to whole-number quantities), and `billing_addresses` / `delivery_addresses` (the same address fields, `label`, `same_as_farm`, and `contacts`). Country defaults to India. Legacy `site_number` and `street` fields are accepted and mapped to address lines; existing records are migrated without removing their original values. Indian PIN codes must contain six digits.

The CRM address editor uses searchable, dependent location suggestions. The bundled GeoNames dataset is imported into the existing CRM SQLite database on the first location request and is shared by all three address types.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/locations/countries` | List countries. |
| `GET` | `/api/locations/states?country=IN` | List states and territories for a country code. |
| `GET` | `/api/locations/districts?country=IN&state=IN.16` | List districts for a state code. |
| `GET` | `/api/locations/cities?country=IN&state=IN.16&district=IN.16.522` | List cities and towns for a district. |
| `GET` | `/api/locations/localities?country=IN&state=IN.16&district=IN.16.522&city=Pune` | List localities and associated PIN codes for a city. |

Location data is derived from [GeoNames](https://www.geonames.org/), licensed under [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/). GeoNames data is provided as-is; verify address and postal details before use. To refresh the bundled index, run `python scripts/build_location_dataset.py` with internet access.

## DCR API

The default DCR location selector contains all 28 states—Andhra Pradesh, Arunachal Pradesh, Assam, Bihar, Chhattisgarh, Goa, Gujarat, Haryana, Himachal Pradesh, Jharkhand, Karnataka, ofKerala, Madhya Pradesh, Maharashtra, Manipur, Meghalaya, Mizoram, Nagaland, Odisha, Punjab, Rajasthan, Sikkim, Tamil Nadu, Telangana, Tripura, Uttar Pradesh, Uttarakhand, and West Bengal—and all 8 union territories—Andaman and Nicobar Islands, Chandigarh, Dadra and Nagar Haveli and Daman and Diu, Delhi, Jammu and Kashmir, Ladakh, Lakshadweep, and Puducherry.

DCR reports, client visits, and receipt files are stored in the same SQLite database as CRM farms and orders. Visit records reference CRM farm IDs and retain a farm-name snapshot. Expense totals are calculated by the server from the daily allowance, hotel expense, and visit travel expenses.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/dcr/config` | Read configured regions and the optional representative ID. |
| `GET` | `/api/dcr/years` | List years with reports for the configured representative. |
| `GET` | `/api/dcr?year=<year>&month=<month>` | List monthly reports. |
| `GET` | `/api/dcr/<report-id>` | Read a report with all visits and receipt metadata. |
| `POST` | `/api/dcr` | Create a report; duplicate date/location submissions return HTTP 409. |
| `PUT` | `/api/dcr/<report-id>` | Update an existing report. |
| `GET` | `/api/dcr/<report-id>/receipts/<receipt-id>` | View or download a saved JPG, PNG, or PDF receipt. |

Receipt uploads allow up to 10 files, each no larger than 5 MB. Without authentication configured, report ownership is not a user-level access boundary.

## Authentication and role management

Starting the server with no registered users seeds an initial active Admin account. By default it uses `admin@allygrin.local` with the temporary password `ChangeMe@12345`; set `CRM_ADMIN_PASSWORD` before the first run to use a secure password. Optional setup variables are `CRM_ADMIN_NAME`, `CRM_ADMIN_EMAIL`, and `CRM_ADMIN_MOBILE`.

The login flow supports registration, pending approval, role/status administration, secure session cookies, password reset tokens, role-based navigation, notifications, order-status history, and DCR expense review. Sales Representatives can register, but remain in `PENDING APPROVAL` until an Admin approves or changes their account. Accounts users can update order workflows and expense review states.

Monthly expense claims are stored separately from daily DCR entries. Representatives can generate and submit one claim per calendar month; the claim references the underlying DCR reports and prevents duplicate submissions. Admin can approve, reject or return claims while preserving review history and sending role-appropriate notifications. Farm assignment records allow Admins to explicitly authorise Sales Representatives for CRM access.

Existing unowned CRM, DCR, and order records are preserved and remain available during legacy compatibility mode until authentication users are introduced. After users are seeded or registered, protected APIs require a session and enforce role/ownership rules.

Admins can open **Sales Representatives** from the main navigation to search and filter the registered representative list, compare farms, visits, submitted orders, sales, and current-month DCR activity, and open an individual profile. The profile separates orders, monthly DCR reports, expense claims, and farm activity. Order and DCR details use the existing detail views; DCR receipts are linked to their reports and remain separate from the monthly claim approval history.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/admin/representatives` | Admin-only representative directory and performance totals. |
| `GET` | `/api/admin/representatives/<user-id>/performance` | Admin-only representative profile data; accepts order, DCR, and claim month/year filters and date ranges. |

## Test

```bash
python -m unittest discover -s tests -v
```
