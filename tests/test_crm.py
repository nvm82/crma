import base64
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import uuid
from datetime import date, datetime
from http.server import HTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from crm_server import CrmRequestHandler, create_session, get_database_path, initialize_database


def sample_farm(name="Riverbend Poultry Farm"):
    return {
        "farm_name": name,
        "company_name": "Riverbend Farms",
        "farm_address": {
            "site_number": "Plot 8",
            "street": "Market Road",
            "locality": "North District",
            "city": "Pune",
            "state": "Maharashtra",
            "pin_code": "411001",
        },
        "in_charges": [
            {
                "full_name": "Asha Patel",
                "role": "Owner",
                "phone_numbers": ["9876543210", "9876543211"],
            },
            {
                "full_name": "Ravi Shah",
                "role": "Manager",
                "phone_numbers": ["9876543212"],
            },
        ],
        "categories": {"Broiler": 12000, "Layer": 5000},
        "billing_addresses": [
            {
                "label": "Farm Office",
                "same_as_farm": True,
                "contacts": [
                    {
                        "full_name": "Billing Contact",
                        "phone_numbers": ["9876543213", "9876543214"],
                    }
                ],
            }
        ],
        "delivery_addresses": [
            {
                "label": "Warehouse",
                "same_as_farm": False,
                "site_number": "Unit 3",
                "street": "Industrial Road",
                "locality": "West Area",
                "city": "Pune",
                "state": "Maharashtra",
                "pin_code": "411002",
                "contacts": [
                    {"full_name": "Delivery Contact", "phone_numbers": ["9876543215"]}
                ],
            }
        ],
    }


class CrmApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = f"{self.temp_dir.name}/crm.sqlite3"
        initialize_database(self.database_path)
        handler = type(
            "TestCrmRequestHandler",
            (CrmRequestHandler,),
            {"database_path": self.database_path},
        )
        self.server = HTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp_dir.cleanup()

    def request(self, method, path, payload=None, headers=None):
        body = json.dumps(payload).encode() if payload is not None else None
        request_headers = {"Content-Type": "application/json"}
        request_headers.update(headers or {})
        request = Request(
            f"{self.base_url}{path}",
            data=body,
            method=method,
            headers=request_headers,
        )
        try:
            response = urlopen(request)
        except HTTPError as error:
            response = error
        return response.code, json.loads(response.read())

    def create_authenticated_user(self, role, name):
        user_id = str(uuid.uuid4())
        now = datetime.now().astimezone().isoformat()
        connection = sqlite3.connect(self.database_path)
        try:
            connection.execute(
                """
                INSERT INTO users(
                    id,full_name,employee_id,email,mobile,designation,profile_photo,
                    password_salt,password_hash,role,status,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    user_id,name,f"EMP-{role}-{name}",f"{user_id}@example.test",
                    "9876543210","Sales Representative","",
                    "test-salt","test-hash",role,"ACTIVE",now,now,
                ),
            )
            token, _ = create_session(connection, user_id)
        finally:
            connection.close()
        return user_id, {"Cookie": f"crm_session={token}"}

    def test_homepage_serves_crm_interface(self):
        with urlopen(self.base_url) as response:
            self.assertEqual(response.status, 200)
            page = response.read()
            self.assertIn(b'id="dashboard-page"', page)
            self.assertIn(b'data-page="home"', page)
            self.assertIn(b'id="dashboard-sales-chart"', page)
            self.assertIn(b"CRM", page)
            self.assertIn(b"data-page=\"dcr\"", page)
            self.assertIn(b"id=\"dcr-form\"", page)
            self.assertIn(b"id=\"dcr-monthly-rows\"", page)

    def test_database_path_uses_render_disk_or_explicit_configuration(self):
        with patch.dict(os.environ, {"RENDER": "true"}, clear=True):
            self.assertEqual(get_database_path(), Path("/var/data/crm.sqlite3"))
        with patch.dict(
            os.environ,
            {"RENDER": "true", "CRM_DB_PATH": "/var/data/custom.sqlite3"},
            clear=True,
        ):
            self.assertEqual(get_database_path(), Path("/var/data/custom.sqlite3"))

    def test_sales_rep_registration_is_persisted_and_duplicate_email_is_rejected(self):
        payload = {
            "full_name": "Persistent Representative",
            "employee_id": "EMP-2001",
            "email": "persistent@example.test",
            "mobile": "9876543210",
            "designation": "Sales Representative",
            "password": "safe-test-password",
            "confirm_password": "safe-test-password",
        }
        status, response = self.request("POST", "/api/auth/register", payload)
        self.assertEqual(status, 201, response)
        self.assertIn("awaiting Admin approval", response["message"])

        with sqlite3.connect(self.database_path) as connection:
            saved_user = connection.execute(
                "SELECT full_name, employee_id, email, role, status FROM users WHERE email = ?",
                (payload["email"],),
            ).fetchone()
        self.assertEqual(
            saved_user,
            (
                "Persistent Representative",
                "EMP-2001",
                "persistent@example.test",
                "SALES_REP",
                "PENDING APPROVAL",
            ),
        )

        status, duplicate = self.request("POST", "/api/auth/register", payload)
        self.assertEqual(status, 400)
        self.assertIn("already registered", duplicate["error"])

    def test_create_search_profile_update_and_orders(self):
        status, created = self.request("POST", "/api/farms", sample_farm())
        self.assertEqual(status, 201)
        farm_id = created["farm"]["id"]
        self.assertEqual(len(created["farm"]["in_charges"]), 2)
        self.assertEqual(created["farm"]["in_charges"][0]["phone_numbers"], ["9876543210", "9876543211"])
        self.assertEqual(created["farm"]["categories"], {"Broiler": 12000, "Layer": 5000})
        self.assertEqual(created["farm"]["billing_addresses"][0]["city"], "Pune")
        self.assertEqual(created["farm"]["delivery_addresses"][0]["pin_code"], "411002")

        status, search = self.request("GET", "/api/farms?q=riverbend")
        self.assertEqual(status, 200)
        self.assertEqual([farm["id"] for farm in search["farms"]], [farm_id])
        self.assertEqual(search["farms"][0]["primary_contact"], "Asha Patel")
        status, profile = self.request("GET", f"/api/farms/{farm_id}")
        self.assertEqual(status, 200)
        self.assertEqual(profile["farm"]["id"], farm_id)
        self.assertEqual(profile["farm"]["farm_address"]["street"], "Market Road")
        self.assertEqual(profile["farm"]["in_charges"][1]["role"], "Manager")
        self.assertEqual(profile["farm"]["billing_addresses"][0]["contacts"][0]["phone_numbers"], ["9876543213", "9876543214"])
        self.assertEqual(profile["farm"]["delivery_addresses"][0]["label"], "Warehouse")
        status, history = self.request("GET", f"/api/farms/{farm_id}/orders")
        self.assertEqual(status, 200)
        self.assertEqual(history["orders"], [])

        changed = sample_farm()
        changed["farm_name"] = "Riverbend Poultry Farm Updated"
        changed["farm_address"]["city"] = "Mumbai"
        status, updated = self.request("PUT", f"/api/farms/{farm_id}", changed)
        self.assertEqual(status, 200)
        self.assertEqual(updated["farm"]["id"], farm_id)
        self.assertEqual(updated["farm"]["farm_name"], "Riverbend Poultry Farm Updated")
        self.assertEqual(updated["farm"]["billing_addresses"][0]["city"], "Mumbai")

        connection = sqlite3.connect(self.database_path)
        connection.execute(
            """
            INSERT INTO orders(id, farm_id, order_date, products, quantity, total_price)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (str(uuid.uuid4()), farm_id, "2026-11-15", "Feed A, Feed B", 10, "1250.00"),
        )
        connection.commit()
        connection.close()
        status, history = self.request("GET", f"/api/farms/{farm_id}/orders")
        self.assertEqual(status, 200)
        self.assertEqual(history["orders"][0]["products"], "Feed A, Feed B")

    def test_profiles_return_the_selected_farms_saved_details(self):
        first_status, first = self.request("POST", "/api/farms", sample_farm("First Ridge Farm"))
        self.assertEqual(first_status, 201)
        second_data = sample_farm("Second Ridge Farm")
        second_data["company_name"] = "Second Ridge Ltd"
        second_data["farm_address"]["city"] = "Nashik"
        second_data["in_charges"][0]["full_name"] = "Meera Rao"
        second_data["in_charges"][0]["phone_numbers"] = ["9876543216"]
        second_data["in_charges"][1]["phone_numbers"] = ["9876543217"]
        second_status, second = self.request("POST", "/api/farms", second_data)
        self.assertEqual(second_status, 201)

        first_profile = self.request("GET", f"/api/farms/{first['farm']['id']}")[1]["farm"]
        second_profile = self.request("GET", f"/api/farms/{second['farm']['id']}")[1]["farm"]
        self.assertEqual(first_profile["farm_name"], "First Ridge Farm")
        self.assertEqual(first_profile["farm_address"]["city"], "Pune")
        self.assertEqual(second_profile["farm_name"], "Second Ridge Farm")
        self.assertEqual(second_profile["farm_address"]["city"], "Nashik")
        self.assertEqual(second_profile["in_charges"][0]["full_name"], "Meera Rao")

    def test_admin_representative_performance_is_filtered_by_actual_user(self):
        representative_id, representative_cookie = self.create_authenticated_user(
            "SALES_REP", "Rita Representative"
        )
        other_id, _ = self.create_authenticated_user("SALES_REP", "Omar Representative")
        _, admin_cookie = self.create_authenticated_user("ADMIN", "Asha Admin")
        today = date.today()

        status, created_farm = self.request(
            "POST",
            "/api/farms",
            sample_farm("Rita's Performance Farm"),
            representative_cookie,
        )
        self.assertEqual(status, 201)
        farm_id = created_farm["farm"]["id"]
        status, created_order = self.request(
            "POST",
            "/api/orders",
            {
                "submitted": True,
                "farm_id": farm_id,
                "order_date": today.isoformat(),
                "billing_address": {"label": "Billing"},
                "delivery_address": {"label": "Delivery"},
                "items": [
                    {"product_id": "callon", "unit_price": "125", "quantity": 2, "gst_percent": 5}
                ],
            },
            representative_cookie,
        )
        self.assertEqual(status, 201)

        status, config = self.request("GET", "/api/dcr/config")
        self.assertEqual(status, 200)
        report_payload = {
            "report_date": today.isoformat(),
            "location": config["regions"][0],
            "daily_allowance": "100",
            "hotel_expense": "50",
            "visits": [{
                "farm_id": farm_id,
                "distance_km": "12.5",
                "travel_expense": "26.75",
                "products_discussed": "Callon",
                "notes": "Follow-up visit",
            }],
            "receipts": [{
                "filename": "visit-receipt.png",
                "content_type": "image/png",
                "content_base64": base64.b64encode(b"visit receipt").decode("ascii"),
            }],
        }
        status, created_report = self.request(
            "POST", "/api/dcr", report_payload, representative_cookie
        )
        self.assertEqual(status, 201)
        status, expense_list = self.request("GET", "/api/expenses", headers=admin_cookie)
        self.assertEqual(status, 200)
        expense = next(
            item for item in expense_list["expenses"]
            if item["id"] == created_report["report"]["id"]
        )
        self.assertEqual(expense["sales_rep_name"], "Rita Representative")
        self.assertEqual(expense["sales_rep_employee_id"], f"EMP-SALES_REP-Rita Representative")
        status, dcr_detail = self.request(
            "GET",
            f"/api/dcr/{created_report['report']['id']}",
            headers=admin_cookie,
        )
        self.assertEqual(status, 200)
        self.assertEqual(dcr_detail["report"]["sales_rep_name"], "Rita Representative")
        status, created_claim = self.request(
            "POST",
            "/api/expense-claims",
            {"month": today.month, "year": today.year, "submitted": True},
            representative_cookie,
        )
        self.assertEqual(status, 201)

        query = (
            f"?orders_month={today.month}&orders_year={today.year}"
            f"&dcr_month={today.month}&dcr_year={today.year}"
            f"&claim_month={today.month}&claim_year={today.year}"
        )
        status, performance = self.request(
            "GET",
            f"/api/admin/representatives/{representative_id}/performance{query}",
            headers=admin_cookie,
        )
        self.assertEqual(status, 200)
        self.assertEqual(performance["representative"]["id"], representative_id)
        self.assertEqual(performance["summary"]["farms_created"], 1)
        self.assertEqual(performance["summary"]["total_visits"], 1)
        self.assertEqual(len(performance["orders"]), 1)
        self.assertEqual(performance["orders"][0]["id"], created_order["order"]["id"])
        self.assertEqual(performance["orders"][0]["creator_name"], "Rita Representative")
        self.assertEqual(len(performance["dcr_reports"]), 1)
        self.assertEqual(performance["dcr_reports"][0]["visit_count"], 1)
        self.assertEqual(len(performance["claims"]), 1)
        self.assertEqual(performance["claims"][0]["id"], created_claim["claim"]["id"])
        self.assertEqual(performance["claims"][0]["lines"][0]["receipts"][0]["filename"], "visit-receipt.png")
        self.assertEqual(performance["order_farms"][0]["id"], farm_id)

        range_query = (
            f"?orders_from={today.isoformat()}&orders_to={today.isoformat()}"
            f"&farm_id={farm_id}&order_status=Order%20Placed"
            f"&dcr_from={today.isoformat()}&dcr_to={today.isoformat()}"
        )
        status, filtered = self.request(
            "GET",
            f"/api/admin/representatives/{representative_id}/performance{range_query}",
            headers=admin_cookie,
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(filtered["orders"]), 1)
        self.assertEqual(len(filtered["dcr_reports"]), 1)

        status, _ = self.request(
            "GET",
            f"/api/admin/representatives/{representative_id}/performance?orders_from={today.isoformat()}&orders_to=2000-01-01",
            headers=admin_cookie,
        )
        self.assertEqual(status, 400)

        status, other_performance = self.request(
            "GET",
            f"/api/admin/representatives/{other_id}/performance",
            headers=admin_cookie,
        )
        self.assertEqual(status, 200)
        self.assertEqual(other_performance["orders"], [])
        self.assertEqual(other_performance["dcr_reports"], [])
        self.assertEqual(other_performance["visits"], [])

        status, representatives = self.request(
            "GET", "/api/admin/representatives", headers=admin_cookie
        )
        self.assertEqual(status, 200)
        rita = next(item for item in representatives["representatives"] if item["id"] == representative_id)
        self.assertEqual(rita["account_status"], "Active")
        self.assertEqual(rita["farms_created"], 1)
        self.assertEqual(rita["total_visits"], 1)

        status, _ = self.request(
            "GET",
            f"/api/admin/representatives/{representative_id}/performance",
            headers=representative_cookie,
        )
        self.assertEqual(status, 400)

    def test_sales_rep_order_list_includes_authenticated_creator(self):
        representative_id, representative_cookie = self.create_authenticated_user(
            "SALES_REP", "Rita Representative"
        )
        other_id, _ = self.create_authenticated_user("SALES_REP", "Other Representative")
        status, created_farm = self.request(
            "POST",
            "/api/farms",
            sample_farm("Rita's Order Farm"),
            headers=representative_cookie,
        )
        self.assertEqual(status, 201)

        status, created_order = self.request(
            "POST",
            "/api/orders",
            {
                "submitted": True,
                "farm_id": created_farm["farm"]["id"],
                "order_date": date.today().isoformat(),
                "created_by_user_id": other_id,
                "billing_address": {"label": "Billing"},
                "delivery_address": {"label": "Delivery"},
                "items": [
                    {
                        "product_id": "ramp-up",
                        "unit_price": "100",
                        "quantity": 2,
                        "gst_percent": 5,
                    }
                ],
            },
            headers=representative_cookie,
        )
        self.assertEqual(status, 201)
        self.assertEqual(
            created_order["order"]["created_by_user_id"], representative_id
        )

        status, order_list = self.request(
            "GET", "/api/orders", headers=representative_cookie
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(order_list["orders"]), 1)
        listed_order = order_list["orders"][0]
        self.assertEqual(listed_order["id"], created_order["order"]["id"])
        self.assertEqual(listed_order["creator_name"], "Rita Representative")
        self.assertEqual(listed_order["creator_employee_id"], "EMP-SALES_REP-Rita Representative")

        status, other_orders = self.request(
            "GET",
            "/api/orders",
            headers=self.create_authenticated_user(
                "SALES_REP", "Unrelated Representative"
            )[1],
        )
        self.assertEqual(status, 200)
        self.assertEqual(other_orders["orders"], [])

    def test_duplicate_farm_cannot_be_saved_even_with_confirmation_flag(self):
        self.assertEqual(self.request("POST", "/api/farms", sample_farm())[0], 201)
        duplicate_payload = sample_farm()
        duplicate_payload["confirm_duplicate"] = True
        status, duplicate = self.request("POST", "/api/farms", duplicate_payload)
        self.assertEqual(status, 409)
        self.assertIn("already exists", duplicate["error"])
        self.assertEqual(len(duplicate["duplicates"]), 1)
        status, farms = self.request("GET", "/api/farms?all=1")
        self.assertEqual(status, 200)
        self.assertEqual(len(farms["farms"]), 1)

    def test_duplicate_phone_detection_ignores_formatting(self):
        self.assertEqual(self.request("POST", "/api/farms", sample_farm())[0], 201)
        other_farm = sample_farm("Hilltop Poultry Farm")
        other_farm["company_name"] = "Hilltop Farms"
        other_farm["farm_address"]["city"] = "Nashik"
        other_farm["farm_address"]["locality"] = "South District"
        other_farm["in_charges"][0]["phone_numbers"] = ["9876543210"]
        status, response = self.request("POST", "/api/farms", other_farm)
        self.assertEqual(status, 409)
        self.assertEqual(response["duplicates"][0]["farm_name"], "Riverbend Poultry Farm")

    def test_invalid_phone_and_pin_are_rejected(self):
        for invalid_value in ("123456789", "12345678901", "+911234567890", "12345 6789"):
            with self.subTest(phone=invalid_value):
                invalid_phone = sample_farm()
                invalid_phone["in_charges"][0]["phone_numbers"] = [invalid_value]
                status, response = self.request("POST", "/api/farms", invalid_phone)
                self.assertEqual(status, 400)
                self.assertIn("10 digits", response["error"])

        invalid_pin = sample_farm()
        invalid_pin["farm_address"]["pin_code"] = "1234"
        status, response = self.request("POST", "/api/farms", invalid_pin)
        self.assertEqual(status, 400)
        self.assertIn("PIN code", response["error"])

    def test_expanded_addresses_persist_and_same_as_farm_copies_all_fields(self):
        farm = sample_farm("Expanded Address Farm")
        farm["farm_address"] = {
            "address_line_1": "Building 4",
            "address_line_2": "Market Road",
            "landmark": "Near the river",
            "country": "India",
            "state": "Maharashtra",
            "district": "Pune",
            "city": "Pune",
            "locality": "Shivajinagar",
            "pin_code": "411005",
        }
        farm["billing_addresses"] = [
            {"label": "Farm Billing", "same_as_farm": True, "contacts": []}
        ]
        farm["delivery_addresses"] = [
            {
                "label": "Warehouse",
                "same_as_farm": False,
                "address_line_1": "Warehouse 8",
                "country": "India",
                "state": "Maharashtra",
                "district": "Pune",
                "city": "Pune",
                "locality": "Hadapsar",
                "pin_code": "411028",
                "contacts": [],
            }
        ]

        status, response = self.request("POST", "/api/farms", farm)

        self.assertEqual(status, 201)
        saved = response["farm"]
        self.assertEqual(saved["farm_address"]["address_line_1"], "Building 4")
        self.assertEqual(saved["farm_address"]["address_line_2"], "Market Road")
        self.assertEqual(saved["farm_address"]["country"], "India")
        self.assertEqual(saved["farm_address"]["district"], "Pune")
        self.assertEqual(saved["billing_addresses"][0]["landmark"], "Near the river")
        self.assertEqual(saved["delivery_addresses"][0]["address_line_1"], "Warehouse 8")
        self.assertEqual(saved["delivery_addresses"][0]["district"], "Pune")

    def test_delivery_address_tracks_selected_billing_address(self):
        farm = sample_farm("Linked Address Farm")
        farm["farm_address"].update({
            "address_line_1": "Farm Road",
            "country": "India",
            "district": "Pune",
        })
        farm["billing_addresses"] = [
            {
                "label": "Office",
                "address_line_1": "Office Road",
                "country": "India",
                "state": "Maharashtra",
                "district": "Pune",
                "city": "Pune",
                "locality": "Camp",
                "pin_code": "411001",
            },
            {
                "label": "Accounts",
                "address_line_1": "Accounts Street",
                "address_line_2": "Floor 2",
                "landmark": "Near station",
                "country": "India",
                "state": "Maharashtra",
                "district": "Pune",
                "city": "Pune",
                "locality": "Shivajinagar",
                "pin_code": "411005",
            },
        ]
        farm["delivery_addresses"] = [
            {
                "label": "Delivery",
                "same_as_billing": True,
                "billing_address_position": 1,
                "contacts": [],
            }
        ]

        status, created = self.request("POST", "/api/farms", farm)

        self.assertEqual(status, 201)
        profile = created["farm"]
        delivery = profile["delivery_addresses"][0]
        self.assertEqual(delivery["address_line_1"], "Accounts Street")
        self.assertEqual(delivery["address_line_2"], "Floor 2")
        self.assertEqual(delivery["landmark"], "Near station")
        self.assertEqual(delivery["pin_code"], "411005")
        self.assertTrue(delivery["same_as_billing"])
        self.assertEqual(delivery["billing_address_position"], 1)

        updated_payload = {
            "farm_name": profile["farm_name"],
            "company_name": profile["company_name"],
            "farm_address": profile["farm_address"],
            "in_charges": profile["in_charges"],
            "categories": profile["categories"],
            "billing_addresses": profile["billing_addresses"],
            "delivery_addresses": profile["delivery_addresses"],
        }
        updated_payload["billing_addresses"][1]["address_line_1"] = "Updated Accounts Street"
        status, updated = self.request(
            "PUT",
            f"/api/farms/{profile['id']}",
            updated_payload,
        )

        self.assertEqual(status, 200)
        self.assertEqual(
            updated["farm"]["delivery_addresses"][0]["address_line_1"],
            "Updated Accounts Street",
        )
        self.assertEqual(len(updated["farm"]["billing_addresses"]), 2)

    def test_legacy_mobile_number_is_preserved_when_unchanged(self):
        status, created = self.request(
            "POST", "/api/farms", sample_farm("Legacy Mobile Farm")
        )
        self.assertEqual(status, 201)
        farm_id = created["farm"]["id"]
        connection = sqlite3.connect(self.database_path)
        try:
            contact_id = connection.execute(
                "SELECT id FROM in_charges WHERE farm_id = ? ORDER BY position LIMIT 1",
                (farm_id,),
            ).fetchone()[0]
            connection.execute(
                "UPDATE in_charge_phones SET phone = '+91 98765 43210' WHERE contact_id = ?",
                (contact_id,),
            )
            connection.commit()
        finally:
            connection.close()

        status, profile = self.request("GET", f"/api/farms/{farm_id}")
        self.assertEqual(status, 200)
        self.assertEqual(
            profile["farm"]["in_charges"][0]["phone_numbers"][0],
            "+91 98765 43210",
        )
        updated_payload = sample_farm("Legacy Mobile Farm")
        updated_payload["in_charges"][0]["phone_numbers"][0] = "+91 98765 43210"

        status, updated = self.request(
            "PUT", f"/api/farms/{farm_id}", updated_payload
        )

        self.assertEqual(status, 200)
        self.assertEqual(
            updated["farm"]["in_charges"][0]["phone_numbers"][0],
            "+91 98765 43210",
        )

    def test_pin_validation_depends_on_country(self):
        farm = sample_farm("International Address Farm")
        farm["farm_address"].update({"country": "United States", "pin_code": "12345"})

        status, response = self.request("POST", "/api/farms", farm)

        self.assertEqual(status, 201)
        self.assertEqual(response["farm"]["farm_address"]["pin_code"], "12345")

    def test_location_options_are_filtered_by_selected_parents(self):
        status, countries = self.request("GET", "/api/locations/countries")
        self.assertEqual(status, 200)
        self.assertIn({"code": "IN", "name": "India"}, countries["options"])

        status, states = self.request("GET", "/api/locations/states?country=IN")
        self.assertEqual(status, 200)
        self.assertEqual(len(states["options"]), 36)
        self.assertIn(
            "Andaman and Nicobar Islands",
            [item["name"] for item in states["options"]],
        )
        maharashtra = next(item for item in states["options"] if item["name"] == "Maharashtra")

        status, districts = self.request(
            "GET",
            f"/api/locations/districts?country=IN&state={maharashtra['code']}",
        )
        self.assertEqual(status, 200)
        self.assertTrue(districts["options"])
        district = districts["options"][0]
        self.assertTrue(district["code"].startswith(f"{maharashtra['code']}."))

        status, cities = self.request(
            "GET",
            f"/api/locations/cities?country=IN&state={maharashtra['code']}&district={district['code']}",
        )
        self.assertEqual(status, 200)
        self.assertTrue(cities["options"])
        status, localities = self.request(
            "GET",
            "/api/locations/localities"
            f"?country=IN&state={maharashtra['code']}&district={district['code']}"
            f"&city={cities['options'][0]['name']}",
        )
        self.assertEqual(status, 200)
        self.assertTrue(localities["options"])
        self.assertTrue(all(len(item["pin_code"]) == 6 for item in localities["options"]))

    def test_dashboard_aggregates_submitted_sales_and_representative_dcr(self):
        today = date.today()
        if today.month == 1:
            previous_month = date(today.year - 1, 12, 15)
        else:
            previous_month = date(today.year, today.month - 1, 15)
        with patch("crm_server.DCR_REPRESENTATIVE_ID", "rep-one"):
            status, created = self.request(
                "POST", "/api/farms", sample_farm("Dashboard Ridge Farm")
            )
            self.assertEqual(status, 201)
            farm_id = created["farm"]["id"]
            status, empty_dashboard = self.request("GET", "/api/dashboard")
            self.assertEqual(status, 200)
            self.assertEqual(empty_dashboard["sales"]["current_month"], "0.00")
            self.assertIsNone(empty_dashboard["sales"]["percent_change"])
            self.assertEqual(len(empty_dashboard["sales"]["quarter"]), 3)

            def submit_order(order_date, price, submitted=True):
                return self.request(
                    "POST",
                    "/api/orders",
                    {
                        "submitted": submitted,
                        "farm_id": farm_id,
                        "order_date": order_date,
                        "billing_address": {"label": "Billing"},
                        "delivery_address": {"label": "Delivery"},
                        "items": [
                            {
                                "product_id": "callon",
                                "unit_price": price,
                                "quantity": 1,
                                "gst_percent": 0,
                            }
                        ],
                    },
                )

            status, current_order = submit_order(today.isoformat(), 200)
            self.assertEqual(status, 201)
            status, second_current_order = submit_order(today.isoformat(), 50)
            self.assertEqual(status, 201)
            status, previous_order = submit_order(previous_month.isoformat(), 100)
            self.assertEqual(status, 201)
            status, _ = submit_order(today.isoformat(), 500, submitted=False)
            self.assertEqual(status, 201)

            with patch("crm_server.DCR_REPRESENTATIVE_ID", "rep-two"):
                status, _ = submit_order(today.isoformat(), 900)
                self.assertEqual(status, 201)

            status, before_dcr = self.request("GET", "/api/dashboard")
            self.assertEqual(status, 200)
            self.assertEqual(before_dcr["dcr"]["status"], "pending")

            status, config = self.request("GET", "/api/dcr/config")
            self.assertEqual(status, 200)
            status, report = self.request(
                "POST",
                "/api/dcr",
                {
                    "report_date": today.isoformat(),
                    "location": config["regions"][0],
                    "visits": [],
                },
            )
            self.assertEqual(status, 201)

            status, dashboard = self.request("GET", "/api/dashboard")

        self.assertEqual(status, 200)
        self.assertEqual(dashboard["representative_id"], "rep-one")
        self.assertEqual(dashboard["dcr"]["status"], "completed")
        self.assertEqual(dashboard["dcr"]["report_id"], report["report"]["id"])
        self.assertEqual(dashboard["sales"]["current_month"], "250.00")
        self.assertEqual(dashboard["sales"]["previous_month"], "100.00")
        self.assertEqual(dashboard["sales"]["percent_change"], "150.00")
        this_month = next(
            month for month in dashboard["sales"]["quarter"]
            if month["month"] == today.strftime("%Y-%m")
        )
        self.assertEqual(this_month["amount"], "250.00")
        self.assertEqual(len(dashboard["recent_orders"]), 3)
        self.assertEqual(
            {order["id"] for order in dashboard["recent_orders"]},
            {
                current_order["order"]["id"],
                second_current_order["order"]["id"],
                previous_order["order"]["id"],
            },
        )
        self.assertTrue(
            all(order["status"] == "submitted" for order in dashboard["recent_orders"])
        )

    def test_old_address_schema_is_migrated_without_losing_address_values(self):
        legacy_path = f"{self.temp_dir.name}/legacy.sqlite3"
        with sqlite3.connect(legacy_path) as connection:
            connection.executescript(
                """
                CREATE TABLE farms (
                    id TEXT PRIMARY KEY, farm_name TEXT NOT NULL, company_name TEXT NOT NULL,
                    site_number TEXT NOT NULL, street TEXT NOT NULL, locality TEXT NOT NULL,
                    city TEXT NOT NULL, state TEXT NOT NULL, pin_code TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE addresses (
                    id TEXT PRIMARY KEY, farm_id TEXT NOT NULL, address_type TEXT NOT NULL,
                    label TEXT NOT NULL, same_as_farm INTEGER NOT NULL, site_number TEXT NOT NULL,
                    street TEXT NOT NULL, locality TEXT NOT NULL, city TEXT NOT NULL,
                    state TEXT NOT NULL, pin_code TEXT NOT NULL, position INTEGER NOT NULL
                );
                CREATE TABLE orders (
                    id TEXT PRIMARY KEY, farm_id TEXT, order_date TEXT NOT NULL,
                    products TEXT NOT NULL, quantity REAL NOT NULL, total_price TEXT NOT NULL
                );
                INSERT INTO farms VALUES (
                    'legacy-farm', 'Legacy Farm', '', 'Plot 3', 'Old Road',
                    'Central', 'Pune', 'Maharashtra', '411001', '2020-01-01', '2020-01-01'
                );
                INSERT INTO addresses VALUES (
                    'legacy-address', 'legacy-farm', 'billing', 'Office', 0,
                    'Suite 2', 'Market Road', 'Central', 'Pune', 'Maharashtra',
                    '411002', 0
                );
                INSERT INTO orders VALUES (
                    'legacy-order', 'legacy-farm', '2020-02-01', 'Feed', 3, '125.00'
                );
                """
            )

        initialize_database(legacy_path)
        with sqlite3.connect(legacy_path) as connection:
            farm = connection.execute(
                "SELECT address_line_1, address_line_2, country FROM farms WHERE id = 'legacy-farm'"
            ).fetchone()
            address = connection.execute(
                """
                SELECT address_line_1, address_line_2, country
                FROM addresses WHERE id = 'legacy-address'
                """
            ).fetchone()
            order = connection.execute(
                """
                SELECT status, grand_total, sales_rep_id
                FROM orders WHERE id = 'legacy-order'
                """
            ).fetchone()

        self.assertEqual(farm, ("Old Road", "Plot 3", "India"))
        self.assertEqual(address, ("Market Road", "Suite 2", "India"))
        self.assertEqual(order, ("submitted", "125.00", None))

    def test_product_catalog_and_order_submit_flow(self):
        status, created = self.request("POST", "/api/farms", sample_farm("Order Ridge Farm"))
        self.assertEqual(status, 201)
        farm_id = created["farm"]["id"]

        connection = sqlite3.connect(self.database_path)
        try:
            connection.execute("DELETE FROM products WHERE id = 'sabotage'")
            connection.commit()
        finally:
            connection.close()
        status, products = self.request("GET", "/api/products")
        self.assertEqual(status, 200)
        self.assertEqual(
            [product["name"] for product in products["products"]],
            ["Ramp up", "Sabotage", "Azcotil", "Immup", "Callon"],
        )
        self.assertTrue(all(product["unit_price"] is None for product in products["products"]))
        self.assertTrue(all(product["gst_percent"] is None for product in products["products"]))
        with urlopen(f"{self.base_url}/static/app.js") as response:
            app_js = response.read().decode()
        self.assertIn('placeholder="Select Product"', app_js)
        self.assertIn('className = "product-dropdown-menu"', app_js)
        self.assertIn("document.body.append(productMenu)", app_js)
        self.assertIn("product.name.toLocaleLowerCase().includes(normalizedQuery)", app_js)
        self.assertIn("getProductByName", app_js)
        self.assertIn('event.target.closest("tr[data-open-farm]")', app_js)
        self.assertIn("openProfile(row.dataset.openFarm)", app_js)
        self.assertIn('row.dataset.openOrder = order.id', app_js)
        self.assertIn('event.target.closest("tr[data-open-order]")', app_js)
        self.assertIn("openOrderDetails(row.dataset.openOrder)", app_js)

        payload = {
            "submitted": True,
            "farm_id": farm_id,
            "order_date": "2026-11-10",
            "preferred_transport": "Road",
            "expected_delivery_date": "2026-11-15",
            "billing_address": {
                "label": "Billing Office",
                "same_as_farm": False,
                "site_number": "14",
                "street": "Station Road",
                "locality": "Downtown",
                "city": "Pune",
                "state": "Maharashtra",
                "pin_code": "411111",
                "contacts": [
                    {"full_name": "Billing Lead", "phone_numbers": ["9876543220"]}
                ],
                "save_to_farm": False,
            },
            "delivery_address": {
                "label": "Warehouse",
                "same_as_farm": False,
                "site_number": "2",
                "street": "Industrial Road",
                "locality": "Bhosari",
                "city": "Pune",
                "state": "Maharashtra",
                "pin_code": "411026",
                "contacts": [
                    {"full_name": "Delivery Lead", "phone_numbers": ["9876543221"]}
                ],
                "save_to_farm": False,
            },
            "items": [
                {"product_id": "ramp-up", "unit_price": "1250", "quantity": "10", "gst_percent": "5"},
                {"product_id": "immup", "unit_price": "680", "quantity": 2, "gst_percent": 5},
            ],
            "discount_amount": "50",
            "attachments": [{
                "filename": "purchase-order.png",
                "content_type": "image/png",
                "content_base64": base64.b64encode(b"PO test bytes").decode("ascii"),
            }],
        }
        no_price = {**payload, "items": [{"product_id": "ramp-up", "quantity": 1, "gst_percent": 5}]}
        status, response = self.request("POST", "/api/orders", no_price)
        self.assertEqual(status, 400)
        self.assertIn("unit price", response["error"])

        obsolete_product = {
            **payload,
            "items": [{"product_id": "poultry-feed-starter", "unit_price": 1, "quantity": 1, "gst_percent": 5}],
        }
        status, response = self.request("POST", "/api/orders", obsolete_product)
        self.assertEqual(status, 400)
        self.assertIn("product catalog", response["error"])

        status, order = self.request("POST", "/api/orders", payload)
        self.assertEqual(status, 201)
        self.assertTrue(order["order"]["order_number"].startswith("ORD-"))
        self.assertEqual(order["order"]["status"], "submitted")
        self.assertEqual(
            [item["product_name"] for item in order["order"]["items"]],
            ["Ramp up", "Immup"],
        )
        self.assertEqual(order["order"]["billing_address"]["contacts"][0]["full_name"], "Billing Lead")
        self.assertEqual(order["order"]["delivery_address"]["contacts"][0]["phone_numbers"], ["9876543221"])
        self.assertEqual(order["order"]["billing_address"]["address_line_1"], "Station Road")
        self.assertEqual(order["order"]["delivery_address"]["country"], "India")
        self.assertEqual(order["order"]["grand_total"], "14503.00")
        attachment = order["order"]["attachments"][0]
        with urlopen(
            f"{self.base_url}/api/orders/{order['order']['id']}/attachments/{attachment['id']}?download=1"
        ) as response:
            self.assertEqual(response.read(), b"PO test bytes")
            self.assertIn("attachment", response.headers["Content-Disposition"])

        status, stored_order = self.request("GET", f"/api/orders/{order['order']['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(stored_order["order"]["farm_name"], "Order Ridge Farm")
        self.assertEqual(stored_order["order"]["items"][0]["gst_percent"], "5")
        changed_farm = sample_farm("Order Ridge Farm")
        changed_farm["farm_address"].update(
            {"street": "Updated CRM Street", "city": "Mumbai"}
        )
        status, _ = self.request("PUT", f"/api/farms/{farm_id}", changed_farm)
        self.assertEqual(status, 200)
        status, stored_order = self.request("GET", f"/api/orders/{order['order']['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(
            stored_order["order"]["billing_address"]["address_line_1"],
            "Station Road",
        )
        status, rejected_edit = self.request(
            "PUT",
            f"/api/orders/{order['order']['id']}",
            {**payload, "submitted": False},
        )
        self.assertEqual(status, 400)
        self.assertIn("cannot be edited", rejected_edit["error"])

        draft_payload = {
            "submitted": False,
            "farm_id": farm_id,
            "order_date": "2026-11-15",
            "items": [{"product_id": "callon", "unit_price": "10", "quantity": 1, "gst_percent": 0}],
            "attachments": [],
        }
        status, draft = self.request("POST", "/api/orders", draft_payload)
        self.assertEqual(status, 201)
        edited_payload = {**draft_payload, "notes": "Updated draft"}
        status, edited_draft = self.request(
            "PUT",
            f"/api/orders/{draft['order']['id']}",
            edited_payload,
        )
        self.assertEqual(status, 200)
        self.assertEqual(edited_draft["order"]["id"], draft["order"]["id"])
        self.assertEqual(edited_draft["order"]["order_number"], draft["order"]["order_number"])
        self.assertEqual(edited_draft["order"]["notes"], "Updated draft")

        status, history = self.request("GET", f"/api/farms/{farm_id}/orders")
        self.assertEqual(status, 200)
        self.assertEqual(len(history["orders"]), 2)
        submitted_history = next(item for item in history["orders"] if item["id"] == order["order"]["id"])
        self.assertEqual(submitted_history["order_number"], order["order"]["order_number"])
        self.assertEqual(submitted_history["status"], "submitted")

        status, all_farms = self.request("GET", "/api/farms?all=1")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(all_farms["farms"]), 1)

    def test_dcr_save_duplicate_monthly_detail_and_receipt_flow(self):
        status, created_farm = self.request("POST", "/api/farms", sample_farm("DCR Ridge Farm"))
        self.assertEqual(status, 201)
        farm_id = created_farm["farm"]["id"]
        config_status, config = self.request("GET", "/api/dcr/config")
        self.assertEqual(config_status, 200)
        location = config["regions"][0] if config["regions"] else ""
        report_payload = {
            "report_date": "2026-03-11",
            "location": location,
            "daily_allowance": "100",
            "hotel_expense": "50",
            "visits": [
                {
                    "farm_id": farm_id,
                    "distance_km": "12.5",
                    "travel_expense": "26.75",
                    "products_discussed": "Ramp up",
                    "notes": "Discussed next month's requirement.",
                },
                {"farm_id": "", "distance_km": "", "travel_expense": "", "products_discussed": "", "notes": ""},
            ],
            "receipts": [{
                "filename": "hotel-receipt.png",
                "content_type": "image/png",
                "content_base64": base64.b64encode(b"receipt image").decode("ascii"),
            }],
        }
        status, created = self.request("POST", "/api/dcr", report_payload)
        self.assertEqual(status, 201)
        report = created["report"]
        self.assertEqual(report["total_travel"], "26.75")
        self.assertEqual(report["total_expense"], "176.75")
        self.assertEqual(report["visits"][0]["farm_name"], "DCR Ridge Farm")
        self.assertEqual(len(report["receipts"]), 1)

        status, duplicate = self.request("POST", "/api/dcr", report_payload)
        self.assertEqual(status, 409)
        self.assertEqual(duplicate["duplicate_id"], report["id"])

        status, monthly = self.request("GET", "/api/dcr?year=2026&month=3")
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in monthly["reports"]], [report["id"]])
        self.assertEqual(monthly["reports"][0]["total_expense"], "176.75")
        self.assertEqual(self.request("GET", "/api/dcr?year=9999&month=12")[0], 200)

        status, details = self.request("GET", f"/api/dcr/{report['id']}")
        self.assertEqual(status, 200)
        receipt = details["report"]["receipts"][0]
        with urlopen(
            f"{self.base_url}/api/dcr/{report['id']}/receipts/{receipt['id']}?download=1"
        ) as response:
            self.assertEqual(response.read(), b"receipt image")
            self.assertIn("attachment", response.headers["Content-Disposition"])

        updated_payload = {
            **report_payload,
            "report_date": "2026-03-12",
            "hotel_expense": "75",
            "keep_receipt_ids": [],
            "receipts": [],
        }
        status, updated = self.request("PUT", f"/api/dcr/{report['id']}", updated_payload)
        self.assertEqual(status, 200)
        self.assertEqual(updated["report"]["id"], report["id"])
        self.assertEqual(updated["report"]["total_expense"], "201.75")
        self.assertEqual(updated["report"]["receipts"], [])

        status, unsupported = self.request(
            "POST",
            "/api/dcr",
            {
                **report_payload,
                "report_date": "2026-03-13",
                "receipts": [{
                    "filename": "receipt.exe",
                    "content_type": "application/octet-stream",
                    "content_base64": base64.b64encode(b"unsafe").decode("ascii"),
                }],
            },
        )
        self.assertEqual(status, 400)
        self.assertIn("JPG, PNG, or PDF", unsupported["error"])

    def test_dcr_config_lists_india_states_and_union_territories(self):
        status, config = self.request("GET", "/api/dcr/config")
        self.assertEqual(status, 200)
        regions = config["regions"]
        self.assertEqual(len(regions), 36)
        self.assertEqual(len(set(regions)), 36)
        self.assertIn("Maharashtra", regions)
        self.assertIn("West Bengal", regions)
        self.assertIn("Delhi", regions)
        self.assertIn("Ladakh", regions)

    def test_existing_unconfigured_dcr_locations_remain_editable(self):
        legacy_payload = {
            "report_date": "2026-03-20",
            "location": "",
            "daily_allowance": "25",
            "hotel_expense": "0",
            "visits": [],
            "receipts": [],
        }
        with patch("crm_server.DCR_REGIONS", ()):
            status, created = self.request("POST", "/api/dcr", legacy_payload)
            self.assertEqual(status, 201)
        status, updated = self.request(
            "PUT",
            f"/api/dcr/{created['report']['id']}",
            {**legacy_payload, "daily_allowance": "30"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["report"]["daily_allowance"], "30.00")


if __name__ == "__main__":
    unittest.main()
