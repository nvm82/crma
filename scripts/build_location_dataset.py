#!/usr/bin/env python3
"""Build the bundled GeoNames location index used by CRM address selectors."""

from __future__ import annotations

import gzip
import io
import json
import re
import urllib.request
import zipfile
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "static" / "data" / "locations.json.gz"
GEONAMES_DUMP = "https://download.geonames.org/export/dump/"
GEONAMES_POSTAL = "https://download.geonames.org/export/zip/"
INDIA_STATE_LABELS = {
    "Andaman and Nicobar": "Andaman and Nicobar Islands",
}


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "AllygrinCRM/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def lines_from_zip(payload: bytes, filename: str):
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        member = next(name for name in archive.namelist() if name.endswith(filename))
        with archive.open(member) as binary:
            with io.TextIOWrapper(binary, encoding="utf-8") as text:
                yield from text


def add_unique(index: dict[tuple[str, ...], dict[str, str]], **row: str) -> None:
    key = tuple(row.values())
    index.setdefault(key, row)


def build() -> dict[str, object]:
    countries: dict[str, dict[str, str]] = {}
    for line in download(f"{GEONAMES_DUMP}countryInfo.txt").decode("utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) > 4 and fields[0] and fields[4]:
            countries[fields[0]] = {"code": fields[0], "name": fields[4]}

    states: dict[tuple[str, ...], dict[str, str]] = {}
    for line in download(f"{GEONAMES_DUMP}admin1CodesASCII.txt").decode("utf-8").splitlines():
        fields = line.split("\t")
        if len(fields) < 2:
            continue
        country_code, separator, admin_code = fields[0].partition(".")
        if separator and country_code in countries and fields[1]:
            add_unique(
                states,
                code=fields[0],
                country_code=country_code,
                name=fields[1],
            )

    districts: dict[tuple[str, ...], dict[str, str]] = {}
    for line in download(f"{GEONAMES_DUMP}admin2Codes.txt").decode("utf-8").splitlines():
        fields = line.split("\t")
        if len(fields) < 2:
            continue
        parts = fields[0].split(".", 2)
        if len(parts) == 3 and parts[0] in countries and fields[1]:
            add_unique(
                districts,
                code=fields[0],
                country_code=parts[0],
                state_code=f"{parts[0]}.{parts[1]}",
                name=fields[1],
            )

    cities: dict[tuple[str, ...], dict[str, str]] = {}
    for line in lines_from_zip(download(f"{GEONAMES_DUMP}cities500.zip"), "cities500.txt"):
        fields = line.rstrip("\n").split("\t")
        if len(fields) < 12 or fields[6] != "P" or fields[8] not in countries or not fields[1]:
            continue
        country_code = fields[8]
        state_code = f"{country_code}.{fields[10]}" if fields[10] else ""
        district_code = f"{state_code}.{fields[11]}" if state_code and fields[11] else ""
        add_unique(
            cities,
            country_code=country_code,
            state_code=state_code,
            district_code=district_code,
            name=fields[1],
        )

    for row in states.values():
        if row["country_code"] == "IN":
            row["name"] = INDIA_STATE_LABELS.get(row["name"], row["name"])
    state_by_code = {row["code"]: row for row in states.values()}
    postal_districts: dict[tuple[str, str], dict[str, str]] = {}
    india_cities: dict[tuple[str, ...], dict[str, str]] = {}
    localities: dict[tuple[str, ...], dict[str, str]] = {}
    for line in lines_from_zip(download(f"{GEONAMES_POSTAL}IN.zip"), "IN.txt"):
        fields = line.rstrip("\n").split("\t")
        if len(fields) < 9:
            continue
        _, postal_code, place_name, state_name, state_admin_code, district_name, district_admin_code, locality_name, _ = fields[:9]
        if not re.fullmatch(r"[0-9]{6}", postal_code) or not state_name or not place_name:
            continue
        state_code = f"IN.{state_admin_code}" if state_admin_code else ""
        state_name = INDIA_STATE_LABELS.get(state_name, state_name)
        if state_code and state_code not in state_by_code:
            state_row = {"code": state_code, "country_code": "IN", "name": state_name}
            add_unique(states, **state_row)
            state_by_code[state_code] = state_row
        if not state_code:
            continue
        if district_name:
            district_code = f"{state_code}.{district_admin_code}" if district_admin_code else f"{state_code}.{district_name.casefold()}"
            add_unique(
                postal_districts,
                code=district_code,
                country_code="IN",
                state_code=state_code,
                name=district_name,
            )
        else:
            district_code = ""
        add_unique(
            india_cities,
            country_code="IN",
            state_code=state_code,
            district_code=district_code,
            name=place_name,
        )
        add_unique(
            localities,
            country_code="IN",
            state_code=state_code,
            district_code=district_code,
            city_name=place_name,
            name=locality_name or place_name,
            pin_code=postal_code,
        )

    cities.update(india_cities)
    districts.update(postal_districts)
    return {
        "attribution": "GeoNames",
        "license": "CC BY 4.0",
        "generated_on": date.today().isoformat(),
        "countries": sorted(countries.values(), key=lambda row: row["name"].casefold()),
        "states": sorted(states.values(), key=lambda row: (row["country_code"], row["name"].casefold())),
        "districts": sorted(districts.values(), key=lambda row: (row["country_code"], row["state_code"], row["name"].casefold())),
        "cities": sorted(cities.values(), key=lambda row: (row["country_code"], row["state_code"], row["district_code"], row["name"].casefold())),
        "localities": sorted(localities.values(), key=lambda row: (row["state_code"], row["district_code"], row["city_name"].casefold(), row["name"].casefold(), row["pin_code"])),
    }


if __name__ == "__main__":
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    dataset = build()
    with gzip.open(OUTPUT, "wt", encoding="utf-8", compresslevel=9) as output_file:
        output_file.write(json.dumps({
            "type": "meta",
            "row": {
                "attribution": dataset["attribution"],
                "license": dataset["license"],
                "generated_on": dataset["generated_on"],
            },
        }, ensure_ascii=False, separators=(",", ":")) + "\n")
        for kind in ("countries", "states", "districts", "cities", "localities"):
            for row in dataset[kind]:
                output_file.write(json.dumps(
                    {"type": kind, "row": row},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ) + "\n")
    print(f"Wrote {OUTPUT} ({OUTPUT.stat().st_size:,} bytes)")
