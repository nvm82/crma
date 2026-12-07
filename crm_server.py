#!/usr/bin/env python3
"""A small, persistent CRM application for the Allygrin Pharma team."""

from __future__ import annotations

import json
import base64
import binascii
import gzip
import hashlib
import hmac
import math
import mimetypes
import os
import re
import secrets
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
LOCATION_DATA_PATH = STATIC_DIR / "data" / "locations.json.gz"
DEFAULT_DB_PATH = ROOT / "data" / "crm.sqlite3"
_location_data_lock = threading.Lock()
CATEGORIES = ("Breeder", "Broiler", "Layer", "GP")
ADDRESS_FIELDS = (
    "address_line_1",
    "address_line_2",
    "landmark",
    "country",
    "state",
    "district",
    "city",
    "locality",
    "pin_code",
)
ADDRESS_STORAGE_FIELDS = (
    "site_number",
    "street",
    "address_line_1",
    "address_line_2",
    "landmark",
    "country",
    "district",
    "locality",
    "city",
    "state",
    "pin_code",
)
PHONE_PATTERN = re.compile(r"^[0-9]{10}$")
PIN_PATTERN = re.compile(r"^[0-9]{6}$")
MAX_BODY_SIZE = 1_000_000
MAX_ORDER_BODY_SIZE = 15_000_000
MAX_DCR_BODY_SIZE = 70_000_000
MAX_ATTACHMENT_SIZE = 5_000_000
MAX_ATTACHMENTS = 10
MAX_DCR_ATTACHMENTS = 10
MONEY_PLACES = Decimal("0.01")
DEFAULT_DCR_REGIONS = (
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chhattisgarh",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
    "Andaman and Nicobar Islands",
    "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi",
    "Jammu and Kashmir",
    "Ladakh",
    "Lakshadweep",
    "Puducherry",
)
_dcr_regions_override = os.environ.get("DCR_REGIONS", "").strip()
DCR_REGIONS = (
    tuple(dict.fromkeys(region.strip() for region in _dcr_regions_override.split(",") if region.strip()))
    if _dcr_regions_override
    else DEFAULT_DCR_REGIONS
)
DCR_REPRESENTATIVE_ID = os.environ.get("DCR_REPRESENTATIVE_ID", "").strip() or None
PRODUCT_CATALOG = (
    {"id": "ramp-up", "name": "Ramp up", "unit_price": None, "gst_percent": None},
    {"id": "sabotage", "name": "Sabotage", "unit_price": None, "gst_percent": None},
    {"id": "azcotil", "name": "Azcotil", "unit_price": None, "gst_percent": None},
    {"id": "immup", "name": "Immup", "unit_price": None, "gst_percent": None},
    {"id": "callon", "name": "Callon", "unit_price": None, "gst_percent": None},
)
PRODUCTS_BY_ID = {product["id"]: product for product in PRODUCT_CATALOG}


class ValidationError(ValueError):
    pass


class DuplicateFarmError(ValueError):
    def __init__(self, duplicates: list[dict[str, str]]) -> None:
        self.duplicates = duplicates
        names = ", ".join(dict.fromkeys(item["farm_name"] for item in duplicates))
        super().__init__(f"A farm with these details already exists: {names}. Review the existing CRM record instead of saving it again.")


class DuplicateDcrReportError(ValueError):
    def __init__(self, report_id: str) -> None:
        self.report_id = report_id
        super().__init__("A DCR report already exists for this date and location.")


class LocationDataError(RuntimeError):
    pass


def connect_database(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database(path: str | Path) -> None:
    database_path = Path(path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect_database(database_path)) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS farms (
                id TEXT PRIMARY KEY,
                farm_name TEXT NOT NULL,
                company_name TEXT NOT NULL DEFAULT '',
                site_number TEXT NOT NULL DEFAULT '',
                street TEXT NOT NULL DEFAULT '',
                address_line_1 TEXT NOT NULL DEFAULT '',
                address_line_2 TEXT NOT NULL DEFAULT '',
                landmark TEXT NOT NULL DEFAULT '',
                country TEXT NOT NULL DEFAULT 'India',
                district TEXT NOT NULL DEFAULT '',
                locality TEXT NOT NULL DEFAULT '',
                city TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT '',
                pin_code TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS farms_name_idx
                ON farms(farm_name COLLATE NOCASE);

            CREATE TABLE IF NOT EXISTS in_charges (
                id TEXT PRIMARY KEY,
                farm_id TEXT NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
                full_name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS in_charge_phones (
                id TEXT PRIMARY KEY,
                contact_id TEXT NOT NULL REFERENCES in_charges(id) ON DELETE CASCADE,
                phone TEXT NOT NULL,
                position INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS farm_categories (
                farm_id TEXT NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
                category TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity >= 0),
                PRIMARY KEY (farm_id, category)
            );
            CREATE TABLE IF NOT EXISTS addresses (
                id TEXT PRIMARY KEY,
                farm_id TEXT NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
                address_type TEXT NOT NULL CHECK(address_type IN ('billing', 'delivery')),
                label TEXT NOT NULL DEFAULT '',
                same_as_farm INTEGER NOT NULL DEFAULT 0,
                same_as_billing INTEGER NOT NULL DEFAULT 0,
                billing_address_position INTEGER,
                site_number TEXT NOT NULL DEFAULT '',
                street TEXT NOT NULL DEFAULT '',
                address_line_1 TEXT NOT NULL DEFAULT '',
                address_line_2 TEXT NOT NULL DEFAULT '',
                landmark TEXT NOT NULL DEFAULT '',
                country TEXT NOT NULL DEFAULT 'India',
                district TEXT NOT NULL DEFAULT '',
                locality TEXT NOT NULL DEFAULT '',
                city TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT '',
                pin_code TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS address_contacts (
                id TEXT PRIMARY KEY,
                address_id TEXT NOT NULL REFERENCES addresses(id) ON DELETE CASCADE,
                full_name TEXT NOT NULL,
                position INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS address_contact_phones (
                id TEXT PRIMARY KEY,
                contact_id TEXT NOT NULL REFERENCES address_contacts(id) ON DELETE CASCADE,
                phone TEXT NOT NULL,
                position INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS location_data_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS location_countries (
                code TEXT PRIMARY KEY,
                name TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS location_states (
                country_code TEXT NOT NULL,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                PRIMARY KEY (country_code, code)
            );
            CREATE INDEX IF NOT EXISTS location_states_country_idx
                ON location_states(country_code, name COLLATE NOCASE);
            CREATE TABLE IF NOT EXISTS location_districts (
                country_code TEXT NOT NULL,
                state_code TEXT NOT NULL,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                PRIMARY KEY (country_code, state_code, code)
            );
            CREATE INDEX IF NOT EXISTS location_districts_state_idx
                ON location_districts(country_code, state_code, name COLLATE NOCASE);
            CREATE TABLE IF NOT EXISTS location_cities (
                id INTEGER PRIMARY KEY,
                country_code TEXT NOT NULL,
                state_code TEXT NOT NULL DEFAULT '',
                district_code TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS location_cities_parent_idx
                ON location_cities(country_code, state_code, district_code, name COLLATE NOCASE);
            CREATE TABLE IF NOT EXISTS location_localities (
                id INTEGER PRIMARY KEY,
                country_code TEXT NOT NULL,
                state_code TEXT NOT NULL,
                district_code TEXT NOT NULL DEFAULT '',
                city_name TEXT NOT NULL,
                name TEXT NOT NULL,
                pin_code TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS location_localities_parent_idx
                ON location_localities(country_code, state_code, district_code, city_name COLLATE NOCASE, name COLLATE NOCASE);
            """
        )
        _migrate_address_columns(connection)
        _migrate_orders(connection)
        _migrate_dcr(connection)
        _migrate_auth_and_workflows(connection)
        dcr_visit_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(dcr_visits)").fetchall()
        }
        if "visitor_user_id" not in dcr_visit_columns:
            connection.execute("ALTER TABLE dcr_visits ADD COLUMN visitor_user_id TEXT")
        farm_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(farms)").fetchall()
        }
        if "created_by_user_id" not in farm_columns:
            connection.execute("ALTER TABLE farms ADD COLUMN created_by_user_id TEXT")
        if "last_updated_by" not in farm_columns:
            connection.execute("ALTER TABLE farms ADD COLUMN last_updated_by TEXT")
        connection.execute(
            "UPDATE farms SET created_by_user_id = COALESCE(created_by_user_id, owner_user_id) WHERE created_by_user_id IS NULL"
        )
        seed_product_catalog(connection)


def _migrate_auth_and_workflows(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            employee_id TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL UNIQUE,
            mobile TEXT NOT NULL,
            designation TEXT NOT NULL DEFAULT '',
            profile_photo TEXT NOT NULL DEFAULT '',
            password_salt TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('ADMIN','SALES_REP','ACCOUNTS','PENDING','REJECTED')),
            status TEXT NOT NULL CHECK(status IN ('PENDING APPROVAL','ACTIVE','DEACTIVATED','REJECTED')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions(user_id);
        CREATE TABLE IF NOT EXISTS password_resets (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL,
            used_at TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS order_status_history (
            id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            previous_status TEXT NOT NULL,
            new_status TEXT NOT NULL,
            updated_by TEXT REFERENCES users(id),
            updated_role TEXT NOT NULL DEFAULT '',
            remarks TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS order_status_history_order_idx
            ON order_status_history(order_id, created_at);
        CREATE TABLE IF NOT EXISTS notifications (
            id TEXT PRIMARY KEY,
            recipient_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            link_type TEXT NOT NULL DEFAULT 'order',
            link_id TEXT NOT NULL DEFAULT '',
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS notifications_recipient_idx
            ON notifications(recipient_user_id, is_read, created_at DESC);
        CREATE TABLE IF NOT EXISTS expense_reviews (
            id TEXT PRIMARY KEY,
            report_id TEXT NOT NULL REFERENCES dcr_reports(id) ON DELETE CASCADE,
            reviewer_id TEXT REFERENCES users(id),
            decision TEXT NOT NULL CHECK(decision IN ('Pending Review','Approved','Rejected','Requires Clarification')),
            remarks TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS expense_reviews_report_idx
            ON expense_reviews(report_id, created_at DESC);
        CREATE TABLE IF NOT EXISTS audit_logs (
            id TEXT PRIMARY KEY,
            user_id TEXT REFERENCES users(id),
            user_role TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL,
            affected_record TEXT NOT NULL DEFAULT '',
            previous_value TEXT NOT NULL DEFAULT '',
            updated_value TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS audit_logs_created_idx ON audit_logs(created_at DESC);
        CREATE TABLE IF NOT EXISTS farm_assignments (
            farm_id TEXT NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            assigned_by TEXT REFERENCES users(id),
            assigned_at TEXT NOT NULL,
            PRIMARY KEY (farm_id, user_id)
        );
        CREATE INDEX IF NOT EXISTS farm_assignments_user_idx ON farm_assignments(user_id);
        CREATE TABLE IF NOT EXISTS monthly_expense_claims (
            id TEXT PRIMARY KEY,
            claim_number TEXT NOT NULL UNIQUE,
            sales_rep_id TEXT NOT NULL REFERENCES users(id),
            claim_year INTEGER NOT NULL,
            claim_month INTEGER NOT NULL,
            daily_allowance TEXT NOT NULL DEFAULT '0',
            hotel_expense TEXT NOT NULL DEFAULT '0',
            travel_expense TEXT NOT NULL DEFAULT '0',
            other_expenses TEXT NOT NULL DEFAULT '0',
            total_amount TEXT NOT NULL DEFAULT '0',
            status TEXT NOT NULL CHECK(status IN ('Draft','Pending Admin Review','Approved','Rejected','Returned for Correction','Resubmitted')),
            submitted_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(sales_rep_id, claim_year, claim_month)
        );
        CREATE TABLE IF NOT EXISTS monthly_claim_lines (
            id TEXT PRIMARY KEY,
            claim_id TEXT NOT NULL REFERENCES monthly_expense_claims(id) ON DELETE CASCADE,
            dcr_report_id TEXT NOT NULL REFERENCES dcr_reports(id),
            report_date TEXT NOT NULL,
            daily_allowance TEXT NOT NULL,
            hotel_expense TEXT NOT NULL,
            travel_expense TEXT NOT NULL,
            position INTEGER NOT NULL,
            UNIQUE(claim_id, dcr_report_id)
        );
        CREATE INDEX IF NOT EXISTS monthly_claim_lines_claim_idx ON monthly_claim_lines(claim_id, position);
        CREATE TABLE IF NOT EXISTS monthly_claim_reviews (
            id TEXT PRIMARY KEY,
            claim_id TEXT NOT NULL REFERENCES monthly_expense_claims(id) ON DELETE CASCADE,
            reviewer_id TEXT REFERENCES users(id),
            previous_status TEXT NOT NULL,
            new_status TEXT NOT NULL,
            remarks TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS products (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            code TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            unit_of_measure TEXT NOT NULL DEFAULT '',
            unit_price TEXT,
            gst_percent TEXT,
            availability_status TEXT NOT NULL DEFAULT 'Available',
            created_by TEXT REFERENCES users(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS products_availability_name_idx
            ON products(availability_status, name COLLATE NOCASE);
        """
    )
    order_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(orders)").fetchall()
    }
    for name, definition in {
        "workflow_status": "TEXT NOT NULL DEFAULT 'Order Placed'",
        "status_updated_at": "TEXT",
        "status_updated_by": "TEXT",
    }.items():
        if name not in order_columns:
            connection.execute(f"ALTER TABLE orders ADD COLUMN {name} {definition}")
    dcr_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(dcr_reports)").fetchall()
    }
    for name, definition in {
        "expense_review_status": "TEXT NOT NULL DEFAULT 'Pending Review'",
        "expense_reviewed_by": "TEXT",
        "expense_reviewed_at": "TEXT",
        "expense_review_remarks": "TEXT NOT NULL DEFAULT ''",
    }.items():
        if name not in dcr_columns:
            connection.execute(f"ALTER TABLE dcr_reports ADD COLUMN {name} {definition}")
    farm_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(farms)").fetchall()
    }
    if "owner_user_id" not in farm_columns:
        connection.execute("ALTER TABLE farms ADD COLUMN owner_user_id TEXT")
    if "created_by_user_id" not in farm_columns:
        connection.execute("ALTER TABLE farms ADD COLUMN created_by_user_id TEXT")
    if "last_updated_by" not in farm_columns:
        connection.execute("ALTER TABLE farms ADD COLUMN last_updated_by TEXT")
    connection.execute(
        "UPDATE farms SET created_by_user_id = COALESCE(created_by_user_id, owner_user_id) WHERE created_by_user_id IS NULL"
    )
    dcr_visit_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(dcr_visits)").fetchall()
    }
    if "visitor_user_id" not in dcr_visit_columns:
        connection.execute("ALTER TABLE dcr_visits ADD COLUMN visitor_user_id TEXT")


def seed_product_catalog(connection: sqlite3.Connection) -> None:
    now = datetime.now(timezone.utc).isoformat()
    for product in PRODUCT_CATALOG:
        connection.execute(
            """
            INSERT INTO products(id,name,code,description,unit_of_measure,unit_price,gst_percent,
                availability_status,created_by,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?, 'Available', NULL, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            (product["id"],product["name"],"", "", "", None, None, now, now),
        )
    connection.commit()


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000).hex()


def verify_password(password: str, salt: str, expected: str) -> bool:
    return hmac.compare_digest(hash_password(password, salt), expected)


def create_session(connection: sqlite3.Connection, user_id: str) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = (now.timestamp() + 12 * 60 * 60)
    expires_at = datetime.fromtimestamp(expires, timezone.utc).isoformat()
    connection.execute(
        "INSERT INTO sessions(id, user_id, token_hash, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
        (str(uuid.uuid4()), user_id, hashlib.sha256(token.encode()).hexdigest(), expires_at, now.isoformat()),
    )
    connection.commit()
    return token, expires_at


def get_user_by_session(connection: sqlite3.Connection, request) -> dict[str, object] | None:
    cookie_header = request.headers.get("Cookie", "")
    token = ""
    for item in cookie_header.split(";"):
        name, separator, value = item.strip().partition("=")
        if separator and name == "crm_session":
            token = value
            break
    if not token:
        return None
    session = connection.execute(
        "SELECT s.user_id, s.expires_at FROM sessions s WHERE s.token_hash = ?",
        (hashlib.sha256(token.encode()).hexdigest(),),
    ).fetchone()
    if not session:
        return None
    try:
        if datetime.fromisoformat(session["expires_at"]) < datetime.now(timezone.utc):
            return None
    except ValueError:
        return None
    user = connection.execute(
        "SELECT id, full_name, employee_id, email, mobile, designation, profile_photo, role, status FROM users WHERE id = ?",
        (session["user_id"],),
    ).fetchone()
    if not user or user["status"] != "ACTIVE":
        return None
    return dict(user)


def require_user(connection: sqlite3.Connection, request, roles: tuple[str, ...] | None = None):
    user = get_user_by_session(connection, request)
    if user is None:
        raise ValidationError("Authentication required.")
    if roles and user["role"] not in roles:
        raise ValidationError("You do not have permission to perform this action.")
    return user


def audit(connection: sqlite3.Connection, user: dict[str, object] | None, action: str, record: str,
          previous: str = "", updated: str = "") -> None:
    connection.execute(
        """
        INSERT INTO audit_logs(id, user_id, user_role, action, affected_record, previous_value, updated_value, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            user["id"] if user else None,
            user["role"] if user else "",
            action,
            record,
            previous,
            updated,
            datetime.now(timezone.utc).isoformat(),
        ),
    )


def _migrate_address_columns(connection: sqlite3.Connection) -> None:
    new_fields = {
        "address_line_1": "TEXT NOT NULL DEFAULT ''",
        "address_line_2": "TEXT NOT NULL DEFAULT ''",
        "landmark": "TEXT NOT NULL DEFAULT ''",
        "country": "TEXT NOT NULL DEFAULT 'India'",
        "district": "TEXT NOT NULL DEFAULT ''",
    }
    for table in ("farms", "addresses"):
        columns = {
            row["name"]
            for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
        }
        added_line_1 = "address_line_1" not in columns
        for column, definition in new_fields.items():
            if column not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        if added_line_1:
            connection.execute(
                f"""
                UPDATE {table}
                SET address_line_1 = CASE WHEN street <> '' THEN street ELSE site_number END,
                    address_line_2 = CASE WHEN street <> '' THEN site_number ELSE '' END
                """
            )
    address_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(addresses)").fetchall()
    }
    if "same_as_billing" not in address_columns:
        connection.execute(
            "ALTER TABLE addresses ADD COLUMN same_as_billing INTEGER NOT NULL DEFAULT 0"
        )
    if "billing_address_position" not in address_columns:
        connection.execute(
            "ALTER TABLE addresses ADD COLUMN billing_address_position INTEGER"
        )


def _ensure_location_data(connection: sqlite3.Connection) -> None:
    if not LOCATION_DATA_PATH.is_file():
        raise LocationDataError("The bundled location dataset is missing.")
    with _location_data_lock:
        source = None
        try:
            source = gzip.open(LOCATION_DATA_PATH, "rt", encoding="utf-8")
            first_line = source.readline()
            header = json.loads(first_line)
            if not isinstance(header, dict) or not isinstance(header.get("row"), dict):
                source.close()
                raise LocationDataError("The bundled location dataset has invalid metadata.")
            metadata = header["row"]
            version = metadata.get("generated_on")
            if header.get("type") != "meta" or not isinstance(version, str) or not version:
                source.close()
                raise LocationDataError("The bundled location dataset has invalid metadata.")
        except (OSError, EOFError, json.JSONDecodeError) as error:
            if source is not None:
                source.close()
            raise LocationDataError("The bundled location dataset could not be read.") from error

        current = connection.execute(
            "SELECT value FROM location_data_meta WHERE key = 'dataset_version'"
        ).fetchone()
        if current is not None and current["value"] == version:
            source.close()
            return

        connection.execute("BEGIN IMMEDIATE")
        try:
            for table in (
                "location_localities",
                "location_cities",
                "location_districts",
                "location_states",
                "location_countries",
            ):
                connection.execute(f"DELETE FROM {table}")
            batches: dict[str, list[tuple[object, ...]]] = {
                "countries": [],
                "states": [],
                "districts": [],
                "cities": [],
                "localities": [],
            }
            insert_sql = {
                "countries": "INSERT INTO location_countries(code, name) VALUES (?, ?)",
                "states": """
                    INSERT OR IGNORE INTO location_states(country_code, code, name)
                    VALUES (?, ?, ?)
                """,
                "districts": """
                    INSERT OR IGNORE INTO location_districts(country_code, state_code, code, name)
                    VALUES (?, ?, ?, ?)
                """,
                "cities": """
                    INSERT INTO location_cities(country_code, state_code, district_code, name)
                    VALUES (?, ?, ?, ?)
                """,
                "localities": """
                    INSERT INTO location_localities(
                        country_code, state_code, district_code, city_name, name, pin_code
                    ) VALUES (?, ?, ?, ?, ?, ?)
                """,
            }
            for line in source:
                item = json.loads(line)
                if not isinstance(item, dict) or not isinstance(item.get("row"), dict):
                    raise ValueError("Invalid location record.")
                kind = item.get("type")
                row = item["row"]
                if not isinstance(kind, str):
                    continue
                if kind not in batches:
                    continue
                if kind == "countries":
                    values = (row["code"], row["name"])
                elif kind == "states":
                    values = (row["country_code"], row["code"], row["name"])
                elif kind == "districts":
                    values = (
                        row["country_code"],
                        row["state_code"],
                        row["code"],
                        row["name"],
                    )
                elif kind == "cities":
                    values = (
                        row["country_code"],
                        row.get("state_code", ""),
                        row.get("district_code", ""),
                        row["name"],
                    )
                else:
                    values = (
                        row["country_code"],
                        row["state_code"],
                        row["district_code"],
                        row["city_name"],
                        row["name"],
                        row["pin_code"],
                    )
                batches[kind].append(values)
                if len(batches[kind]) >= 2000:
                    connection.executemany(insert_sql[kind], batches[kind])
                    batches[kind].clear()
            source.close()
            for kind, values in batches.items():
                if values:
                    connection.executemany(insert_sql[kind], values)
            connection.execute(
                """
                INSERT INTO location_data_meta(key, value) VALUES ('dataset_version', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (version,),
            )
            connection.commit()
        except (OSError, EOFError, json.JSONDecodeError, KeyError, ValueError) as error:
            connection.rollback()
            source.close()
            raise LocationDataError("The bundled location dataset is malformed.") from error
        except sqlite3.Error:
            connection.rollback()
            source.close()
            raise


def _location_options(
    connection: sqlite3.Connection, resource: str, params: dict[str, list[str]]
) -> list[dict[str, str]]:
    country = params.get("country", ["IN"])[0].upper()
    state = params.get("state", [""])[0]
    district = params.get("district", [""])[0]
    city = params.get("city", [""])[0]
    if resource == "countries":
        rows = connection.execute(
            "SELECT code, name FROM location_countries ORDER BY name COLLATE NOCASE"
        ).fetchall()
        return [{"code": row["code"], "name": row["name"]} for row in rows]
    if resource == "states":
        rows = connection.execute(
            """
            SELECT code, name FROM location_states
            WHERE country_code = ? ORDER BY name COLLATE NOCASE
            """,
            (country,),
        ).fetchall()
        return [{"code": row["code"], "name": row["name"]} for row in rows]
    if resource == "districts":
        if not state:
            raise ValidationError("Select a state to load districts.")
        rows = connection.execute(
            """
            SELECT code, name FROM location_districts
            WHERE country_code = ? AND state_code = ?
            ORDER BY name COLLATE NOCASE
            """,
            (country, state),
        ).fetchall()
        return [{"code": row["code"], "name": row["name"]} for row in rows]
    if resource == "cities":
        if not state:
            raise ValidationError("Select a state to load cities.")
        rows = connection.execute(
            """
            SELECT DISTINCT name FROM location_cities
            WHERE country_code = ? AND state_code = ?
                AND (? = '' OR district_code = ?)
            ORDER BY name COLLATE NOCASE
            """,
            (country, state, district, district),
        ).fetchall()
        return [{"name": row["name"]} for row in rows]
    if resource == "localities":
        if not state or not district or not city:
            raise ValidationError("Select a state, district, and city to load localities.")
        rows = connection.execute(
            """
            SELECT DISTINCT name, pin_code FROM location_localities
            WHERE country_code = ? AND state_code = ? AND district_code = ?
                AND city_name = ?
            ORDER BY name COLLATE NOCASE, pin_code
            """,
            (country, state, district, city),
        ).fetchall()
        return [{"name": row["name"], "pin_code": row["pin_code"]} for row in rows]
    raise KeyError("Location options not found.")


def _migrate_dcr(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS dcr_reports (
            id TEXT PRIMARY KEY,
            sales_rep_id TEXT,
            report_date TEXT NOT NULL,
            location TEXT NOT NULL DEFAULT '',
            daily_allowance TEXT NOT NULL DEFAULT '0',
            hotel_expense TEXT NOT NULL DEFAULT '0',
            total_travel TEXT NOT NULL DEFAULT '0',
            total_expense TEXT NOT NULL DEFAULT '0',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS dcr_reports_date_idx
            ON dcr_reports(report_date DESC);
        CREATE UNIQUE INDEX IF NOT EXISTS dcr_reports_unique_day_location_idx
            ON dcr_reports(COALESCE(sales_rep_id, ''), report_date, location);
        CREATE TABLE IF NOT EXISTS dcr_visits (
            id TEXT PRIMARY KEY,
            report_id TEXT NOT NULL REFERENCES dcr_reports(id) ON DELETE CASCADE,
            farm_id TEXT REFERENCES farms(id) ON DELETE SET NULL,
            farm_name_snapshot TEXT NOT NULL DEFAULT '',
            distance_km TEXT NOT NULL DEFAULT '0',
            travel_expense TEXT NOT NULL DEFAULT '0',
            products_discussed TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            position INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS dcr_visits_report_idx
            ON dcr_visits(report_id, position);
        CREATE TABLE IF NOT EXISTS dcr_receipts (
            id TEXT PRIMARY KEY,
            report_id TEXT NOT NULL REFERENCES dcr_reports(id) ON DELETE CASCADE,
            filename TEXT NOT NULL,
            content_type TEXT NOT NULL,
            content BLOB NOT NULL,
            position INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS dcr_receipts_report_idx
            ON dcr_receipts(report_id, position);
        """
    )


def _migrate_orders(connection: sqlite3.Connection) -> None:
    columns = connection.execute("PRAGMA table_info(orders)").fetchall()
    existing = {row["name"]: row for row in columns}
    required = {
        "order_number", "status", "subtotal", "total_gst", "discount_amount",
        "grand_total", "billing_address_snapshot", "delivery_address_snapshot",
        "preferred_transport", "expected_delivery_date", "notes", "created_at",
        "updated_at",
    }
    if not columns:
        connection.execute(
            """
            CREATE TABLE orders (
                id TEXT PRIMARY KEY,
                order_number TEXT NOT NULL DEFAULT '' UNIQUE,
                farm_id TEXT REFERENCES farms(id),
                sales_rep_id TEXT,
                order_date TEXT NOT NULL,
                products TEXT NOT NULL DEFAULT '',
                quantity REAL NOT NULL DEFAULT 0,
                total_price TEXT NOT NULL DEFAULT '0',
                status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft', 'submitted')),
                subtotal TEXT NOT NULL DEFAULT '0',
                total_gst TEXT NOT NULL DEFAULT '0',
                discount_amount TEXT NOT NULL DEFAULT '0',
                grand_total TEXT NOT NULL DEFAULT '0',
                billing_address_snapshot TEXT NOT NULL DEFAULT '{}',
                delivery_address_snapshot TEXT NOT NULL DEFAULT '{}',
                preferred_transport TEXT NOT NULL DEFAULT '',
                expected_delivery_date TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
    elif required.issubset(existing) and not existing["farm_id"]["notnull"]:
        pass
    else:
        legacy_rows = connection.execute("SELECT * FROM orders").fetchall()
        connection.execute(
            """
            CREATE TABLE orders_migrating (
                id TEXT PRIMARY KEY,
                order_number TEXT NOT NULL DEFAULT '' UNIQUE,
                farm_id TEXT REFERENCES farms(id),
                sales_rep_id TEXT,
                order_date TEXT NOT NULL,
                products TEXT NOT NULL DEFAULT '',
                quantity REAL NOT NULL DEFAULT 0,
                total_price TEXT NOT NULL DEFAULT '0',
                status TEXT NOT NULL DEFAULT 'submitted' CHECK(status IN ('draft', 'submitted')),
                subtotal TEXT NOT NULL DEFAULT '0',
                total_gst TEXT NOT NULL DEFAULT '0',
                discount_amount TEXT NOT NULL DEFAULT '0',
                grand_total TEXT NOT NULL DEFAULT '0',
                billing_address_snapshot TEXT NOT NULL DEFAULT '{}',
                delivery_address_snapshot TEXT NOT NULL DEFAULT '{}',
                preferred_transport TEXT NOT NULL DEFAULT '',
                expected_delivery_date TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        sequence_by_year: dict[str, int] = {}
        now = datetime.now(timezone.utc).isoformat()
        for row in legacy_rows:
            data = dict(row)
            order_date = str(data.get("order_date") or date.today().isoformat())
            year_match = re.match(r"^(\d{4})", order_date)
            year = year_match.group(1) if year_match else str(date.today().year)
            sequence_by_year[year] = sequence_by_year.get(year, 0) + 1
            order_number = data.get("order_number") or f"ORD-{year}-{sequence_by_year[year]:04d}"
            total = str(data.get("total_price") or "0")
            connection.execute(
                """
                INSERT INTO orders_migrating(
                    id, order_number, farm_id, sales_rep_id, order_date, products,
                    quantity, total_price, status, subtotal, grand_total, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'submitted', ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    order_number,
                    data.get("farm_id"),
                    data.get("sales_rep_id"),
                    order_date,
                    data.get("products", ""),
                    data.get("quantity", 0),
                    total,
                    total,
                    total,
                    data.get("created_at", now),
                    data.get("updated_at", now),
                ),
            )
        connection.execute("DROP TABLE orders")
        connection.execute("ALTER TABLE orders_migrating RENAME TO orders")

    connection.executescript(
        """
        CREATE INDEX IF NOT EXISTS orders_farm_date_idx ON orders(farm_id, order_date DESC);
        CREATE INDEX IF NOT EXISTS orders_status_date_idx ON orders(status, order_date DESC);
        CREATE TABLE IF NOT EXISTS order_sequences (
            year INTEGER PRIMARY KEY,
            last_value INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS order_items (
            id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            product_id TEXT NOT NULL,
            product_name TEXT NOT NULL,
            unit_price TEXT NOT NULL,
            quantity TEXT NOT NULL,
            gst_percent TEXT NOT NULL,
            gst_amount TEXT NOT NULL,
            total_cost TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS order_items_order_idx ON order_items(order_id, position);
        CREATE TABLE IF NOT EXISTS order_attachments (
            id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            filename TEXT NOT NULL,
            content_type TEXT NOT NULL,
            content BLOB NOT NULL,
            position INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS order_attachments_order_idx
            ON order_attachments(order_id, position);
        """
    )
    order_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(orders)").fetchall()
    }
    if "sales_rep_id" not in order_columns:
        connection.execute("ALTER TABLE orders ADD COLUMN sales_rep_id TEXT")
    if "created_by_user_id" not in order_columns:
        connection.execute("ALTER TABLE orders ADD COLUMN created_by_user_id TEXT")
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS orders_rep_status_date_idx
        ON orders(sales_rep_id, status, order_date DESC)
        """
    )
    sequences = connection.execute(
        "SELECT order_number FROM orders WHERE order_number IS NOT NULL"
    ).fetchall()
    for row in sequences:
        match = re.fullmatch(r"ORD-(\d{4})-(\d+)", row["order_number"])
        if match:
            connection.execute(
                """
                INSERT INTO order_sequences(year, last_value) VALUES (?, ?)
                ON CONFLICT(year) DO UPDATE SET last_value = MAX(last_value, excluded.last_value)
                """,
                (int(match.group(1)), int(match.group(2))),
            )


def clean_text(value: object, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be text.")
    return value.strip()


def validate_phone(
    value: object, field: str, legacy_phones: set[str] | None = None
) -> str:
    phone = clean_text(value, field)
    if PHONE_PATTERN.fullmatch(phone) or (legacy_phones and phone in legacy_phones):
        return phone
    raise ValidationError(f"{field} must contain exactly 10 digits.")


def normalize_address(value: object, field: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValidationError(f"{field} must be an address object.")
    address = {
        key: clean_text(value.get(key, ""), key.replace("_", " ").title())
        for key in ADDRESS_FIELDS
    }
    if not address["address_line_1"]:
        address["address_line_1"] = clean_text(value.get("street", ""), "Address line 1")
    if not address["address_line_2"]:
        address["address_line_2"] = clean_text(value.get("site_number", ""), "Address line 2")
    address["country"] = address["country"] or "India"
    if (
        address["country"].casefold() in {"india", "in"}
        and address["pin_code"]
        and not PIN_PATTERN.fullmatch(address["pin_code"])
    ):
        raise ValidationError(f"{field} PIN code must contain exactly 6 digits.")
    return address


def address_storage_values(address: dict[str, object]) -> tuple[str, ...]:
    values = {
        **address,
        "site_number": address["address_line_2"],
        "street": address["address_line_1"],
    }
    return tuple(str(values[field] or "") for field in ADDRESS_STORAGE_FIELDS)


def address_response_values(row: sqlite3.Row) -> dict[str, str]:
    values = {field: row[field] for field in ADDRESS_FIELDS}
    values["site_number"] = row["site_number"] or values["address_line_2"]
    values["street"] = row["street"] or values["address_line_1"]
    return values


def normalize_contacts(
    value: object, field: str, legacy_phones: set[str] | None = None
) -> list[dict[str, object]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValidationError(f"{field} must be a list.")
    contacts: list[dict[str, object]] = []
    for index, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            raise ValidationError(f"{field} entry {index} must be an object.")
        name = clean_text(item.get("full_name", ""), f"{field} name")
        role = clean_text(item.get("role", ""), f"{field} role")
        raw_phones = item.get("phone_numbers", [])
        if raw_phones is None:
            raw_phones = []
        if not isinstance(raw_phones, list):
            raise ValidationError(f"{field} phone numbers must be a list.")
        phones = [
            validate_phone(phone, f"{field} phone number", legacy_phones)
            for phone in raw_phones
            if clean_text(phone, f"{field} phone number")
        ]
        if not name and not role and not phones:
            continue
        if not name:
            raise ValidationError(f"Enter a name for each {field.lower()}.")
        if not phones:
            raise ValidationError(f"Add at least one phone number for {name}.")
        contacts.append({"full_name": name, "role": role, "phone_numbers": phones})
    return contacts


def normalize_addresses(
    value: object,
    address_type: str,
    legacy_phones: set[str] | None = None,
) -> list[dict[str, object]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValidationError(f"{address_type.title()} addresses must be a list.")
    result: list[dict[str, object]] = []
    for index, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            raise ValidationError(f"{address_type.title()} address {index} must be an object.")
        same_as_farm = item.get("same_as_farm", False)
        if not isinstance(same_as_farm, bool):
            raise ValidationError("Same-as-farm must be true or false.")
        same_as_billing = item.get("same_as_billing", False)
        if not isinstance(same_as_billing, bool):
            raise ValidationError("Same-as-billing must be true or false.")
        billing_position = item.get("billing_address_position")
        if billing_position is not None and (
            isinstance(billing_position, bool)
            or not isinstance(billing_position, int)
            or billing_position < 0
        ):
            raise ValidationError("Select a valid billing address.")
        address = normalize_address(item, f"{address_type.title()} address {index}")
        label = clean_text(item.get("label", ""), "Address name")
        contacts = normalize_contacts(
            item.get("contacts", []), "Address contact", legacy_phones
        )
        has_address_detail = any(value for key, value in address.items() if key != "country")
        if not same_as_farm and not same_as_billing and not label and not has_address_detail and not contacts:
            continue
        result.append(
            {
                "label": label,
                "same_as_farm": same_as_farm,
                "same_as_billing": same_as_billing,
                "billing_address_position": billing_position,
                **address,
                "contacts": contacts,
            }
        )
    return result


def normalize_farm(
    data: object, legacy_phones: set[str] | None = None
) -> dict[str, object]:
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    farm_name = clean_text(data.get("farm_name", ""), "Farm name")
    if not farm_name:
        raise ValidationError("Farm name is required.")
    company_name = clean_text(data.get("company_name", ""), "Company name")
    farm_address = normalize_address(data.get("farm_address", {}), "Farm address")

    raw_categories = data.get("categories", {})
    if not isinstance(raw_categories, dict):
        raise ValidationError("Categories must be an object.")
    categories: dict[str, int] = {}
    for category, quantity in raw_categories.items():
        if category not in CATEGORIES:
            raise ValidationError(f"Unknown farm category: {category}.")
        if (
            isinstance(quantity, bool)
            or not isinstance(quantity, (int, float))
            or not math.isfinite(quantity)
        ):
            raise ValidationError(f"{category} quantity must be a number.")
        if int(quantity) != quantity or quantity < 0:
            raise ValidationError(f"{category} quantity must be a whole number of 0 or more.")
        categories[category] = int(quantity)

    billing_addresses = normalize_addresses(
        data.get("billing_addresses", []), "billing", legacy_phones
    )
    delivery_addresses = normalize_addresses(
        data.get("delivery_addresses", []), "delivery", legacy_phones
    )
    for delivery in delivery_addresses:
        if not delivery["same_as_billing"]:
            continue
        billing_position = delivery["billing_address_position"]
        billing_position = 0 if billing_position is None else billing_position
        if billing_position >= len(billing_addresses):
            raise ValidationError("Select a valid billing address for delivery.")
        billing_address = billing_addresses[billing_position]
        for field in ADDRESS_FIELDS:
            delivery[field] = billing_address[field]

    return {
        "farm_name": farm_name,
        "company_name": company_name,
        "farm_address": farm_address,
        "in_charges": normalize_contacts(
            data.get("in_charges", []), "In-charge", legacy_phones
        ),
        "categories": categories,
        "billing_addresses": billing_addresses,
        "delivery_addresses": delivery_addresses,
    }


def canonical(value: str) -> str:
    return " ".join(value.casefold().split())


def find_duplicates(
    connection: sqlite3.Connection, farm: dict[str, object], exclude_id: str | None = None
) -> list[dict[str, str]]:
    charges = farm["in_charges"]
    assert isinstance(charges, list)
    phone_set = {
        re.sub(r"\D", "", phone)
        for contact in charges
        for phone in contact["phone_numbers"]
    }
    rows = connection.execute(
        "SELECT id, farm_name, company_name, city, locality FROM farms WHERE id != ?",
        (exclude_id or "",),
    ).fetchall()
    duplicates: list[dict[str, str]] = []
    for row in rows:
        same_name = canonical(row["farm_name"]) == canonical(str(farm["farm_name"]))
        same_company_location = (
            bool(farm["company_name"])
            and canonical(row["company_name"]) == canonical(str(farm["company_name"]))
            and (canonical(row["city"]) == canonical(farm["farm_address"]["city"]))
            and (canonical(row["locality"]) == canonical(farm["farm_address"]["locality"]))
        )
        if same_name or same_company_location:
            duplicates.append({"id": row["id"], "farm_name": row["farm_name"]})
            continue
        if phone_set:
            existing_phones = connection.execute(
                """
                SELECT p.phone
                FROM in_charge_phones p
                JOIN in_charges c ON c.id = p.contact_id
                WHERE c.farm_id = ?
                """,
                (row["id"],),
            ).fetchall()
            if phone_set.intersection(re.sub(r"\D", "", phone[0]) for phone in existing_phones):
                duplicates.append({"id": row["id"], "farm_name": row["farm_name"]})
    return duplicates


def _insert_contact(
    connection: sqlite3.Connection,
    table: str,
    phone_table: str,
    parent_id: str,
    contact: dict[str, object],
    position: int,
) -> None:
    contact_id = str(uuid.uuid4())
    if table == "in_charges":
        connection.execute(
            "INSERT INTO in_charges(id, farm_id, full_name, role, position) VALUES (?, ?, ?, ?, ?)",
            (contact_id, parent_id, contact["full_name"], contact["role"], position),
        )
    else:
        connection.execute(
            "INSERT INTO address_contacts(id, address_id, full_name, position) VALUES (?, ?, ?, ?)",
            (contact_id, parent_id, contact["full_name"], position),
        )
    for phone_position, phone in enumerate(contact["phone_numbers"]):
        connection.execute(
            f"INSERT INTO {phone_table}(id, contact_id, phone, position) VALUES (?, ?, ?, ?)",
            (str(uuid.uuid4()), contact_id, phone, phone_position),
        )


def _save_farm_children(
    connection: sqlite3.Connection, farm_id: str, farm: dict[str, object]
) -> None:
    for position, contact in enumerate(farm["in_charges"]):
        _insert_contact(
            connection,
            "in_charges",
            "in_charge_phones",
            farm_id,
            contact,
            position,
        )
    for category, quantity in farm["categories"].items():
        connection.execute(
            "INSERT INTO farm_categories(farm_id, category, quantity) VALUES (?, ?, ?)",
            (farm_id, category, quantity),
        )

    farm_address = farm["farm_address"]
    for address_type in ("billing", "delivery"):
        for position, address in enumerate(farm[f"{address_type}_addresses"]):
            saved_address = {
                key: farm_address[key] if address["same_as_farm"] else address[key]
                for key in ADDRESS_FIELDS
            }
            address_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO addresses(
                    id, farm_id, address_type, label, same_as_farm,
                    same_as_billing, billing_address_position,
                    site_number, street, address_line_1, address_line_2, landmark,
                    country, district, locality, city, state, pin_code, position
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    address_id,
                    farm_id,
                    address_type,
                    address["label"],
                    int(address["same_as_farm"]),
                    int(address["same_as_billing"]),
                    address["billing_address_position"],
                    *address_storage_values(saved_address),
                    position,
                ),
            )
            for contact_position, contact in enumerate(address["contacts"]):
                _insert_contact(
                    connection,
                    "address_contacts",
                    "address_contact_phones",
                    address_id,
                    contact,
                    contact_position,
                )


def save_farm(
    connection: sqlite3.Connection,
    data: object,
    farm_id: str | None = None,
    owner_user_id: str | None = None,
    updated_by_user_id: str | None = None,
) -> dict[str, object]:
    legacy_phones: set[str] = set()
    if farm_id:
        legacy_phones = {
            row["phone"]
            for row in connection.execute(
                """
                SELECT p.phone
                FROM in_charge_phones p
                JOIN in_charges c ON c.id = p.contact_id
                WHERE c.farm_id = ?
                UNION
                SELECT p.phone
                FROM address_contact_phones p
                JOIN address_contacts c ON c.id = p.contact_id
                JOIN addresses a ON a.id = c.address_id
                WHERE a.farm_id = ?
                """,
                (farm_id, farm_id),
            )
        }
    farm = normalize_farm(data, legacy_phones)
    duplicates = find_duplicates(connection, farm, exclude_id=farm_id)
    if duplicates:
        raise DuplicateFarmError(duplicates)
    now = datetime.now(timezone.utc).isoformat()
    with connection:
        if farm_id:
            existing = connection.execute("SELECT id FROM farms WHERE id = ?", (farm_id,)).fetchone()
            if not existing:
                raise KeyError("Farm not found.")
            connection.execute(
                """
                UPDATE farms
                SET farm_name = ?, company_name = ?, site_number = ?, street = ?,
                    address_line_1 = ?, address_line_2 = ?, landmark = ?, country = ?,
                    district = ?, locality = ?, city = ?, state = ?, pin_code = ?,
                    last_updated_by = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    farm["farm_name"],
                    farm["company_name"],
                    *address_storage_values(farm["farm_address"]),
                    updated_by_user_id,
                    now,
                    farm_id,
                ),
            )
            connection.execute("DELETE FROM in_charges WHERE farm_id = ?", (farm_id,))
            connection.execute("DELETE FROM farm_categories WHERE farm_id = ?", (farm_id,))
            connection.execute("DELETE FROM addresses WHERE farm_id = ?", (farm_id,))
        else:
            farm_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO farms(
                    id, farm_name, company_name, site_number, street, address_line_1,
                    address_line_2, landmark, country, district, locality, city,
                    state, pin_code, owner_user_id, created_by_user_id, last_updated_by,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    farm_id,
                    farm["farm_name"],
                    farm["company_name"],
                    *address_storage_values(farm["farm_address"]),
                    owner_user_id,
                    owner_user_id,
                    updated_by_user_id,
                    now,
                    now,
                ),
            )
        _save_farm_children(connection, farm_id, farm)
    result = get_farm(connection, farm_id)
    assert result is not None
    return result


def get_farm(connection: sqlite3.Connection, farm_id: str) -> dict[str, object] | None:
    row = connection.execute("SELECT * FROM farms WHERE id = ?", (farm_id,)).fetchone()
    if row is None:
        return None

    in_charges: list[dict[str, object]] = []
    for contact in connection.execute(
        "SELECT * FROM in_charges WHERE farm_id = ? ORDER BY position", (farm_id,)
    ):
        phones = connection.execute(
            "SELECT phone FROM in_charge_phones WHERE contact_id = ? ORDER BY position",
            (contact["id"],),
        ).fetchall()
        in_charges.append(
            {
                "full_name": contact["full_name"],
                "role": contact["role"],
                "phone_numbers": [phone["phone"] for phone in phones],
            }
        )
    categories = {
        item["category"]: item["quantity"]
        for item in connection.execute(
            "SELECT category, quantity FROM farm_categories WHERE farm_id = ?", (farm_id,)
        )
    }
    addresses: dict[str, list[dict[str, object]]] = {"billing": [], "delivery": []}
    for address in connection.execute(
        "SELECT * FROM addresses WHERE farm_id = ? ORDER BY position", (farm_id,)
    ):
        contacts: list[dict[str, object]] = []
        for contact in connection.execute(
            "SELECT * FROM address_contacts WHERE address_id = ? ORDER BY position",
            (address["id"],),
        ):
            phones = connection.execute(
                "SELECT phone FROM address_contact_phones WHERE contact_id = ? ORDER BY position",
                (contact["id"],),
            ).fetchall()
            contacts.append(
                {
                    "full_name": contact["full_name"],
                    "phone_numbers": [phone["phone"] for phone in phones],
                }
            )
        addresses[address["address_type"]].append(
            {
                "label": address["label"],
                "same_as_farm": bool(address["same_as_farm"]),
                "same_as_billing": bool(address["same_as_billing"]),
                "billing_address_position": address["billing_address_position"],
                **address_response_values(address),
                "contacts": contacts,
            }
        )
    creator = connection.execute(
        "SELECT full_name, employee_id FROM users WHERE id=?",
        (row["created_by_user_id"] or row["owner_user_id"],),
    ).fetchone()
    updater = connection.execute(
        "SELECT full_name FROM users WHERE id=?",
        (row["last_updated_by"],),
    ).fetchone()
    assignments = [
        {"id": item["id"], "full_name": item["full_name"], "employee_id": item["employee_id"]}
        for item in connection.execute(
            """
            SELECT u.id,u.full_name,u.employee_id
            FROM farm_assignments fa JOIN users u ON u.id=fa.user_id
            WHERE fa.farm_id=? ORDER BY u.full_name
            """,
            (farm_id,),
        )
    ]
    visit_history = [
        {
            "visit_date": item["report_date"],
            "dcr_report_id": item["report_id"],
            "visitor_name": item["visitor_name"] or "Not Recorded",
            "products_discussed": item["products_discussed"],
            "distance_km": item["distance_km"],
            "travel_expense": item["travel_expense"],
            "notes": item["notes"],
        }
        for item in connection.execute(
            """
            SELECT v.report_id,v.products_discussed,v.distance_km,v.travel_expense,v.notes,
                   r.report_date, u.full_name AS visitor_name
            FROM dcr_visits v
            JOIN dcr_reports r ON r.id=v.report_id
            LEFT JOIN users u ON u.id=COALESCE(v.visitor_user_id,r.sales_rep_id)
            WHERE v.farm_id=? ORDER BY r.report_date DESC
            """,
            (farm_id,),
        )
    ]
    return {
        "id": row["id"],
        "farm_name": row["farm_name"],
        "company_name": row["company_name"],
        "farm_address": address_response_values(row),
        "in_charges": in_charges,
        "categories": categories,
        "billing_addresses": addresses["billing"],
        "delivery_addresses": addresses["delivery"],
        "created_by_user_id": row["created_by_user_id"] or row["owner_user_id"],
        "creator_name": creator["full_name"] if creator else "Not Recorded",
        "creator_employee_id": creator["employee_id"] if creator else "",
        "last_updated_by_name": updater["full_name"] if updater else "Not Recorded",
        "assigned_representatives": assignments,
        "visit_history": visit_history,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_farms(
    connection: sqlite3.Connection, query: str = "", all_records: bool = False
) -> list[dict[str, object]]:
    search = f"%{query.strip()}%"
    rows = connection.execute(
        """
        SELECT f.id, f.farm_name, f.company_name, f.locality, f.city, f.state,
            f.created_at, f.updated_at,
            COALESCE(f.created_by_user_id, f.owner_user_id) AS creator_id,
            creator.full_name AS creator_name,
            (SELECT u.full_name FROM dcr_visits v
             JOIN dcr_reports r ON r.id=v.report_id
             JOIN users u ON u.id=COALESCE(v.visitor_user_id,r.sales_rep_id)
             WHERE v.farm_id=f.id ORDER BY r.report_date DESC,r.updated_at DESC LIMIT 1) AS last_visited_by,
            (SELECT r.report_date FROM dcr_visits v JOIN dcr_reports r ON r.id=v.report_id
             WHERE v.farm_id=f.id ORDER BY r.report_date DESC,r.updated_at DESC LIMIT 1) AS last_visit_date,
            (SELECT COUNT(*) FROM dcr_visits v WHERE v.farm_id=f.id) AS total_visits,
            (SELECT full_name FROM in_charges c
             WHERE c.farm_id = f.id ORDER BY c.position LIMIT 1) AS primary_contact,
            (SELECT role FROM in_charges c
             WHERE c.farm_id = f.id ORDER BY c.position LIMIT 1) AS primary_role
        FROM farms f LEFT JOIN users creator ON creator.id=COALESCE(f.created_by_user_id,f.owner_user_id)
        WHERE f.farm_name LIKE ? COLLATE NOCASE
        ORDER BY f.farm_name COLLATE NOCASE
        LIMIT ?
        """,
        (search, -1 if all_records else 500),
    ).fetchall()
    return [dict(row) for row in rows]


def get_orders(connection: sqlite3.Connection, farm_id: str) -> list[dict[str, object]]:
    rows = connection.execute(
        """
        SELECT o.id, o.order_number, o.order_date, o.products, o.quantity, o.grand_total,
            o.total_price, o.status, o.workflow_status,
            creator.full_name AS creator_name,
            creator.employee_id AS creator_employee_id
        FROM orders o
        LEFT JOIN users creator ON creator.id = o.created_by_user_id
        WHERE o.farm_id = ?
        ORDER BY o.order_date DESC
        """,
        (farm_id,),
    ).fetchall()
    result = []
    for row in rows:
        try:
            total_price = str(Decimal(row["total_price"]))
        except InvalidOperation:
            total_price = row["total_price"]
        result.append(
            {
                "id": row["id"],
                "order_number": row["order_number"],
                "order_date": row["order_date"],
                "products": row["products"],
                "quantity": row["quantity"],
                "total_price": str(row["grand_total"] or total_price),
                "status": row["status"],
                "workflow_status": row["workflow_status"] or row["status"],
                "creator_name": row["creator_name"] or "Not Recorded",
                "creator_employee_id": row["creator_employee_id"] or "",
            }
        )
    return result


def _decimal(value: object, field: str, *, minimum: Decimal | None = None) -> Decimal:
    if isinstance(value, bool):
        raise ValidationError(f"{field} must be a number.")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{field} must be a number.") from None
    if not number.is_finite() or (minimum is not None and number < minimum):
        raise ValidationError(f"{field} must be {minimum} or greater." if minimum is not None else f"{field} must be a finite number.")
    return number


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


def _text_address(
    value: object, field: str, legacy_phones: set[str] | None = None
) -> dict[str, object] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValidationError(f"{field} must be an address object.")
    same_as_farm = value.get("same_as_farm", value.get("same_as_billing", False))
    if not isinstance(same_as_farm, bool):
        raise ValidationError(f"{field} same-as-farm must be true or false.")
    address = normalize_address(value, field)
    return {
        "id": clean_text(value.get("id", ""), f"{field} ID") or None,
        "label": clean_text(value.get("label", ""), f"{field} name"),
        "same_as_farm": same_as_farm,
        "same_as_billing": value.get("same_as_billing", same_as_farm),
        **address,
        "contacts": normalize_contacts(
            value.get("contacts", []), f"{field} contact", legacy_phones
        ),
        "save_to_farm": value.get("save_to_farm") is True,
    }


def normalize_order(
    connection: sqlite3.Connection,
    data: object,
    *,
    submitted: bool,
    legacy_phones: set[str] | None = None,
) -> dict[str, object]:
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    farm_id = clean_text(data.get("farm_id"), "Farm")
    order_date = clean_text(data.get("order_date"), "Order date") or date.today().isoformat()
    try:
        date.fromisoformat(order_date)
    except ValueError:
        raise ValidationError("Order date must be a valid date.") from None
    expected_delivery_date = clean_text(data.get("expected_delivery_date"), "Expected delivery date")
    if expected_delivery_date:
        try:
            date.fromisoformat(expected_delivery_date)
        except ValueError:
            raise ValidationError("Expected delivery date must be a valid date.") from None

    raw_items = data.get("items", [])
    if not isinstance(raw_items, list):
        raise ValidationError("Order items must be a list.")
    items: list[dict[str, object]] = []
    subtotal = Decimal("0")
    total_gst = Decimal("0")
    for index, raw_item in enumerate(raw_items, start=1):
        if not isinstance(raw_item, dict):
            raise ValidationError(f"Order item {index} must be an object.")
        product_id = clean_text(raw_item.get("product_id"), f"Product {index}")
        if not product_id:
            if not raw_item.get("quantity"):
                continue
            raise ValidationError(f"Select a product for order item {index}.")
        product_row = connection.execute(
            "SELECT id,name,unit_price,gst_percent,availability_status FROM products WHERE id=?",
            (product_id,),
        ).fetchone()
        if product_row is None:
            raise ValidationError(f"Product {index} is not in the current product catalog.")
        if submitted and product_row["availability_status"] != "Available":
            raise ValidationError(f"{product_row['name']} is currently unavailable.")
        product = {
            "id": product_row["id"],
            "name": product_row["name"],
            "unit_price": product_row["unit_price"] if product_row["unit_price"] not in (None, "") else None,
            "gst_percent": product_row["gst_percent"] if product_row["gst_percent"] not in (None, "") else None,
        }
        quantity = _decimal(raw_item.get("quantity"), f"{product['name']} quantity", minimum=Decimal("0"))
        if quantity == 0:
            raise ValidationError(f"Enter a quantity for {product['name']}.")
        raw_unit_price = product["unit_price"] if product["unit_price"] is not None else raw_item.get("unit_price")
        if raw_unit_price in (None, ""):
            if submitted:
                raise ValidationError(f"Enter a unit price for {product['name']}.")
            unit_price = Decimal("0")
        else:
            unit_price = _decimal(raw_unit_price, f"{product['name']} unit price", minimum=Decimal("0"))
        raw_gst = product["gst_percent"] if product["gst_percent"] is not None else raw_item.get("gst_percent")
        if raw_gst in (None, ""):
            if submitted:
                raise ValidationError(f"Enter a GST percentage for {product['name']}.")
            gst_percent = Decimal("0")
        else:
            gst_percent = _decimal(raw_gst, f"{product['name']} GST", minimum=Decimal("0"))
        if gst_percent > 100:
            raise ValidationError("GST percentage cannot exceed 100.")
        line_subtotal = _money(unit_price * quantity)
        gst_amount = _money(line_subtotal * gst_percent / 100)
        line_total = line_subtotal + gst_amount
        subtotal += line_subtotal
        total_gst += gst_amount
        items.append(
            {
                "product_id": product_id,
                "product_name": product["name"],
                "unit_price": unit_price,
                "quantity": quantity,
                "gst_percent": gst_percent,
                "subtotal": line_subtotal,
                "gst_amount": gst_amount,
                "total_cost": line_total,
            }
        )
    subtotal = _money(subtotal)
    total_gst = _money(total_gst)
    discount = _money(_decimal(data.get("discount_amount", "0"), "Discount amount", minimum=Decimal("0")))
    if discount > subtotal + total_gst:
        raise ValidationError("Discount cannot exceed the order total.")
    grand_total = subtotal + total_gst - discount

    billing_address = _text_address(
        data.get("billing_address"), "Billing address", legacy_phones
    )
    delivery_address = _text_address(
        data.get("delivery_address"), "Delivery address", legacy_phones
    )
    if delivery_address and delivery_address.get("same_as_billing"):
        if billing_address is None:
            raise ValidationError("Select or enter a billing address before using it for delivery.")
        delivery_address = {**billing_address, "save_to_farm": False, "same_as_billing": True}
    if submitted:
        if not farm_id:
            raise ValidationError("Select a farm before submitting the order.")
        if not items:
            raise ValidationError("Add at least one product before submitting the order.")
        if billing_address is None:
            raise ValidationError("Select or enter a billing address before submitting.")
        if delivery_address is None:
            raise ValidationError("Select or enter a delivery address before submitting.")

    raw_attachments = data.get("attachments", [])
    if not isinstance(raw_attachments, list) or len(raw_attachments) > MAX_ATTACHMENTS:
        raise ValidationError(f"Attach no more than {MAX_ATTACHMENTS} PO files.")
    attachments: list[dict[str, object]] = []
    for item in raw_attachments:
        if not isinstance(item, dict):
            raise ValidationError("Each PO attachment must be a file object.")
        filename = clean_text(item.get("filename"), "Attachment filename")
        encoded = clean_text(item.get("content_base64"), "Attachment data")
        if not filename or not encoded:
            raise ValidationError("Attachment filename and data are required.")
        try:
            content = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ValidationError(f"Attachment {filename} is not valid base64 data.") from None
        if not content or len(content) > MAX_ATTACHMENT_SIZE:
            raise ValidationError(f"Each PO file must be between 1 byte and {MAX_ATTACHMENT_SIZE // 1_000_000} MB.")
        content_type = clean_text(item.get("content_type"), "Attachment content type")
        attachments.append(
            {
                "filename": Path(filename).name[:255],
                "content_type": content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream",
                "content": content,
            }
        )
    keep_attachment_ids = data.get("keep_attachment_ids", [])
    if not isinstance(keep_attachment_ids, list) or any(not isinstance(item, str) for item in keep_attachment_ids):
        raise ValidationError("Existing attachment references are invalid.")
    if len(keep_attachment_ids) + len(attachments) > MAX_ATTACHMENTS:
        raise ValidationError(f"Attach no more than {MAX_ATTACHMENTS} PO files.")

    return {
        "farm_id": farm_id or None,
        "order_date": order_date,
        "expected_delivery_date": expected_delivery_date,
        "preferred_transport": clean_text(data.get("preferred_transport", ""), "Preferred transport"),
        "notes": clean_text(data.get("notes", ""), "Order notes"),
        "discount_amount": discount,
        "billing_address": billing_address,
        "delivery_address": delivery_address,
        "items": items,
        "subtotal": subtotal,
        "total_gst": total_gst,
        "grand_total": grand_total,
        "attachments": attachments,
        "keep_attachment_ids": list(dict.fromkeys(keep_attachment_ids)),
        "status": "submitted" if submitted else "draft",
    }


def _next_order_number(connection: sqlite3.Connection) -> str:
    year = datetime.now(timezone.utc).year
    row = connection.execute(
        "SELECT last_value FROM order_sequences WHERE year = ?",
        (year,),
    ).fetchone()
    if row is None:
        last_value = 1
        connection.execute(
            "INSERT INTO order_sequences(year, last_value) VALUES (?, ?)",
            (year, last_value),
        )
    else:
        last_value = int(row["last_value"]) + 1
        connection.execute(
            "UPDATE order_sequences SET last_value = ? WHERE year = ?",
            (last_value, year),
        )
    return f"ORD-{year}-{last_value:04d}"


def _save_order_address(
    connection: sqlite3.Connection, farm_id: str, kind: str, address: dict[str, object]
) -> None:
    if not address.get("save_to_farm") or address.get("id") or address.get("same_as_billing") or address.get("same_as_farm"):
        return
    address_id = str(uuid.uuid4())
    position = connection.execute(
        "SELECT COALESCE(MAX(position), -1) + 1 FROM addresses WHERE farm_id = ? AND address_type = ?",
        (farm_id, kind),
    ).fetchone()[0]
    connection.execute(
        """
        INSERT INTO addresses(
            id, farm_id, address_type, label, same_as_farm,
            site_number, street, address_line_1, address_line_2, landmark,
            country, district, locality, city, state, pin_code, position
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            address_id,
            farm_id,
            kind,
            address["label"] or f"Added from {kind.title()} order",
            int(address["same_as_farm"]),
            *address_storage_values(address),
            position,
        ),
    )


def save_order(
    connection: sqlite3.Connection,
    data: object,
    *,
    order_id: str | None = None,
    submitted: bool,
    representative_id: str | None = None,
) -> dict[str, object]:
    farm_id = data.get("farm_id") if isinstance(data, dict) else None
    legacy_phones: set[str] = set()
    if isinstance(farm_id, str) and farm_id:
        legacy_phones = {
            row["phone"]
            for row in connection.execute(
                """
                SELECT p.phone
                FROM in_charge_phones p
                JOIN in_charges c ON c.id = p.contact_id
                WHERE c.farm_id = ?
                UNION
                SELECT p.phone
                FROM address_contact_phones p
                JOIN address_contacts c ON c.id = p.contact_id
                JOIN addresses a ON a.id = c.address_id
                WHERE a.farm_id = ?
                """,
                (farm_id, farm_id),
            )
        }
    order = normalize_order(connection, data, submitted=submitted, legacy_phones=legacy_phones)
    now = datetime.now(timezone.utc).isoformat()
    with connection:
        if order["farm_id"] and not connection.execute(
            "SELECT 1 FROM farms WHERE id = ?", (order["farm_id"],)
        ).fetchone():
            raise ValidationError("The selected farm does not exist in the CRM directory.")
        if order_id:
            existing = connection.execute(
                "SELECT status, order_number FROM orders WHERE id = ?", (order_id,)
            ).fetchone()
            if existing is None:
                raise KeyError("Order not found.")
            if existing["status"] != "draft":
                raise ValidationError("Submitted orders cannot be edited.")
            order_number = existing["order_number"]
            connection.execute(
                """
                UPDATE orders SET farm_id = ?, order_date = ?, status = ?,
                    subtotal = ?, total_gst = ?, discount_amount = ?, grand_total = ?,
                    total_price = ?, products = ?, quantity = ?,
                    billing_address_snapshot = ?, delivery_address_snapshot = ?,
                    preferred_transport = ?, expected_delivery_date = ?, notes = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                _order_update_values(order, now) + (order_id,),
            )
        else:
            order_id = str(uuid.uuid4())
            order_number = _next_order_number(connection)
            connection.execute(
                """
                INSERT INTO orders(
                    id, order_number, sales_rep_id, created_by_user_id, farm_id, order_date, products, quantity, total_price,
                    status, subtotal, total_gst, discount_amount, grand_total,
                    billing_address_snapshot, delivery_address_snapshot, preferred_transport,
                    expected_delivery_date, notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (order_id, order_number,
                 representative_id if representative_id is not None else DCR_REPRESENTATIVE_ID,
                 representative_id if representative_id is not None else DCR_REPRESENTATIVE_ID)
                + _order_insert_values(order, now),
            )
        connection.execute("DELETE FROM order_items WHERE order_id = ?", (order_id,))
        for position, item in enumerate(order["items"]):
            connection.execute(
                """
                INSERT INTO order_items(
                    id, order_id, position, product_id, product_name, unit_price,
                    quantity, gst_percent, gst_amount, total_cost
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()), order_id, position, item["product_id"], item["product_name"],
                    str(item["unit_price"]), str(item["quantity"]), str(item["gst_percent"]),
                    str(item["gst_amount"]), str(item["total_cost"]),
                ),
            )
        if order_id:
            if order["keep_attachment_ids"]:
                placeholders = ",".join("?" for _ in order["keep_attachment_ids"])
                connection.execute(
                    f"DELETE FROM order_attachments WHERE order_id = ? AND id NOT IN ({placeholders})",
                    (order_id, *order["keep_attachment_ids"]),
                )
                valid_ids = connection.execute(
                    f"SELECT id FROM order_attachments WHERE order_id = ? AND id IN ({placeholders})",
                    (order_id, *order["keep_attachment_ids"]),
                ).fetchall()
                if len(valid_ids) != len(order["keep_attachment_ids"]):
                    raise ValidationError("An attachment reference does not belong to this order.")
            else:
                connection.execute("DELETE FROM order_attachments WHERE order_id = ?", (order_id,))
        next_position = connection.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM order_attachments WHERE order_id = ?",
            (order_id,),
        ).fetchone()[0]
        for offset, attachment in enumerate(order["attachments"]):
            connection.execute(
                """
                INSERT INTO order_attachments(id, order_id, filename, content_type, content, position)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()), order_id, attachment["filename"], attachment["content_type"],
                    attachment["content"], next_position + offset,
                ),
            )
        if submitted and order["farm_id"]:
            for kind in ("billing", "delivery"):
                address = order[f"{kind}_address"]
                if address:
                    _save_order_address(connection, order["farm_id"], kind, address)
    result = get_order(connection, order_id)
    assert result is not None
    return result


def _order_insert_values(order: dict[str, object], now: str) -> tuple[object, ...]:
    billing = order["billing_address"]
    delivery = order["delivery_address"]
    products = ", ".join(item["product_name"] for item in order["items"])
    quantity = sum((item["quantity"] for item in order["items"]), Decimal("0"))
    return (
        order["farm_id"], order["order_date"], products, float(quantity),
        str(order["grand_total"]), order["status"], str(order["subtotal"]),
        str(order["total_gst"]), str(order["discount_amount"]), str(order["grand_total"]),
        json.dumps(billing, ensure_ascii=False) if billing else "{}",
        json.dumps(delivery, ensure_ascii=False) if delivery else "{}",
        order["preferred_transport"], order["expected_delivery_date"], order["notes"],
        now, now,
    )


def _order_update_values(order: dict[str, object], now: str) -> tuple[object, ...]:
    billing = order["billing_address"]
    delivery = order["delivery_address"]
    products = ", ".join(item["product_name"] for item in order["items"])
    quantity = sum((item["quantity"] for item in order["items"]), Decimal("0"))
    return (
        order["farm_id"], order["order_date"], order["status"], str(order["subtotal"]),
        str(order["total_gst"]), str(order["discount_amount"]), str(order["grand_total"]),
        str(order["grand_total"]), products, float(quantity),
        json.dumps(billing, ensure_ascii=False) if billing else "{}",
        json.dumps(delivery, ensure_ascii=False) if delivery else "{}",
        order["preferred_transport"], order["expected_delivery_date"], order["notes"], now,
    )


def get_order(connection: sqlite3.Connection, order_id: str) -> dict[str, object] | None:
    row = connection.execute(
        """
        SELECT o.*, f.farm_name,
               creator.full_name AS creator_name,
               creator.employee_id AS creator_employee_id
        FROM orders o LEFT JOIN farms f ON f.id = o.farm_id
        LEFT JOIN users creator ON creator.id = o.created_by_user_id
        WHERE o.id = ?
        """,
        (order_id,),
    ).fetchone()
    if row is None:
        return None
    try:
        billing_address = json.loads(row["billing_address_snapshot"])
        delivery_address = json.loads(row["delivery_address_snapshot"])
    except json.JSONDecodeError:
        billing_address, delivery_address = {}, {}
    items = [
        {
            "id": item["id"],
            "product_id": item["product_id"],
            "product_name": item["product_name"],
            "unit_price": item["unit_price"],
            "quantity": item["quantity"],
            "gst_percent": item["gst_percent"],
            "gst_amount": item["gst_amount"],
            "total_cost": item["total_cost"],
        }
        for item in connection.execute(
            "SELECT * FROM order_items WHERE order_id = ? ORDER BY position", (order_id,)
        )
    ]
    attachments = [
        {"id": item["id"], "filename": item["filename"], "content_type": item["content_type"]}
        for item in connection.execute(
            "SELECT id, filename, content_type FROM order_attachments WHERE order_id = ? ORDER BY position",
            (order_id,),
        )
    ]
    status_history = [
        dict(item)
        for item in connection.execute(
            """
            SELECT h.id, h.previous_status, h.new_status, h.updated_by, h.updated_role, h.remarks, h.created_at,
                   u.full_name AS updated_by_name
            FROM order_status_history h LEFT JOIN users u ON u.id = h.updated_by
            WHERE h.order_id = ? ORDER BY h.created_at ASC
            """,
            (order_id,),
        )
    ]
    return {
        "id": row["id"],
        "order_number": row["order_number"],
        "farm_id": row["farm_id"],
        "sales_rep_id": row["sales_rep_id"],
        "created_by_user_id": row["created_by_user_id"],
        "creator_name": row["creator_name"] or "Not Recorded",
        "creator_employee_id": row["creator_employee_id"] or "",
        "farm_name": row["farm_name"],
        "order_date": row["order_date"],
        "status": row["status"],
        "workflow_status": row["workflow_status"] if "workflow_status" in row.keys() else "Order Placed",
        "status_updated_at": row["status_updated_at"],
        "status_updated_by": row["status_updated_by"],
        "status_history": status_history,
        "items": items,
        "subtotal": row["subtotal"],
        "total_gst": row["total_gst"],
        "discount_amount": row["discount_amount"],
        "grand_total": row["grand_total"],
        "billing_address": billing_address,
        "delivery_address": delivery_address,
        "preferred_transport": row["preferred_transport"],
        "expected_delivery_date": row["expected_delivery_date"],
        "notes": row["notes"],
        "attachments": attachments,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_orders(connection: sqlite3.Connection) -> list[dict[str, object]]:
    rows = connection.execute(
        """
        SELECT o.id, o.order_number, o.farm_id, o.sales_rep_id, o.created_by_user_id,
               o.order_date, o.products, o.quantity, o.grand_total, o.status,
               o.workflow_status, o.status_updated_at, o.status_updated_by,
               creator.full_name AS creator_name,
               creator.employee_id AS creator_employee_id
        FROM orders o
        LEFT JOIN users creator ON creator.id = o.created_by_user_id
        ORDER BY o.created_at DESC LIMIT 1000
        """
    ).fetchall()
    result = []
    for row in rows:
        farm = connection.execute("SELECT farm_name FROM farms WHERE id = ?", (row["farm_id"],)).fetchone()
        result.append({**dict(row), "farm_name": farm["farm_name"] if farm else ""})
    return result


def _sales_total(
    connection: sqlite3.Connection, representative_id: str | None, start: str, end: str
) -> Decimal:
    rows = connection.execute(
        """
        SELECT grand_total FROM orders
        WHERE status = 'submitted' AND sales_rep_id IS ?
            AND order_date >= ? AND order_date < ?
        """,
        (representative_id, start, end),
    ).fetchall()
    return sum((Decimal(row["grand_total"] or "0") for row in rows), Decimal("0"))


def get_dashboard_data(connection: sqlite3.Connection, representative_id: str | None = None) -> dict[str, object]:
    today = date.today()
    representative_id = DCR_REPRESENTATIVE_ID if representative_id is None else representative_id
    current_month_start = today.replace(day=1)
    if current_month_start.month == 1:
        previous_month_start = date(current_month_start.year - 1, 12, 1)
    else:
        previous_month_start = date(
            current_month_start.year, current_month_start.month - 1, 1
        )
    current_month_end = (
        date(current_month_start.year + 1, 1, 1)
        if current_month_start.month == 12
        else date(current_month_start.year, current_month_start.month + 1, 1)
    )
    current_sales = _sales_total(
        connection,
        representative_id,
        current_month_start.isoformat(),
        current_month_end.isoformat(),
    )
    previous_sales = _sales_total(
        connection,
        representative_id,
        previous_month_start.isoformat(),
        current_month_start.isoformat(),
    )
    percent_change = (
        (current_sales - previous_sales) * Decimal("100") / previous_sales
        if previous_sales
        else None
    )

    quarter_start_month = ((today.month - 1) // 3) * 3 + 1
    quarter_start = date(today.year, quarter_start_month, 1)
    quarter_months = [
        date(today.year, quarter_start_month + offset, 1)
        for offset in range(3)
    ]
    quarter_end = (
        date(today.year + 1, 1, 1)
        if quarter_start_month == 10
        else date(today.year, quarter_start_month + 3, 1)
    )
    quarter_sales: dict[str, Decimal] = {}
    for row in connection.execute(
        """
        SELECT substr(order_date, 1, 7) AS month, grand_total
        FROM orders
        WHERE status = 'submitted' AND sales_rep_id IS ?
            AND order_date >= ? AND order_date < ?
        """,
        (representative_id, quarter_start.isoformat(), quarter_end.isoformat()),
    ):
        quarter_sales[row["month"]] = (
            quarter_sales.get(row["month"], Decimal("0"))
            + Decimal(row["grand_total"] or "0")
        )

    dcr = connection.execute(
        """
        SELECT id FROM dcr_reports
        WHERE report_date = ? AND sales_rep_id IS ?
        ORDER BY updated_at DESC LIMIT 1
        """,
        (today.isoformat(), representative_id),
    ).fetchone()
    recent_orders = [
        dict(row)
        for row in connection.execute(
            """
            SELECT o.id, o.order_number, o.order_date, o.products, o.quantity,
                o.grand_total, o.status, COALESCE(f.farm_name, '') AS farm_name
            FROM orders o LEFT JOIN farms f ON f.id = o.farm_id
            WHERE o.status = 'submitted' AND o.sales_rep_id IS ?
            ORDER BY o.order_date DESC, o.created_at DESC
            LIMIT 5
            """,
            (representative_id,),
        )
    ]
    return {
        "date": today.isoformat(),
        "representative_id": representative_id,
        "dcr": {
            "status": "completed" if dcr else "pending",
            "report_id": dcr["id"] if dcr else None,
        },
        "sales": {
            "current_month": str(current_sales.quantize(MONEY_PLACES)),
            "previous_month": str(previous_sales.quantize(MONEY_PLACES)),
            "percent_change": (
                str(percent_change.quantize(Decimal("0.01")))
                if percent_change is not None
                else None
            ),
            "quarter": [
                {
                    "month": month.strftime("%Y-%m"),
                    "label": month.strftime("%b"),
                    "amount": str(
                        quarter_sales.get(month.strftime("%Y-%m"), Decimal("0")).quantize(
                            MONEY_PLACES
                        )
                    ),
                }
                for month in quarter_months
            ],
        },
        "recent_orders": recent_orders,
    }


def get_attachment(
    connection: sqlite3.Connection, order_id: str, attachment_id: str
) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT id, filename, content_type, content
        FROM order_attachments WHERE order_id = ? AND id = ?
        """,
        (order_id, attachment_id),
    ).fetchone()


def normalize_dcr_report(
    data: object, *, allow_legacy_blank_location: bool = False
) -> dict[str, object]:
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    report_date = clean_text(data.get("report_date"), "Report date")
    try:
        date.fromisoformat(report_date)
    except ValueError:
        raise ValidationError("Report date must be a valid date.") from None
    location = clean_text(data.get("location", ""), "Location")
    if DCR_REGIONS and location not in DCR_REGIONS and not (
        allow_legacy_blank_location and not location
    ):
        raise ValidationError("Select a configured location.")
    if not DCR_REGIONS and location:
        raise ValidationError("No locations are configured yet.")

    daily_allowance = _money(_decimal(data.get("daily_allowance", "0"), "Daily allowance", minimum=Decimal("0")))
    hotel_expense = _money(_decimal(data.get("hotel_expense", "0"), "Hotel expense", minimum=Decimal("0")))
    raw_visits = data.get("visits", [])
    if not isinstance(raw_visits, list):
        raise ValidationError("Client visits must be a list.")
    visits: list[dict[str, object]] = []
    total_travel = Decimal("0")
    for index, raw_visit in enumerate(raw_visits, start=1):
        if not isinstance(raw_visit, dict):
            raise ValidationError(f"Client visit {index} must be an object.")
        farm_id = clean_text(raw_visit.get("farm_id", ""), f"Client {index} farm")
        distance_raw = clean_text(raw_visit.get("distance_km", ""), f"Client {index} distance")
        travel_raw = clean_text(raw_visit.get("travel_expense", ""), f"Client {index} travel expense")
        products = clean_text(raw_visit.get("products_discussed", ""), f"Client {index} products")
        notes = clean_text(raw_visit.get("notes", ""), f"Client {index} notes")
        if not farm_id:
            if distance_raw or travel_raw or products or notes:
                raise ValidationError(f"Select a farm for Client {index} or clear the visit details.")
            continue
        distance = _decimal(distance_raw or "0", f"Client {index} distance", minimum=Decimal("0"))
        travel_expense = _money(_decimal(travel_raw or "0", f"Client {index} travel expense", minimum=Decimal("0")))
        visits.append({
            "farm_id": farm_id,
            "distance_km": distance,
            "travel_expense": travel_expense,
            "products_discussed": products,
            "notes": notes,
        })
        total_travel += travel_expense
    total_travel = _money(total_travel)
    total_expense = _money(daily_allowance + hotel_expense + total_travel)

    raw_receipts = data.get("receipts", [])
    if not isinstance(raw_receipts, list) or len(raw_receipts) > MAX_DCR_ATTACHMENTS:
        raise ValidationError(f"Attach no more than {MAX_DCR_ATTACHMENTS} receipts.")
    receipts: list[dict[str, object]] = []
    for item in raw_receipts:
        if not isinstance(item, dict):
            raise ValidationError("Each receipt must be a file object.")
        filename = clean_text(item.get("filename"), "Receipt filename")
        encoded = clean_text(item.get("content_base64"), "Receipt data")
        if not filename or not encoded:
            raise ValidationError("Receipt filename and data are required.")
        try:
            content = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ValidationError(f"Receipt {filename} is not valid base64 data.") from None
        if not content or len(content) > MAX_ATTACHMENT_SIZE:
            raise ValidationError(f"Each receipt must be between 1 byte and {MAX_ATTACHMENT_SIZE // 1_000_000} MB.")
        filename = Path(filename).name
        extension = Path(filename).suffix.lower()
        allowed_types = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".pdf": "application/pdf",
        }
        content_type = clean_text(item.get("content_type"), "Receipt content type").lower()
        if extension not in allowed_types:
            raise ValidationError("Attach only JPG, PNG, or PDF receipts.")
        if not content_type:
            content_type = allowed_types[extension]
        if content_type != allowed_types[extension]:
            raise ValidationError(f"Receipt {filename} must match its JPG, PNG, or PDF file type.")
        receipts.append({
            "filename": re.sub(r"[\x00-\x1f\x7f]", "", filename)[:255],
            "content_type": content_type,
            "content": content,
        })
    keep_receipt_ids = data.get("keep_receipt_ids", [])
    if not isinstance(keep_receipt_ids, list) or any(not isinstance(item, str) for item in keep_receipt_ids):
        raise ValidationError("Existing receipt references are invalid.")
    keep_receipt_ids = list(dict.fromkeys(keep_receipt_ids))
    if len(keep_receipt_ids) + len(receipts) > MAX_DCR_ATTACHMENTS:
        raise ValidationError(f"Attach no more than {MAX_DCR_ATTACHMENTS} receipts.")
    return {
        "report_date": report_date,
        "location": location,
        "daily_allowance": daily_allowance,
        "hotel_expense": hotel_expense,
        "total_travel": total_travel,
        "total_expense": total_expense,
        "visits": visits,
        "receipts": receipts,
        "keep_receipt_ids": keep_receipt_ids,
    }


def save_dcr_report(
    connection: sqlite3.Connection,
    data: object,
    *,
    report_id: str | None = None,
    representative_id: str | None = None,
) -> dict[str, object]:
    now = datetime.now(timezone.utc).isoformat()
    with connection:
        existing = None
        effective_representative = representative_id if representative_id is not None else DCR_REPRESENTATIVE_ID
        if report_id:
            existing = connection.execute(
                "SELECT sales_rep_id, location FROM dcr_reports WHERE id = ?", (report_id,)
            ).fetchone()
            if existing is None:
                raise KeyError("DCR report not found.")
            if existing["sales_rep_id"] != effective_representative:
                raise KeyError("DCR report not found.")
        report = normalize_dcr_report(
            data,
            allow_legacy_blank_location=bool(existing and not existing["location"]),
        )
        sales_rep_id = existing["sales_rep_id"] if existing else effective_representative
        duplicate = connection.execute(
            """
            SELECT id FROM dcr_reports
            WHERE report_date = ? AND location = ? AND sales_rep_id IS ?
                AND (? IS NULL OR id != ?)
            """,
            (report["report_date"], report["location"], sales_rep_id, report_id, report_id),
        ).fetchone()
        if duplicate:
            raise DuplicateDcrReportError(duplicate["id"])
        if report_id:
            connection.execute(
                """
                UPDATE dcr_reports SET report_date = ?, location = ?, daily_allowance = ?,
                    hotel_expense = ?, total_travel = ?, total_expense = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    report["report_date"], report["location"], str(report["daily_allowance"]),
                    str(report["hotel_expense"]), str(report["total_travel"]),
                    str(report["total_expense"]), now, report_id,
                ),
            )
        else:
            report_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO dcr_reports(
                    id, sales_rep_id, report_date, location, daily_allowance, hotel_expense,
                    total_travel, total_expense, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report_id, sales_rep_id, report["report_date"], report["location"],
                    str(report["daily_allowance"]), str(report["hotel_expense"]),
                    str(report["total_travel"]), str(report["total_expense"]), now, now,
                ),
            )
        for visit in report["visits"]:
            farm = connection.execute(
                "SELECT farm_name FROM farms WHERE id = ?", (visit["farm_id"],)
            ).fetchone()
            if farm is None:
                raise ValidationError("A selected client farm no longer exists in the CRM.")
        connection.execute("DELETE FROM dcr_visits WHERE report_id = ?", (report_id,))
        for position, visit in enumerate(report["visits"]):
            farm_name = connection.execute(
                "SELECT farm_name FROM farms WHERE id = ?", (visit["farm_id"],)
            ).fetchone()["farm_name"]
            connection.execute(
                """
                INSERT INTO dcr_visits(
                    id, report_id, farm_id, farm_name_snapshot, distance_km,
                    travel_expense, products_discussed, notes, position, visitor_user_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()), report_id, visit["farm_id"], farm_name,
                    str(visit["distance_km"]), str(visit["travel_expense"]),
                    visit["products_discussed"], visit["notes"], position, sales_rep_id,
                ),
            )
        if report["keep_receipt_ids"]:
            placeholders = ",".join("?" for _ in report["keep_receipt_ids"])
            connection.execute(
                f"DELETE FROM dcr_receipts WHERE report_id = ? AND id NOT IN ({placeholders})",
                (report_id, *report["keep_receipt_ids"]),
            )
            valid_receipts = connection.execute(
                f"SELECT id FROM dcr_receipts WHERE report_id = ? AND id IN ({placeholders})",
                (report_id, *report["keep_receipt_ids"]),
            ).fetchall()
            if len(valid_receipts) != len(report["keep_receipt_ids"]):
                raise ValidationError("A receipt reference does not belong to this DCR report.")
        else:
            connection.execute("DELETE FROM dcr_receipts WHERE report_id = ?", (report_id,))
        position = connection.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM dcr_receipts WHERE report_id = ?",
            (report_id,),
        ).fetchone()[0]
        for offset, receipt in enumerate(report["receipts"]):
            connection.execute(
                """
                INSERT INTO dcr_receipts(id, report_id, filename, content_type, content, position)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()), report_id, receipt["filename"], receipt["content_type"],
                    receipt["content"], position + offset,
                ),
            )
    saved = get_dcr_report(connection, report_id)
    assert saved is not None
    return saved


def get_dcr_report(
    connection: sqlite3.Connection, report_id: str
) -> dict[str, object] | None:
    report = connection.execute(
        """
        SELECT r.*, u.full_name AS sales_rep_name, u.employee_id AS sales_rep_employee_id
        FROM dcr_reports r LEFT JOIN users u ON u.id = r.sales_rep_id
        WHERE r.id = ?
        """,
        (report_id,),
    ).fetchone()
    if report is None:
        return None
    visits = [
        {
            "id": row["id"],
            "farm_id": row["farm_id"],
            "farm_name": row["farm_name"] or row["farm_name_snapshot"],
            "distance_km": row["distance_km"],
            "travel_expense": row["travel_expense"],
            "products_discussed": row["products_discussed"],
            "notes": row["notes"],
            "visitor_user_id": row["visitor_user_id"],
            "visitor_name": row["visitor_name"] or "Not Recorded",
        }
        for row in connection.execute(
            """
            SELECT v.*, f.farm_name, u.full_name AS visitor_name
            FROM dcr_visits v LEFT JOIN farms f ON f.id = v.farm_id
            LEFT JOIN users u ON u.id = v.visitor_user_id
            WHERE v.report_id = ? ORDER BY v.position
            """,
            (report_id,),
        )
    ]
    receipts = [
        {"id": row["id"], "filename": row["filename"], "content_type": row["content_type"]}
        for row in connection.execute(
            "SELECT id, filename, content_type FROM dcr_receipts WHERE report_id = ? ORDER BY position",
            (report_id,),
        )
    ]
    return {
        "id": report["id"],
        "sales_rep_id": report["sales_rep_id"],
        "sales_rep_name": report["sales_rep_name"] or "Not Recorded",
        "sales_rep_employee_id": report["sales_rep_employee_id"] or "",
        "report_date": report["report_date"],
        "location": report["location"],
        "daily_allowance": report["daily_allowance"],
        "hotel_expense": report["hotel_expense"],
        "total_travel": report["total_travel"],
        "total_expense": report["total_expense"],
        "expense_review_status": report["expense_review_status"],
        "expense_reviewed_by": report["expense_reviewed_by"],
        "expense_reviewed_at": report["expense_reviewed_at"],
        "expense_review_remarks": report["expense_review_remarks"],
        "visits": visits,
        "receipts": receipts,
        "created_at": report["created_at"],
        "updated_at": report["updated_at"],
    }


def get_expense_claim_details(
    connection: sqlite3.Connection, claim_id: str
) -> dict[str, object] | None:
    row = connection.execute(
        """
        SELECT c.*,u.full_name,u.employee_id
        FROM monthly_expense_claims c JOIN users u ON u.id=c.sales_rep_id
        WHERE c.id=?
        """,
        (claim_id,),
    ).fetchone()
    if row is None:
        return None
    claim = dict(row)
    lines = []
    for line_row in connection.execute(
        "SELECT * FROM monthly_claim_lines WHERE claim_id=? ORDER BY position",
        (claim_id,),
    ):
        line = dict(line_row)
        line["receipts"] = [
            dict(receipt)
            for receipt in connection.execute(
                """
                SELECT id,filename,content_type
                FROM dcr_receipts WHERE report_id=? ORDER BY position
                """,
                (line["dcr_report_id"],),
            )
        ]
        lines.append(line)
    claim["lines"] = lines
    claim["reviews"] = [
        dict(review)
        for review in connection.execute(
            """
            SELECT r.*,u.full_name AS reviewer_name
            FROM monthly_claim_reviews r LEFT JOIN users u ON u.id=r.reviewer_id
            WHERE r.claim_id=? ORDER BY r.created_at
            """,
            (claim_id,),
        )
    ]
    return claim


def list_dcr_reports(
    connection: sqlite3.Connection, year: int, month: int, representative_id: str | None = DCR_REPRESENTATIVE_ID
) -> list[dict[str, object]]:
    start = date(year, month, 1).isoformat()
    if month == 12:
        end = "9999-99-99" if year == 9999 else date(year + 1, 1, 1).isoformat()
    else:
        end = date(year, month + 1, 1).isoformat()
    return [
        dict(row)
        for row in connection.execute(
            """
            SELECT id, sales_rep_id, report_date, location, daily_allowance, hotel_expense,
                total_travel, total_expense
            FROM dcr_reports
            WHERE report_date >= ? AND report_date < ? AND sales_rep_id IS ?
            ORDER BY report_date
            """,
            (start, end, representative_id),
        )
    ]


def list_dcr_years(connection: sqlite3.Connection, representative_id: str | None = DCR_REPRESENTATIVE_ID) -> list[int]:
    years = {
        int(row["year"])
        for row in connection.execute(
            "SELECT DISTINCT substr(report_date, 1, 4) AS year FROM dcr_reports WHERE sales_rep_id IS ?",
            (representative_id,),
        )
    }
    years.add(date.today().year)
    return sorted(years, reverse=True)


def get_dcr_receipt(
    connection: sqlite3.Connection, report_id: str, receipt_id: str
) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT id, filename, content_type, content FROM dcr_receipts
        WHERE report_id = ? AND id = ?
        """,
        (report_id, receipt_id),
    ).fetchone()


class CrmRequestHandler(BaseHTTPRequestHandler):
    database_path: str | Path = DEFAULT_DB_PATH

    def log_message(self, format_string: str, *args: object) -> None:
        print(f"{self.address_string()} - {format_string % args}")

    def _json_response(self, status: int, payload: object, headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _attachment_response(self, attachment: sqlite3.Row, query: str) -> None:
        filename = Path(attachment["filename"]).name
        fallback_filename = re.sub(r"[^A-Za-z0-9._-]", "_", filename) or "attachment"
        content_type = str(attachment["content_type"]).split(";", 1)[0].strip().lower()
        if not re.fullmatch(r"[a-z0-9!#$&^_.+-]+/[a-z0-9!#$&^_.+-]+", content_type):
            content_type = "application/octet-stream"
        wants_download = parse_qs(query).get("download", ["0"])[0] == "1"
        inline_types = {
            "application/pdf",
            "image/gif",
            "image/jpeg",
            "image/png",
            "image/webp",
        }
        disposition = "inline" if not wants_download and content_type in inline_types else "attachment"
        body = bytes(attachment["content"])
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header(
            "Content-Disposition",
            f"{disposition}; filename=\"{fallback_filename}\"; filename*=UTF-8''{quote(filename)}",
        )
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self, max_size: int = MAX_BODY_SIZE) -> object:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValidationError("Invalid Content-Length header.") from error
        if length <= 0 or length > max_size:
            raise ValidationError("Request body is empty or too large.")
        try:
            return json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValidationError("Request body must contain valid JSON.") from error

    def _route_error(self, error: Exception) -> None:
        if isinstance(error, ValidationError):
            self._json_response(400, {"error": str(error)})
        elif isinstance(error, DuplicateFarmError):
            self._json_response(
                409,
                {"error": str(error), "duplicates": error.duplicates},
            )
        elif isinstance(error, DuplicateDcrReportError):
            self._json_response(
                409,
                {"error": str(error), "duplicate_id": error.report_id},
            )
        elif isinstance(error, KeyError):
            self._json_response(404, {"error": str(error).strip("'")})
        else:
            self._json_response(500, {"error": "An unexpected server error occurred."})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._serve_static("index.html", "text/html; charset=utf-8")
            return
        if parsed.path in ("/static/app.js", "/static/styles.css"):
            filename = parsed.path.rsplit("/", 1)[-1]
            content_type = "text/javascript; charset=utf-8" if filename.endswith(".js") else "text/css; charset=utf-8"
            self._serve_static(filename, content_type)
            return
        try:
            with closing(connect_database(self.database_path)) as connection:
                if parsed.path == "/api/auth/me":
                    user_count = connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]
                    if user_count == 0:
                        self._json_response(200, {"user": None, "legacy": True})
                        return
                    user = get_user_by_session(connection, self)
                    if user is None:
                        self._json_response(401, {"error": "Authentication required.", "authenticated": False})
                        return
                    self._json_response(200, {"user": user, "legacy": False})
                    return
                if parsed.path == "/api/admin/summary":
                    admin = require_user(connection, self, ("ADMIN",))
                    rep_count = connection.execute("SELECT COUNT(*) FROM users WHERE role='SALES_REP'").fetchone()[0]
                    active = connection.execute("SELECT COUNT(*) FROM users WHERE role='SALES_REP' AND status='ACTIVE'").fetchone()[0]
                    pending = connection.execute("SELECT COUNT(*) FROM users WHERE role='SALES_REP' AND status='PENDING APPROVAL'").fetchone()[0]
                    farms = connection.execute("SELECT COUNT(*) FROM farms").fetchone()[0]
                    orders = connection.execute("SELECT COUNT(*) FROM orders WHERE status='submitted'").fetchone()[0]
                    sales = connection.execute("SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM orders WHERE status='submitted'").fetchone()[0]
                    dcr_count = connection.execute("SELECT COUNT(*) FROM dcr_reports").fetchone()[0]
                    pending_expenses = connection.execute("SELECT COUNT(*) FROM dcr_reports WHERE expense_review_status='Pending Review'").fetchone()[0]
                    self._json_response(200, {"summary":{"representatives":rep_count,"active_representatives":active,"pending_registrations":pending,"farms":farms,"orders":orders,"sales":sales,"dcr_reports":dcr_count,"pending_expenses":pending_expenses}})
                    return
                if parsed.path == "/api/admin/products":
                    admin = require_user(connection, self, ("ADMIN",))
                    rows = connection.execute(
                        "SELECT id,name,code,description,unit_of_measure,unit_price,gst_percent,availability_status,created_at,updated_at FROM products ORDER BY name COLLATE NOCASE"
                    ).fetchall()
                    self._json_response(200, {"products":[dict(row) for row in rows]})
                    return
                if parsed.path == "/api/admin/representatives":
                    admin = require_user(connection, self, ("ADMIN",))
                    representatives = connection.execute(
                        """
                        SELECT id,full_name,employee_id,email,mobile,designation,role,status,created_at
                        FROM users WHERE role IN ('SALES_REP','PENDING','REJECTED')
                        ORDER BY full_name COLLATE NOCASE
                        """
                    ).fetchall()
                    result=[]
                    for rep in representatives:
                        user_id=rep["id"]
                        assigned=connection.execute(
                            "SELECT COUNT(*) FROM farm_assignments WHERE user_id=?", (user_id,)
                        ).fetchone()[0]
                        total_orders=connection.execute(
                            "SELECT COUNT(*) FROM orders WHERE created_by_user_id=? AND status='submitted'", (user_id,)
                        ).fetchone()[0]
                        total_sales=connection.execute(
                            "SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM orders WHERE created_by_user_id=? AND status='submitted'", (user_id,)
                        ).fetchone()[0]
                        farms_created=connection.execute(
                            "SELECT COUNT(*) FROM farms WHERE COALESCE(created_by_user_id,owner_user_id)=?", (user_id,)
                        ).fetchone()[0]
                        visits=connection.execute(
                            "SELECT COUNT(*) FROM dcr_visits WHERE visitor_user_id=?", (user_id,)
                        ).fetchone()[0]
                        current_month=date.today().strftime("%Y-%m")
                        month_reports=connection.execute(
                            "SELECT COUNT(DISTINCT report_date) FROM dcr_reports WHERE sales_rep_id=? AND substr(report_date,1,7)=?",
                            (user_id,current_month),
                        ).fetchone()[0]
                        pending_claims=connection.execute(
                            "SELECT COUNT(*) FROM monthly_expense_claims WHERE sales_rep_id=? AND status='Pending Admin Review'", (user_id,)
                        ).fetchone()[0]
                        account_status = {
                            "PENDING APPROVAL": "Pending",
                            "ACTIVE": "Active",
                            "DEACTIVATED": "Inactive",
                            "REJECTED": "Rejected",
                        }.get(rep["status"], rep["status"])
                        result.append({
                            **dict(rep),
                            "account_status": account_status,
                            "assigned_farms": assigned,
                            "farms_created": farms_created,
                            "total_visits": visits,
                            "total_orders": total_orders,
                            "total_sales": total_sales,
                            "monthly_dcr_status": f"{month_reports} day(s) recorded" if month_reports else "No DCRs this month",
                            "pending_claims": pending_claims,
                        })
                    audit(connection,admin,"REPRESENTATIVE_DIRECTORY_VIEWED","representatives")
                    connection.commit()
                    self._json_response(200,{"representatives":result})
                    return
                performance_match = re.fullmatch(
                    r"/api/admin/representatives/([^/]+)/performance", parsed.path
                )
                if performance_match:
                    admin = require_user(connection, self, ("ADMIN",))
                    representative_id = unquote(performance_match.group(1))
                    representative = connection.execute(
                        """
                        SELECT id,full_name,employee_id,email,mobile,designation,role,status,created_at
                        FROM users
                        WHERE id=? AND role IN ('SALES_REP','PENDING','REJECTED')
                        """,
                        (representative_id,),
                    ).fetchone()
                    if representative is None:
                        raise KeyError("Sales representative not found.")

                    params = parse_qs(parsed.query)

                    def date_filter(prefix: str, column: str, where: list[str], values: list[object]) -> None:
                        start_value = params.get(f"{prefix}_from", [""])[0].strip()
                        end_value = params.get(f"{prefix}_to", [""])[0].strip()
                        for label, value in (("start", start_value), ("end", end_value)):
                            if value:
                                try:
                                    if date.fromisoformat(value).isoformat() != value:
                                        raise ValueError
                                except ValueError:
                                    raise ValidationError(f"Select a valid {prefix} {label} date.") from None
                        if start_value and end_value and start_value > end_value:
                            raise ValidationError(f"The {prefix} start date must be on or before its end date.")
                        if start_value:
                            where.append(f"{column} >= ?")
                            values.append(start_value)
                        if end_value:
                            where.append(f"{column} <= ?")
                            values.append(end_value)

                    order_where = [
                        "o.created_by_user_id=?",
                        "o.status='submitted'",
                    ]
                    order_values: list[object] = [representative_id]
                    date_filter("orders", "o.order_date", order_where, order_values)
                    for key, column in (
                        ("orders_month", "CAST(substr(o.order_date,6,2) AS INTEGER)"),
                        ("orders_year", "substr(o.order_date,1,4)"),
                    ):
                        value = params.get(key, [""])[0].strip()
                        if value:
                            try:
                                parsed_value = int(value)
                                limit = 12 if key.endswith("month") else 9999
                                if not 1 <= parsed_value <= limit:
                                    raise ValueError
                            except ValueError:
                                raise ValidationError("Select a valid order month or year.") from None
                            order_where.append(f"{column}=?")
                            order_values.append(parsed_value if key.endswith("month") else f"{parsed_value:04d}")
                    order_status = params.get("order_status", [""])[0].strip()
                    if order_status:
                        order_where.append("(o.status=? OR o.workflow_status=?)")
                        order_values.extend((order_status, order_status))
                    farm_id = params.get("farm_id", [""])[0].strip()
                    if farm_id:
                        order_where.append("o.farm_id=?")
                        order_values.append(farm_id)
                    order_rows = connection.execute(
                        f"""
                        SELECT o.id FROM orders o
                        WHERE {" AND ".join(order_where)}
                        ORDER BY o.order_date DESC,o.created_at DESC
                        """,
                        order_values,
                    ).fetchall()
                    orders = [get_order(connection, row["id"]) for row in order_rows]
                    orders = [order for order in orders if order is not None]
                    order_farms = [
                        dict(row)
                        for row in connection.execute(
                            """
                            SELECT DISTINCT f.id,f.farm_name
                            FROM orders o JOIN farms f ON f.id=o.farm_id
                            WHERE o.created_by_user_id=?
                                AND o.status='submitted'
                            ORDER BY f.farm_name COLLATE NOCASE
                            """,
                            (representative_id,),
                        )
                    ]

                    dcr_where = ["r.sales_rep_id=?"]
                    dcr_values: list[object] = [representative_id]
                    date_filter("dcr", "r.report_date", dcr_where, dcr_values)
                    month_value = params.get("dcr_month", [""])[0].strip()
                    year_value = params.get("dcr_year", [""])[0].strip()
                    if month_value:
                        try:
                            month = int(month_value)
                            if not 1 <= month <= 12:
                                raise ValueError
                        except ValueError:
                            raise ValidationError("Select a valid DCR month.") from None
                        dcr_where.append("CAST(substr(r.report_date,6,2) AS INTEGER)=?")
                        dcr_values.append(month)
                    if year_value:
                        try:
                            year = int(year_value)
                            if not 1 <= year <= 9999:
                                raise ValueError
                        except ValueError:
                            raise ValidationError("Select a valid DCR year.") from None
                        dcr_where.append("substr(r.report_date,1,4)=?")
                        dcr_values.append(f"{year:04d}")
                    dcr_rows = connection.execute(
                        f"""
                        SELECT r.id,r.report_date,r.location,r.daily_allowance,r.hotel_expense,
                               r.total_travel,r.total_expense,COUNT(v.id) AS visit_count,
                               COALESCE(SUM(CAST(v.distance_km AS REAL)),0) AS distance_km,
                               (SELECT COUNT(*) FROM dcr_receipts receipt WHERE receipt.report_id=r.id) AS receipt_count,
                               (SELECT c.id FROM monthly_claim_lines line
                                JOIN monthly_expense_claims c ON c.id=line.claim_id
                                WHERE line.dcr_report_id=r.id LIMIT 1) AS claim_id,
                               (SELECT c.claim_month FROM monthly_claim_lines line
                                JOIN monthly_expense_claims c ON c.id=line.claim_id
                                WHERE line.dcr_report_id=r.id LIMIT 1) AS claim_month,
                               (SELECT c.claim_year FROM monthly_claim_lines line
                                JOIN monthly_expense_claims c ON c.id=line.claim_id
                                WHERE line.dcr_report_id=r.id LIMIT 1) AS claim_year
                        FROM dcr_reports r LEFT JOIN dcr_visits v ON v.report_id=r.id
                        WHERE {" AND ".join(dcr_where)}
                        GROUP BY r.id
                        ORDER BY r.report_date DESC,r.created_at DESC
                        """,
                        dcr_values,
                    ).fetchall()
                    dcr_reports = [dict(row) for row in dcr_rows]

                    claim_where = ["c.sales_rep_id=?"]
                    claim_values: list[object] = [representative_id]
                    for key, column, low, high in (
                        ("claim_month", "c.claim_month", 1, 12),
                        ("claim_year", "c.claim_year", 1, 9999),
                    ):
                        value = params.get(key, [""])[0].strip()
                        if value:
                            try:
                                parsed_value = int(value)
                                if not low <= parsed_value <= high:
                                    raise ValueError
                            except ValueError:
                                raise ValidationError("Select a valid claim month or year.") from None
                            claim_where.append(f"{column}=?")
                            claim_values.append(parsed_value)
                    claim_rows = connection.execute(
                        f"""
                        SELECT c.* FROM monthly_expense_claims c
                        WHERE {" AND ".join(claim_where)}
                        ORDER BY c.claim_year DESC,c.claim_month DESC,c.created_at DESC
                        """,
                        claim_values,
                    ).fetchall()
                    claims = [
                        claim
                        for claim_row in claim_rows
                        if (claim := get_expense_claim_details(connection, claim_row["id"])) is not None
                    ]

                    created_farms = [
                        dict(row)
                        for row in connection.execute(
                            """
                            SELECT id,farm_name,company_name,city,state,locality,created_at
                            FROM farms WHERE COALESCE(created_by_user_id,owner_user_id)=?
                            ORDER BY created_at DESC
                            """,
                            (representative_id,),
                        )
                    ]
                    assigned_farms = [
                        dict(row)
                        for row in connection.execute(
                            """
                            SELECT f.id,f.farm_name,f.company_name,f.city,f.state,f.locality,a.assigned_at
                            FROM farm_assignments a JOIN farms f ON f.id=a.farm_id
                            WHERE a.user_id=? ORDER BY a.assigned_at DESC
                            """,
                            (representative_id,),
                        )
                    ]
                    visits = [
                        dict(row)
                        for row in connection.execute(
                            """
                            SELECT v.id,v.report_id AS dcr_report_id,r.report_date,r.location,
                                   v.farm_id,COALESCE(f.farm_name,v.farm_name_snapshot) AS farm_name,
                                   v.products_discussed,v.distance_km,v.travel_expense,v.notes,
                                   visitor.full_name AS visitor_name
                            FROM dcr_visits v JOIN dcr_reports r ON r.id=v.report_id
                            LEFT JOIN farms f ON f.id=v.farm_id
                            LEFT JOIN users visitor ON visitor.id=v.visitor_user_id
                            WHERE v.visitor_user_id=?
                            ORDER BY r.report_date DESC,v.position
                            """,
                            (representative_id,),
                        )
                    ]
                    summary = {
                        "farms_created": len(created_farms),
                        "assigned_farms": len(assigned_farms),
                        "total_visits": len(visits),
                        "total_orders": len(orders),
                        "total_sales": str(sum(
                            (Decimal(str(order["grand_total"] or "0")) for order in orders
                             if order["status"] == "submitted"),
                            Decimal("0"),
                        )),
                        "dcr_days": len({report["report_date"] for report in dcr_reports}),
                    }
                    audit(connection,admin,"REPRESENTATIVE_PERFORMANCE_VIEWED",representative_id)
                    connection.commit()
                    self._json_response(
                        200,
                        {
                            "representative": {
                                **dict(representative),
                                "account_status": {
                                    "PENDING APPROVAL": "Pending",
                                    "ACTIVE": "Active",
                                    "DEACTIVATED": "Inactive",
                                    "REJECTED": "Rejected",
                                }.get(representative["status"], representative["status"]),
                            },
                            "summary": summary,
                            "orders": orders,
                            "order_farms": order_farms,
                            "dcr_reports": dcr_reports,
                            "claims": claims,
                            "created_farms": created_farms,
                            "assigned_farms": assigned_farms,
                            "visits": visits,
                        },
                    )
                    return
                if parsed.path == "/api/audit":
                    admin = require_user(connection, self, ("ADMIN",))
                    rows = connection.execute(
                        "SELECT a.*,u.full_name,u.role AS actor_role FROM audit_logs a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.created_at DESC LIMIT 500"
                    ).fetchall()
                    self._json_response(200,{"audit":[dict(row) for row in rows]})
                    return
                if parsed.path == "/api/admin/users":
                    admin = require_user(connection, self, ("ADMIN",))
                    rows = connection.execute(
                        "SELECT id, full_name, employee_id, email, mobile, designation, role, status, created_at FROM users ORDER BY created_at DESC"
                    ).fetchall()
                    audit(connection, admin, "USER_DIRECTORY_VIEWED", "users")
                    connection.commit()
                    self._json_response(200, {"users": [dict(row) for row in rows]})
                    return
                if parsed.path == "/api/notifications":
                    user = require_user(connection, self)
                    rows = connection.execute(
                        "SELECT id, title, message, link_type, link_id, is_read, created_at FROM notifications WHERE recipient_user_id = ? ORDER BY created_at DESC LIMIT 100",
                        (user["id"],),
                    ).fetchall()
                    self._json_response(200, {"notifications": [dict(row) for row in rows], "unread": sum(1 for row in rows if not row["is_read"])})
                    return
                if parsed.path == "/api/accounts/summary":
                    user = require_user(connection, self, ("ACCOUNTS","ADMIN"))
                    total = connection.execute("SELECT COALESCE(SUM(CAST(grand_total AS REAL)),0) FROM orders WHERE status='submitted'").fetchone()[0]
                    pending_orders = connection.execute("SELECT COUNT(*) FROM orders WHERE status='submitted' AND workflow_status IN ('Order Placed','Under Review')").fetchone()[0]
                    delivered = connection.execute("SELECT COUNT(*) FROM orders WHERE status='submitted' AND workflow_status='Delivered'").fetchone()[0]
                    pending_expenses = connection.execute("SELECT COUNT(*) FROM dcr_reports WHERE expense_review_status='Pending Review'").fetchone()[0]
                    self._json_response(200, {"summary":{"total_order_value":total,"pending_orders":pending_orders,"delivered_orders":delivered,"pending_expenses":pending_expenses}})
                    return
                if parsed.path == "/api/expenses":
                    user = require_user(connection, self)
                    if user["role"] == "SALES_REP":
                        rows = connection.execute(
                            """
                            SELECT r.*, u.full_name AS sales_rep_name, u.employee_id AS sales_rep_employee_id
                            FROM dcr_reports r LEFT JOIN users u ON u.id = r.sales_rep_id
                            WHERE r.sales_rep_id = ? ORDER BY r.report_date DESC
                            """,
                            (user["id"],),
                        ).fetchall()
                    elif user["role"] in {"ACCOUNTS", "ADMIN"}:
                        rows = connection.execute(
                            """
                            SELECT r.*, u.full_name AS sales_rep_name, u.employee_id AS sales_rep_employee_id
                            FROM dcr_reports r LEFT JOIN users u ON u.id = r.sales_rep_id
                            ORDER BY r.report_date DESC
                            """
                        ).fetchall()
                    else:
                        rows = []
                    self._json_response(200, {"expenses": [dict(row) for row in rows]})
                    return
                if parsed.path == "/api/expense-claims":
                    user = require_user(connection, self)
                    params = parse_qs(parsed.query)
                    representative_id = params.get("representative_id", [""])[0]
                    month = params.get("month", [""])[0]
                    year = params.get("year", [""])[0]
                    if user["role"] == "SALES_REP":
                        representative_id = user["id"]
                    elif user["role"] not in {"ADMIN","ACCOUNTS"}:
                        raise ValidationError("You do not have permission to view expense claims.")
                    query = "SELECT c.*, u.full_name, u.employee_id FROM monthly_expense_claims c JOIN users u ON u.id = c.sales_rep_id WHERE 1=1"
                    arguments: list[object] = []
                    if representative_id:
                        query += " AND c.sales_rep_id = ?"
                        arguments.append(representative_id)
                    if month:
                        query += " AND c.claim_month = ?"
                        arguments.append(int(month))
                    if year:
                        query += " AND c.claim_year = ?"
                        arguments.append(int(year))
                    query += " ORDER BY c.claim_year DESC, c.claim_month DESC, c.created_at DESC"
                    rows = connection.execute(query, arguments).fetchall()
                    self._json_response(200, {"claims":[dict(row) for row in rows]})
                    return
                claim_match = re.fullmatch(r"/api/expense-claims/([^/]+)", parsed.path)
                if claim_match:
                    user = require_user(connection, self)
                    claim_id = unquote(claim_match.group(1))
                    claim = get_expense_claim_details(connection, claim_id)
                    if claim is None:
                        raise KeyError("Expense claim not found.")
                    if user["role"] == "SALES_REP" and claim["sales_rep_id"] != user["id"]:
                        raise KeyError("Expense claim not found.")
                    if user["role"] not in {"ADMIN","ACCOUNTS","SALES_REP"}:
                        raise ValidationError("You do not have permission to view expense claims.")
                    self._json_response(200, {"claim":claim})
                    return
                if parsed.path == "/api/dashboard":
                    user_count = connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]
                    representative_id = None
                    if user_count:
                        user = require_user(connection, self)
                        representative_id = user["id"] if user["role"] == "SALES_REP" else None
                    self._json_response(200, get_dashboard_data(connection, representative_id))
                    return
                if parsed.path == "/api/products":
                    seed_product_catalog(connection)
                    user_count = connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]
                    if user_count:
                        user = require_user(connection, self)
                        if user["role"] not in {"ADMIN","ACCOUNTS","SALES_REP"}:
                            raise ValidationError("You do not have permission to view products.")
                    rows = connection.execute(
                        "SELECT id,name,code,description,unit_of_measure,unit_price,gst_percent,availability_status,created_at,updated_at FROM products WHERE availability_status='Available' ORDER BY name COLLATE NOCASE"
                    ).fetchall()
                    seed_order = {product["id"]: index for index, product in enumerate(PRODUCT_CATALOG)}
                    products = [dict(row) for row in rows]
                    products.sort(key=lambda product: seed_order.get(product["id"], len(seed_order)))
                    self._json_response(200, {"products":products})
                    return
                location_match = re.fullmatch(
                    r"/api/locations/(countries|states|districts|cities|localities)",
                    parsed.path,
                )
                if location_match:
                    _ensure_location_data(connection)
                    options = _location_options(
                        connection,
                        location_match.group(1),
                        parse_qs(parsed.query),
                    )
                    self._json_response(200, {"options": options})
                    return
                if parsed.path == "/api/dcr/config":
                    self._json_response(
                        200,
                        {"regions": list(DCR_REGIONS), "representative_id": DCR_REPRESENTATIVE_ID},
                    )
                    return
                if parsed.path == "/api/dcr/years":
                    representative_id = DCR_REPRESENTATIVE_ID
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self)
                        representative_id = user["id"] if user["role"] == "SALES_REP" else None
                    self._json_response(200, {"years": list_dcr_years(connection, representative_id)})
                    return
                if parsed.path == "/api/dcr":
                    params = parse_qs(parsed.query)
                    try:
                        year = int(params.get("year", [str(date.today().year)])[0])
                        month = int(params.get("month", [str(date.today().month)])[0])
                        if not 1 <= month <= 12 or not 1 <= year <= 9999:
                            raise ValueError
                    except ValueError:
                        raise ValidationError("Select a valid DCR month and year.") from None
                    representative_id = DCR_REPRESENTATIVE_ID
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self)
                        representative_id = user["id"] if user["role"] == "SALES_REP" else None
                    reports = list_dcr_reports(connection, year, month, representative_id)
                    self._json_response(200, {"reports": reports})
                    return
                if parsed.path == "/api/farms":
                    params = parse_qs(parsed.query)
                    query = params.get("q", [""])[0]
                    all_records = params.get("all", ["0"])[0] == "1"
                    farms = list_farms(connection, query, all_records=all_records)
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self)
                        if user["role"] == "SALES_REP":
                            owned_ids = {
                                row["id"]
                                for row in connection.execute(
                                    """
                                    SELECT id FROM farms
                                    WHERE owner_user_id = ?
                                    """,
                                    (user["id"],),
                                )
                            }
                            farms = [farm for farm in farms if farm["id"] in owned_ids]
                    self._json_response(200, {"farms": farms})
                    return
                match = re.fullmatch(r"/api/farms/([^/]+)(?:/(orders))?", parsed.path)
                if match:
                    farm_id, suffix = unquote(match.group(1)), match.group(2)
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self)
                        farm_owner = connection.execute("SELECT owner_user_id FROM farms WHERE id = ?", (farm_id,)).fetchone()
                        if user["role"] == "SALES_REP":
                            assigned = connection.execute(
                                "SELECT 1 FROM farm_assignments WHERE farm_id = ? AND user_id = ?",
                                (farm_id, user["id"]),
                            ).fetchone()
                            owner = farm_owner["owner_user_id"] if farm_owner else None
                            if owner != user["id"] and not assigned:
                                raise KeyError("Farm not found.")
                    if suffix == "orders":
                        if connection.execute("SELECT 1 FROM farms WHERE id = ?", (farm_id,)).fetchone() is None:
                            raise KeyError("Farm not found.")
                        self._json_response(200, {"orders": get_orders(connection, farm_id)})
                        return
                    farm = get_farm(connection, farm_id)
                    if farm is None:
                        raise KeyError("Farm not found.")
                    self._json_response(200, {"farm": farm})
                    return
                attachment_match = re.fullmatch(
                    r"/api/orders/([^/]+)/attachments/([^/]+)", parsed.path
                )
                if attachment_match:
                    order_id, attachment_id = (unquote(value) for value in attachment_match.groups())
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self)
                        order_owner = connection.execute("SELECT sales_rep_id FROM orders WHERE id = ?", (order_id,)).fetchone()
                        if user["role"] == "SALES_REP" and (not order_owner or order_owner["sales_rep_id"] != user["id"]):
                            raise KeyError("Order attachment not found.")
                    attachment = get_attachment(connection, order_id, attachment_id)
                    if attachment is None:
                        raise KeyError("Order attachment not found.")
                    self._attachment_response(attachment, parsed.query)
                    return
                dcr_receipt_match = re.fullmatch(
                    r"/api/dcr/([^/]+)/receipts/([^/]+)", parsed.path
                )
                if dcr_receipt_match:
                    report_id, receipt_id = (unquote(value) for value in dcr_receipt_match.groups())
                    report = get_dcr_report(connection, report_id)
                    if report is None:
                        raise KeyError("DCR report not found.")
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self)
                        if user["role"] == "SALES_REP" and report["sales_rep_id"] != user["id"]:
                            raise KeyError("DCR report not found.")
                    receipt = get_dcr_receipt(connection, report_id, receipt_id)
                    if receipt is None:
                        raise KeyError("DCR receipt not found.")
                    self._attachment_response(receipt, parsed.query)
                    return
                dcr_match = re.fullmatch(r"/api/dcr/([^/]+)", parsed.path)
                if dcr_match:
                    report = get_dcr_report(connection, unquote(dcr_match.group(1)))
                    if report is None:
                        raise KeyError("DCR report not found.")
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self)
                        if user["role"] == "SALES_REP" and report["sales_rep_id"] != user["id"]:
                            raise KeyError("DCR report not found.")
                    self._json_response(200, {"report": report})
                    return
                order_match = re.fullmatch(r"/api/orders/([^/]+)", parsed.path)
                if order_match:
                    order_id = unquote(order_match.group(1))
                    user_count = connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]
                    if user_count:
                        user = require_user(connection, self)
                    order = get_order(connection, order_id)
                    if order is None:
                        raise KeyError("Order not found.")
                    if user_count and user["role"] == "SALES_REP" and order.get("sales_rep_id") != user["id"]:
                        raise KeyError("Order not found.")
                    self._json_response(200, {"order": order})
                    return
                if parsed.path == "/api/orders":
                    user_count = connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]
                    if user_count:
                        user = require_user(connection, self)
                        if user["role"] == "SALES_REP":
                            rows = connection.execute(
                                "SELECT id, order_number, farm_id, sales_rep_id, order_date, products, quantity, grand_total, status, workflow_status, status_updated_at FROM orders WHERE sales_rep_id = ? ORDER BY created_at DESC LIMIT 1000",
                                (user["id"],),
                            ).fetchall()
                            result = []
                            for row in rows:
                                farm = connection.execute("SELECT farm_name FROM farms WHERE id = ?", (row["farm_id"],)).fetchone()
                                result.append({**dict(row), "farm_name": farm["farm_name"] if farm else ""})
                            self._json_response(200, {"orders": result})
                            return
                    self._json_response(200, {"orders": list_orders(connection)})
                    return
                self._json_response(404, {"error": "Route not found."})
        except (ValidationError, DuplicateFarmError, KeyError) as error:
            self._route_error(error)
        except LocationDataError as error:
            self._json_response(503, {"error": str(error)})
        except sqlite3.Error:
            self._json_response(500, {"error": "The CRM database could not be read."})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/auth/register":
            try:
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValidationError("Registration details are required.")
                full_name = clean_text(payload.get("full_name"), "Full name")
                email = clean_text(payload.get("email"), "Email").lower()
                mobile = validate_phone(payload.get("mobile"), "Mobile number")
                password = clean_text(payload.get("password"), "Password")
                confirm = clean_text(payload.get("confirm_password"), "Confirm password")
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                    raise ValidationError("Enter a valid email address.")
                if len(password) < 8:
                    raise ValidationError("Password must contain at least 8 characters.")
                if password != confirm:
                    raise ValidationError("Password and confirm password must match.")
                employee_id = clean_text(payload.get("employee_id"), "Employee ID")
                designation = clean_text(payload.get("designation"), "Designation")
                with closing(connect_database(self.database_path)) as connection:
                    if connection.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                        raise ValidationError("Email address is already registered.")
                    salt = secrets.token_hex(16)
                    user_id = str(uuid.uuid4())
                    now = datetime.now(timezone.utc).isoformat()
                    connection.execute(
                        """
                        INSERT INTO users(id, full_name, employee_id, email, mobile, designation, profile_photo,
                            password_salt, password_hash, role, status, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, 'SALES_REP', 'PENDING APPROVAL', ?, ?)
                        """,
                        (
                            user_id, full_name, employee_id, email, mobile, designation, salt,
                            hash_password(password, salt), now, now,
                        ),
                    )
                    audit(connection, None, "USER_REGISTERED", user_id)
                    connection.commit()
                self._json_response(
                    201,
                    {"message": "Your registration has been submitted successfully. Your account is awaiting Admin approval. You will be able to access the application once your account has been approved."},
                )
            except (ValidationError, sqlite3.Error) as error:
                self._route_error(error)
            return
        if path == "/api/auth/login":
            try:
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValidationError("Email and password are required.")
                email = clean_text(payload.get("email"), "Email").lower()
                password = clean_text(payload.get("password"), "Password")
                with closing(connect_database(self.database_path)) as connection:
                    row = connection.execute(
                        "SELECT * FROM users WHERE email = ?", (email,)
                    ).fetchone()
                    if row is None or not verify_password(password, row["password_salt"], row["password_hash"]):
                        raise ValidationError("Invalid email or password.")
                    if row["status"] != "ACTIVE":
                        raise ValidationError("Your account is pending approval, rejected, or deactivated.")
                    user = {
                        "id": row["id"], "full_name": row["full_name"], "employee_id": row["employee_id"],
                        "email": row["email"], "mobile": row["mobile"], "designation": row["designation"],
                        "profile_photo": row["profile_photo"], "role": row["role"], "status": row["status"],
                    }
                    token, expires_at = create_session(connection, row["id"])
                expires_cookie = datetime.fromisoformat(expires_at).strftime("%a, %d %b %Y %H:%M:%S GMT")
                self._json_response(
                    200,
                    {"user": user},
                    {"Set-Cookie": f"crm_session={token}; Path=/; HttpOnly; SameSite=Lax; Expires={expires_cookie}"},
                )
            except (ValidationError, sqlite3.Error) as error:
                self._route_error(error)
            return
        if path == "/api/auth/logout":
            cookie_header = self.headers.get("Cookie", "")
            token = ""
            for item in cookie_header.split(";"):
                name, separator, value = item.strip().partition("=")
                if separator and name == "crm_session":
                    token = value
            with closing(connect_database(self.database_path)) as connection:
                if token:
                    connection.execute("DELETE FROM sessions WHERE token_hash = ?", (hashlib.sha256(token.encode()).hexdigest(),))
                    connection.commit()
            self._json_response(200, {"ok": True}, {"Set-Cookie": "crm_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"})
            return
        if path == "/api/auth/forgot":
            try:
                payload = self._read_json()
                email = clean_text(payload.get("email"), "Email").lower()
                with closing(connect_database(self.database_path)) as connection:
                    row = connection.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
                    if row:
                        token = secrets.token_urlsafe(24)
                        expires = (datetime.now(timezone.utc).timestamp() + 60 * 30)
                        connection.execute(
                            "INSERT INTO password_resets(id, user_id, token_hash, expires_at, used_at, created_at) VALUES (?, ?, ?, ?, NULL, ?)",
                            (str(uuid.uuid4()), row["id"], hashlib.sha256(token.encode()).hexdigest(),
                             datetime.fromtimestamp(expires, timezone.utc).isoformat(), datetime.now(timezone.utc).isoformat()),
                        )
                        connection.commit()
                        reset_token = token
                    else:
                        reset_token = None
                self._json_response(200, {"message": "If the account exists, password reset instructions have been prepared.", "reset_token": reset_token})
            except (ValidationError, sqlite3.Error) as error:
                self._route_error(error)
            return
        if path == "/api/auth/reset":
            try:
                payload = self._read_json()
                token = clean_text(payload.get("token"), "Reset token")
                password = clean_text(payload.get("password"), "Password")
                confirm = clean_text(payload.get("confirm_password"), "Confirm password")
                if len(password) < 8 or password != confirm:
                    raise ValidationError("Password must contain at least 8 characters and match confirmation.")
                with closing(connect_database(self.database_path)) as connection:
                    reset = connection.execute(
                        "SELECT user_id, expires_at, used_at FROM password_resets WHERE token_hash = ?",
                        (hashlib.sha256(token.encode()).hexdigest(),),
                    ).fetchone()
                    if not reset or reset["used_at"] or datetime.fromisoformat(reset["expires_at"]) < datetime.now(timezone.utc):
                        raise ValidationError("Reset token is invalid or expired.")
                    salt = secrets.token_hex(16)
                    connection.execute("UPDATE users SET password_salt = ?, password_hash = ?, updated_at = ? WHERE id = ?",
                                       (salt, hash_password(password, salt), datetime.now(timezone.utc).isoformat(), reset["user_id"]))
                    connection.execute("UPDATE password_resets SET used_at = ? WHERE token_hash = ?",
                                       (datetime.now(timezone.utc).isoformat(), hashlib.sha256(token.encode()).hexdigest()))
                    connection.commit()
                self._json_response(200, {"message": "Password reset successfully."})
            except (ValidationError, sqlite3.Error) as error:
                self._route_error(error)
            return
        if path == "/api/admin/products":
            try:
                payload = self._read_json()
                with closing(connect_database(self.database_path)) as connection:
                    admin = require_user(connection, self, ("ADMIN",))
                    name = clean_text(payload.get("name"), "Product name")
                    code = clean_text(payload.get("code"), "Product code")
                    description = clean_text(payload.get("description"), "Description")
                    unit = clean_text(payload.get("unit_of_measure"), "Unit of measurement")
                    unit_price = payload.get("unit_price")
                    gst = payload.get("gst_percent")
                    unit_price_value = str(_decimal(unit_price, "Unit price", minimum=Decimal("0"))) if unit_price not in (None,"") else None
                    gst_value = str(_decimal(gst, "GST percentage", minimum=Decimal("0"))) if gst not in (None,"") else None
                    if gst_value is not None and Decimal(gst_value) > 100:
                        raise ValidationError("GST percentage cannot exceed 100.")
                    availability = clean_text(payload.get("availability_status"), "Availability status") or "Available"
                    if availability not in {"Available","Unavailable"}:
                        raise ValidationError("Availability status must be Available or Unavailable.")
                    if connection.execute("SELECT 1 FROM products WHERE lower(name)=lower(?)",(name,)).fetchone():
                        raise ValidationError("A product with this name already exists.")
                    product_id = str(uuid.uuid4())
                    now = datetime.now(timezone.utc).isoformat()
                    connection.execute(
                        "INSERT INTO products(id,name,code,description,unit_of_measure,unit_price,gst_percent,availability_status,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (product_id,name,code,description,unit,unit_price_value,gst_value,availability,admin["id"],now,now),
                    )
                    audit(connection,admin,"PRODUCT_CREATED",product_id,"",name)
                    connection.commit()
                self._json_response(201,{"product":{"id":product_id,"name":name,"availability_status":availability}})
            except (ValidationError,sqlite3.Error) as error:
                self._route_error(error)
            return
        if path == "/api/expense-claims":
            try:
                payload = self._read_json()
                year = int(payload.get("year", 0))
                month = int(payload.get("month", 0))
                if not 1 <= month <= 12 or year < 2000:
                    raise ValidationError("Select a valid claim month and year.")
                submitted = payload.get("submitted") is True
                with closing(connect_database(self.database_path)) as connection:
                    user = require_user(connection, self, ("SALES_REP","ADMIN","ACCOUNTS"))
                    if user["role"] != "SALES_REP":
                        raise ValidationError("Only a Sales Representative can submit an expense claim.")
                    existing = connection.execute(
                        "SELECT id, status FROM monthly_expense_claims WHERE sales_rep_id=? AND claim_year=? AND claim_month=?",
                        (user["id"], year, month),
                    ).fetchone()
                    if existing and existing["status"] not in {"Draft","Returned for Correction"}:
                        raise ValidationError("A monthly expense claim already exists for this month.")
                    start = date(year, month, 1).isoformat()
                    end = date(year + 1, 1, 1).isoformat() if month == 12 else date(year, month + 1, 1).isoformat()
                    reports = connection.execute(
                        "SELECT * FROM dcr_reports WHERE sales_rep_id=? AND report_date>=? AND report_date<? ORDER BY report_date",
                        (user["id"], start, end),
                    ).fetchall()
                    totals = {
                        "daily_allowance": sum((Decimal(row["daily_allowance"] or "0") for row in reports), Decimal("0")),
                        "hotel_expense": sum((Decimal(row["hotel_expense"] or "0") for row in reports), Decimal("0")),
                        "travel_expense": sum((Decimal(row["total_travel"] or "0") for row in reports), Decimal("0")),
                    }
                    other = Decimal("0")
                    grand = sum(totals.values(), Decimal("0")) + other
                    now = datetime.now(timezone.utc).isoformat()
                    if existing:
                        claim_id = existing["id"]
                        status = "Resubmitted" if submitted and existing["status"] == "Returned for Correction" else ("Pending Admin Review" if submitted else "Draft")
                        connection.execute(
                            "UPDATE monthly_expense_claims SET daily_allowance=?,hotel_expense=?,travel_expense=?,other_expenses=?,total_amount=?,status=?,submitted_at=?,updated_at=? WHERE id=?",
                            (str(totals["daily_allowance"]), str(totals["hotel_expense"]), str(totals["travel_expense"]), str(other), str(grand), status, now if submitted else None, now, claim_id),
                        )
                        connection.execute("DELETE FROM monthly_claim_lines WHERE claim_id=?", (claim_id,))
                    else:
                        claim_id = str(uuid.uuid4())
                        sequence = connection.execute("SELECT COUNT(*) FROM monthly_expense_claims").fetchone()[0] + 1
                        claim_number = f"CLM-{year}{month:02d}-{sequence:04d}"
                        status = "Pending Admin Review" if submitted else "Draft"
                        connection.execute(
                            """
                            INSERT INTO monthly_expense_claims(id,claim_number,sales_rep_id,claim_year,claim_month,daily_allowance,hotel_expense,travel_expense,other_expenses,total_amount,status,submitted_at,created_at,updated_at)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                            """,
                            (claim_id,claim_number,user["id"],year,month,str(totals["daily_allowance"]),str(totals["hotel_expense"]),str(totals["travel_expense"]),str(other),str(grand),status,now if submitted else None,now,now),
                        )
                    for position,row in enumerate(reports):
                        connection.execute(
                            "INSERT OR REPLACE INTO monthly_claim_lines(id,claim_id,dcr_report_id,report_date,daily_allowance,hotel_expense,travel_expense,position) VALUES(?,?,?,?,?,?,?,?)",
                            (str(uuid.uuid4()),claim_id,row["id"],row["report_date"],row["daily_allowance"],row["hotel_expense"],row["total_travel"],position),
                        )
                    if submitted:
                        audit(connection,user,"MONTHLY_EXPENSE_CLAIM_SUBMITTED",claim_id,"","Pending Admin Review")
                        for admin in connection.execute("SELECT id FROM users WHERE role='ADMIN'"):
                            connection.execute(
                                "INSERT INTO notifications(id,recipient_user_id,title,message,link_type,link_id,is_read,created_at) VALUES(?,?,?,?,?,?,0,?)",
                                (str(uuid.uuid4()),admin["id"],"Monthly expense claim submitted",f"{user['full_name']} submitted a monthly expense claim for {month}/{year}.", "expense_claim", claim_id, now),
                            )
                        connection.commit()
                    else:
                        connection.commit()
                    claim = connection.execute("SELECT * FROM monthly_expense_claims WHERE id=?", (claim_id,)).fetchone()
                self._json_response(201 if not existing else 200, {"claim":dict(claim)})
            except (ValidationError, sqlite3.Error, KeyError) as error:
                self._route_error(error)
            return
        if path == "/api/farms":
            try:
                payload = self._read_json()
                with closing(connect_database(self.database_path)) as connection:
                    owner_user_id = None
                    updated_by_user_id = None
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self, ("SALES_REP","ADMIN","ACCOUNTS"))
                        owner_user_id = user["id"] if user["role"] == "SALES_REP" else None
                        updated_by_user_id = user["id"]
                    farm = save_farm(connection, payload, owner_user_id=owner_user_id, updated_by_user_id=updated_by_user_id)
                self._json_response(201, {"farm": farm})
            except (ValidationError, DuplicateFarmError, KeyError) as error:
                self._route_error(error)
            except sqlite3.Error:
                self._json_response(500, {"error": "The CRM database could not save this farm."})
            return
        if path == "/api/orders":
            try:
                payload = self._read_json(MAX_ORDER_BODY_SIZE)
                with closing(connect_database(self.database_path)) as connection:
                    representative_id = None
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self, ("SALES_REP","ADMIN","ACCOUNTS"))
                        representative_id = user["id"] if user["role"] == "SALES_REP" else DCR_REPRESENTATIVE_ID
                    order = save_order(connection, payload, submitted=bool(payload.get("submitted", True) if isinstance(payload, dict) else True), representative_id=representative_id)
                self._json_response(201, {"order": order})
            except (ValidationError, DuplicateFarmError, KeyError) as error:
                self._route_error(error)
            except sqlite3.Error:
                self._json_response(500, {"error": "The order could not be saved."})
            return
        if path == "/api/dcr":
            try:
                payload = self._read_json(MAX_DCR_BODY_SIZE)
                with closing(connect_database(self.database_path)) as connection:
                    representative_id = None
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self, ("SALES_REP","ADMIN","ACCOUNTS"))
                        representative_id = user["id"] if user["role"] == "SALES_REP" else DCR_REPRESENTATIVE_ID
                    report = save_dcr_report(connection, payload, representative_id=representative_id)
                self._json_response(201, {"report": report})
            except (ValidationError, DuplicateDcrReportError, KeyError) as error:
                self._route_error(error)
            except sqlite3.Error:
                self._json_response(500, {"error": "The DCR report could not be saved."})
            return
        self._json_response(404, {"error": "Route not found."})

    def do_PUT(self) -> None:
        path = urlparse(self.path).path
        product_match = re.fullmatch(r"/api/admin/products/([^/]+)", path)
        if product_match:
            try:
                payload = self._read_json()
                product_id = unquote(product_match.group(1))
                with closing(connect_database(self.database_path)) as connection:
                    admin = require_user(connection, self, ("ADMIN",))
                    existing = connection.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
                    if existing is None:
                        raise KeyError("Product not found.")
                    name = clean_text(payload.get("name"), "Product name") or existing["name"]
                    code = clean_text(payload.get("code"), "Product code") if "code" in payload else existing["code"]
                    description = clean_text(payload.get("description"), "Description") if "description" in payload else existing["description"]
                    unit = clean_text(payload.get("unit_of_measure"), "Unit of measurement") if "unit_of_measure" in payload else existing["unit_of_measure"]
                    availability = clean_text(payload.get("availability_status"), "Availability status") or existing["availability_status"]
                    if availability not in {"Available","Unavailable"}:
                        raise ValidationError("Availability status must be Available or Unavailable.")
                    unit_price = payload["unit_price"] if "unit_price" in payload else existing["unit_price"]
                    gst = payload["gst_percent"] if "gst_percent" in payload else existing["gst_percent"]
                    unit_price_value = str(_decimal(unit_price, "Unit price", minimum=Decimal("0"))) if unit_price not in (None,"") else None
                    gst_value = str(_decimal(gst, "GST percentage", minimum=Decimal("0"))) if gst not in (None,"") else None
                    if gst_value is not None and Decimal(gst_value)>100:
                        raise ValidationError("GST percentage cannot exceed 100.")
                    duplicate = connection.execute("SELECT 1 FROM products WHERE lower(name)=lower(?) AND id!=?", (name,product_id)).fetchone()
                    if duplicate:
                        raise ValidationError("A product with this name already exists.")
                    now=datetime.now(timezone.utc).isoformat()
                    connection.execute(
                        "UPDATE products SET name=?,code=?,description=?,unit_of_measure=?,unit_price=?,gst_percent=?,availability_status=?,updated_at=? WHERE id=?",
                        (name,code,description,unit,unit_price_value,gst_value,availability,now,product_id),
                    )
                    audit(connection,admin,"PRODUCT_UPDATED",product_id,existing["availability_status"],availability)
                    connection.commit()
                self._json_response(200,{"ok":True})
            except (ValidationError,KeyError,sqlite3.Error) as error:
                self._route_error(error)
            return
        claim_review_match = re.fullmatch(r"/api/expense-claims/([^/]+)/review", path)
        if claim_review_match:
            try:
                payload = self._read_json()
                claim_id = unquote(claim_review_match.group(1))
                with closing(connect_database(self.database_path)) as connection:
                    admin = require_user(connection, self, ("ADMIN",))
                    claim = connection.execute("SELECT * FROM monthly_expense_claims WHERE id=?", (claim_id,)).fetchone()
                    if claim is None:
                        raise KeyError("Expense claim not found.")
                    decision = clean_text(payload.get("decision"), "Review decision")
                    allowed = {"Approved","Rejected","Returned for Correction"}
                    if decision not in allowed:
                        raise ValidationError("Choose Approved, Rejected or Returned for Correction.")
                    remarks = clean_text(payload.get("remarks"), "Remarks") if payload.get("remarks") else ""
                    if decision in {"Rejected","Returned for Correction"} and not remarks:
                        raise ValidationError("Remarks are required for rejection or return.")
                    status = "Approved" if decision == "Approved" else "Rejected" if decision == "Rejected" else "Returned for Correction"
                    now = datetime.now(timezone.utc).isoformat()
                    previous = claim["status"]
                    connection.execute(
                        "UPDATE monthly_expense_claims SET status=?,updated_at=? WHERE id=?",
                        (status,now,claim_id),
                    )
                    connection.execute(
                        "INSERT INTO monthly_claim_reviews(id,claim_id,reviewer_id,previous_status,new_status,remarks,created_at) VALUES(?,?,?,?,?,?,?)",
                        (str(uuid.uuid4()),claim_id,admin["id"],previous,status,remarks,now),
                    )
                    audit(connection,admin,"MONTHLY_EXPENSE_CLAIM_REVIEWED",claim_id,previous,status)
                    connection.execute(
                        "INSERT INTO notifications(id,recipient_user_id,title,message,link_type,link_id,is_read,created_at) VALUES(?,?,?,?,?,?,0,?)",
                        (str(uuid.uuid4()),claim["sales_rep_id"],"Monthly expense claim updated",f"Claim {claim['claim_number']} is {status}.{(' ' + remarks) if remarks else ''}","expense_claim",claim_id,now),
                    )
                    connection.commit()
                self._json_response(200, {"ok":True,"status":status,"remarks":remarks})
            except (ValidationError,KeyError,sqlite3.Error) as error:
                self._route_error(error)
            return
        assignment_match = re.fullmatch(r"/api/farms/([^/]+)/assignments", path)
        if assignment_match:
            try:
                payload = self._read_json()
                farm_id = unquote(assignment_match.group(1))
                representative_ids = payload.get("representative_ids", []) if isinstance(payload, dict) else []
                if not isinstance(representative_ids, list) or any(not isinstance(item,str) for item in representative_ids):
                    raise ValidationError("Representative assignments must be a list.")
                with closing(connect_database(self.database_path)) as connection:
                    admin = require_user(connection, self, ("ADMIN",))
                    if connection.execute("SELECT 1 FROM farms WHERE id=?", (farm_id,)).fetchone() is None:
                        raise KeyError("Farm not found.")
                    now = datetime.now(timezone.utc).isoformat()
                    previous = [row["user_id"] for row in connection.execute("SELECT user_id FROM farm_assignments WHERE farm_id=?", (farm_id,))]
                    connection.execute("DELETE FROM farm_assignments WHERE farm_id=?", (farm_id,))
                    for user_id in dict.fromkeys(representative_ids):
                        if connection.execute("SELECT 1 FROM users WHERE id=? AND role='SALES_REP'", (user_id,)).fetchone():
                            connection.execute(
                                "INSERT INTO farm_assignments(farm_id,user_id,assigned_by,assigned_at) VALUES(?,?,?,?)",
                                (farm_id,user_id,admin["id"],now),
                            )
                    audit(connection,admin,"FARM_ASSIGNMENTS_UPDATED",farm_id,",".join(previous),",".join(representative_ids))
                    connection.commit()
                self._json_response(200, {"ok":True,"representative_ids":representative_ids})
            except (ValidationError,KeyError,sqlite3.Error) as error:
                self._route_error(error)
            return
        notification_match = re.fullmatch(r"/api/notifications/([^/]+)/read", path)
        if notification_match:
            try:
                with closing(connect_database(self.database_path)) as connection:
                    user = require_user(connection, self)
                    result = connection.execute(
                        "UPDATE notifications SET is_read = 1 WHERE id = ? AND recipient_user_id = ?",
                        (unquote(notification_match.group(1)), user["id"]),
                    )
                    connection.commit()
                    if result.rowcount == 0:
                        raise KeyError("Notification not found.")
                self._json_response(200, {"ok": True})
            except (ValidationError, KeyError, sqlite3.Error) as error:
                self._route_error(error)
            return
        status_match = re.fullmatch(r"/api/orders/([^/]+)/status", path)
        if status_match:
            try:
                payload = self._read_json()
                order_id = unquote(status_match.group(1))
                with closing(connect_database(self.database_path)) as connection:
                    user = require_user(connection, self, ("ACCOUNTS", "ADMIN"))
                    order = connection.execute("SELECT id, workflow_status, sales_rep_id FROM orders WHERE id = ?", (order_id,)).fetchone()
                    if order is None:
                        raise KeyError("Order not found.")
                    new_status = clean_text(payload.get("status"), "Order status")
                    allowed = {"Order Placed","Under Review","Approved","Processing","Ready for Dispatch","Dispatched","Delivered","On Hold","Rejected","Cancelled"}
                    if new_status not in allowed:
                        raise ValidationError("Invalid order status.")
                    remarks = clean_text(payload.get("remarks"), "Remarks") if payload.get("remarks") else ""
                    if new_status in {"On Hold","Rejected","Cancelled"} and not remarks:
                        raise ValidationError("Remarks are required for this status.")
                    previous = order["workflow_status"] or "Order Placed"
                    now = datetime.now(timezone.utc).isoformat()
                    connection.execute(
                        "UPDATE orders SET workflow_status = ?, status_updated_at = ?, status_updated_by = ?, updated_at = ? WHERE id = ?",
                        (new_status, now, user["id"], now, order_id),
                    )
                    connection.execute(
                        """
                        INSERT INTO order_status_history(id, order_id, previous_status, new_status, updated_by, updated_role, remarks, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (str(uuid.uuid4()), order_id, previous, new_status, user["id"], user["role"], remarks, now),
                    )
                    title = f"Order {order_id} status updated"
                    order_number_row = connection.execute("SELECT order_number, farm_id FROM orders WHERE id = ?", (order_id,)).fetchone()
                    order_number = order_number_row["order_number"] if order_number_row else order_id
                    message = f"{order_number} is now {new_status}.{(' ' + remarks) if remarks else ''}"
                    recipients = set()
                    if order["sales_rep_id"]:
                        recipients.add(order["sales_rep_id"])
                    recipients.update(row["id"] for row in connection.execute("SELECT id FROM users WHERE role = 'ADMIN'"))
                    for recipient in recipients:
                        connection.execute(
                            "INSERT INTO notifications(id, recipient_user_id, title, message, link_type, link_id, is_read, created_at) VALUES (?, ?, ?, ?, 'order', ?, 0, ?)",
                            (str(uuid.uuid4()), recipient, "Order status updated", message, order_id, now),
                        )
                    audit(connection, user, "ORDER_STATUS_UPDATED", order_id, previous, new_status)
                    connection.commit()
                self._json_response(200, {"order_id": order_id, "status": new_status, "remarks": remarks})
            except (ValidationError, KeyError, sqlite3.Error) as error:
                self._route_error(error)
            return
        admin_user_match = re.fullmatch(r"/api/admin/users/([^/]+)/(status|role)", path)
        if admin_user_match:
            try:
                payload = self._read_json()
                user_id = unquote(admin_user_match.group(1))
                operation = admin_user_match.group(2)
                with closing(connect_database(self.database_path)) as connection:
                    admin = require_user(connection, self, ("ADMIN",))
                    target = connection.execute("SELECT id, role, status FROM users WHERE id = ?", (user_id,)).fetchone()
                    if target is None:
                        raise KeyError("User not found.")
                    if operation == "status":
                        action = clean_text(payload.get("status"), "Account status")
                        allowed_status = {"PENDING APPROVAL","ACTIVE","DEACTIVATED","REJECTED"}
                        if action not in allowed_status:
                            raise ValidationError("Invalid account status.")
                        previous = target["status"]
                        connection.execute("UPDATE users SET status = ?, updated_at = ? WHERE id = ?",
                                           (action, datetime.now(timezone.utc).isoformat(), user_id))
                        audit(connection, admin, "USER_STATUS_UPDATED", user_id, previous, action)
                    else:
                        role = clean_text(payload.get("role"), "Role")
                        if role not in {"SALES_REP","ACCOUNTS","ADMIN"}:
                            raise ValidationError("Invalid role.")
                        previous = target["role"]
                        connection.execute("UPDATE users SET role = ?, status = CASE WHEN status = 'PENDING APPROVAL' THEN 'ACTIVE' ELSE status END, updated_at = ? WHERE id = ?",
                                           (role, datetime.now(timezone.utc).isoformat(), user_id))
                        audit(connection, admin, "USER_ROLE_UPDATED", user_id, previous, role)
                    connection.commit()
                self._json_response(200, {"ok": True})
            except (ValidationError, KeyError, sqlite3.Error) as error:
                self._route_error(error)
            return
        expense_review_match = re.fullmatch(r"/api/dcr/([^/]+)/review", path)
        if expense_review_match:
            try:
                payload = self._read_json()
                report_id = unquote(expense_review_match.group(1))
                with closing(connect_database(self.database_path)) as connection:
                    reviewer = require_user(connection, self, ("ACCOUNTS", "ADMIN"))
                    decision = clean_text(payload.get("decision"), "Review decision")
                    if decision not in {"Approved","Rejected","Requires Clarification"}:
                        raise ValidationError("Invalid expense review decision.")
                    remarks = clean_text(payload.get("remarks"), "Remarks") if payload.get("remarks") else ""
                    if decision in {"Rejected","Requires Clarification"} and not remarks:
                        raise ValidationError("Remarks are required for rejection or clarification.")
                    report = connection.execute("SELECT id FROM dcr_reports WHERE id = ?", (report_id,)).fetchone()
                    if report is None:
                        raise KeyError("DCR report not found.")
                    now = datetime.now(timezone.utc).isoformat()
                    connection.execute(
                        "UPDATE dcr_reports SET expense_review_status = ?, expense_reviewed_by = ?, expense_reviewed_at = ?, expense_review_remarks = ?, updated_at = ? WHERE id = ?",
                        (decision, reviewer["id"], now, remarks, now, report_id),
                    )
                    connection.execute(
                        "INSERT INTO expense_reviews(id, report_id, reviewer_id, decision, remarks, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (str(uuid.uuid4()), report_id, reviewer["id"], decision, remarks, now),
                    )
                    audit(connection, reviewer, "EXPENSE_REVIEW_UPDATED", report_id, "", decision)
                    connection.commit()
                self._json_response(200, {"ok": True, "decision": decision, "remarks": remarks})
            except (ValidationError, KeyError, sqlite3.Error) as error:
                self._route_error(error)
            return
        order_match = re.fullmatch(r"/api/orders/([^/]+)", path)
        if order_match:
            try:
                payload = self._read_json(MAX_ORDER_BODY_SIZE)
                order_id = unquote(order_match.group(1))
                with closing(connect_database(self.database_path)) as connection:
                    representative_id = None
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self, ("SALES_REP","ADMIN","ACCOUNTS"))
                        existing = connection.execute("SELECT sales_rep_id FROM orders WHERE id = ?", (order_id,)).fetchone()
                        if user["role"] == "SALES_REP" and (existing is None or existing["sales_rep_id"] != user["id"]):
                            raise KeyError("Order not found.")
                        representative_id = user["id"] if user["role"] == "SALES_REP" else DCR_REPRESENTATIVE_ID
                    order = save_order(connection, payload, order_id=order_id, submitted=bool(payload.get("submitted", True) if isinstance(payload, dict) else True), representative_id=representative_id)
                self._json_response(200, {"order": order})
            except (ValidationError, DuplicateFarmError, KeyError) as error:
                self._route_error(error)
            except sqlite3.Error:
                self._json_response(500, {"error": "The order could not be updated."})
            return
        dcr_match = re.fullmatch(r"/api/dcr/([^/]+)", path)
        if dcr_match:
            try:
                payload = self._read_json(MAX_DCR_BODY_SIZE)
                with closing(connect_database(self.database_path)) as connection:
                    representative_id = None
                    if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                        user = require_user(connection, self, ("SALES_REP","ADMIN","ACCOUNTS"))
                        representative_id = user["id"] if user["role"] == "SALES_REP" else DCR_REPRESENTATIVE_ID
                    report = save_dcr_report(
                        connection,
                        payload,
                        report_id=unquote(dcr_match.group(1)),
                        representative_id=representative_id,
                    )
                self._json_response(200, {"report": report})
            except (ValidationError, DuplicateDcrReportError, KeyError) as error:
                self._route_error(error)
            except sqlite3.Error:
                self._json_response(500, {"error": "The DCR report could not be updated."})
            return
        match = re.fullmatch(r"/api/farms/([^/]+)", path)
        if not match:
            self._json_response(404, {"error": "Route not found."})
            return
        try:
            payload = self._read_json()
            with closing(connect_database(self.database_path)) as connection:
                owner_user_id = None
                updated_by_user_id = None
                if connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
                    user = require_user(connection, self, ("SALES_REP","ADMIN","ACCOUNTS"))
                    updated_by_user_id = user["id"]
                    existing = connection.execute("SELECT owner_user_id FROM farms WHERE id = ?", (unquote(match.group(1)),)).fetchone()
                    if user["role"] == "SALES_REP" and existing and existing["owner_user_id"] != user["id"]:
                        raise KeyError("Farm not found.")
                    owner_user_id = user["id"] if user["role"] == "SALES_REP" else None
                farm = save_farm(
                    connection,
                    payload,
                    farm_id=unquote(match.group(1)),
                    owner_user_id=owner_user_id,
                    updated_by_user_id=updated_by_user_id,
                )
            self._json_response(200, {"farm": farm})
        except (ValidationError, DuplicateFarmError, KeyError) as error:
            self._route_error(error)
        except sqlite3.Error:
            self._json_response(500, {"error": "The CRM database could not update this farm."})

    def _serve_static(self, filename: str, content_type: str) -> None:
        path = STATIC_DIR / filename
        try:
            body = path.read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    database_path = Path(os.environ.get("CRM_DB_PATH", DEFAULT_DB_PATH))
    initialize_database(database_path)
    with closing(connect_database(database_path)) as connection:
        if connection.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None:
            admin_email = os.environ.get("CRM_ADMIN_EMAIL", "admin@allygrin.local").strip().lower()
            admin_password = os.environ.get("CRM_ADMIN_PASSWORD", "ChangeMe@12345")
            admin_mobile = os.environ.get("CRM_ADMIN_MOBILE", "9999999999")
            salt = secrets.token_hex(16)
            connection.execute(
                """
                INSERT INTO users(id, full_name, employee_id, email, mobile, designation, profile_photo,
                    password_salt, password_hash, role, status, created_at, updated_at)
                VALUES (?, ?, '', ?, ?, 'Administrator', '', ?, ?, 'ADMIN', 'ACTIVE', ?, ?)
                """,
                (
                    str(uuid.uuid4()), os.environ.get("CRM_ADMIN_NAME", "Allygrin Administrator"),
                    admin_email, admin_mobile, salt, hash_password(admin_password, salt),
                    datetime.now(timezone.utc).isoformat(), datetime.now(timezone.utc).isoformat(),
                ),
            )
            connection.commit()
            print(f"Seeded initial Admin account: {admin_email}")
            if not os.environ.get("CRM_ADMIN_PASSWORD"):
                print("Using temporary Admin password ChangeMe@12345. Set CRM_ADMIN_PASSWORD and restart.")
    CrmRequestHandler.database_path = database_path
    host = os.environ.get("CRM_HOST", "127.0.0.1")
    port = int(os.environ.get("CRM_PORT", "8000"))
    server = ThreadingHTTPServer((host, port), CrmRequestHandler)
    print(f"Allygrin Pharma CRM running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping CRM server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
