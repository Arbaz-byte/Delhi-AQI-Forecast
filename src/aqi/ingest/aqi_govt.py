
import os
import json
import requests

from dotenv import load_dotenv
from datetime import datetime


RESOURCE_ID = "3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69"

BASE_URL = (
    f"https://api.data.gov.in/resource/{RESOURCE_ID}"
)

STATION_NAME = "Ashok Vihar, Delhi - DPCC"

ASHOK_VIHAR_LAT = 28.695
ASHOK_VIHAR_LON = 77.181

TARGET_POLLUTANTS = {"PM2.5", "PM10"}


def fetch_station_data():

    load_dotenv()

    api_key = os.getenv("DATA_GOV_API_KEY")

    if not api_key:
        raise RuntimeError("DATA_GOV_API_KEY missing from .env")

    params = {
        "api-key": api_key,
        "format": "json",
        "limit": 100,
        "filters[station]": STATION_NAME,
    }

    print("Connecting to CPCB data.gov.in...", flush=True)
    print(f"Station: {STATION_NAME}", flush=True)

    # Disable automatic environment proxy configuration.
    with requests.Session() as session:

        session.trust_env = False

        try:
            response = session.get(
                BASE_URL,
                params=params,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "Delhi-AQI-Forecast/1.0",
                },
                timeout=(15, 30),
            )

            print(
                f"HTTP Status: {response.status_code}",
                flush=True,
            )

            if response.status_code == 403:
                print("403 RESPONSE:")
                print(response.text[:2000])
                return []

            response.raise_for_status()
            payload = response.json()

        except requests.exceptions.RequestException as exc:
            raise RuntimeError(
                f"API request failed: {type(exc).__name__}: {exc}"
            ) from exc

    if payload.get("status") != "ok":
        raise RuntimeError(
            f"API returned an error: {payload}"
        )

    records = payload.get("records", [])

    print(f"Records received: {len(records)}", flush=True)

    # Keep only Ashok Vihar PM2.5 and PM10.
    filtered_records = []

    for record in records:

        station = record.get("station", "").strip()
        pollutant = record.get("pollutant_id", "").strip()

        if (
            station.casefold() == STATION_NAME.casefold()
            and pollutant in TARGET_POLLUTANTS
        ):
            filtered_records.append(record)

    if not filtered_records:
        raise LookupError(
            "No PM2.5 or PM10 records found. "
            "Check station name and API filters."
        )

    # Select latest reading for each pollutant.
    latest = {}

    for record in filtered_records:

        pollutant = record["pollutant_id"]

        timestamp = datetime.strptime(
            record["last_update"],
            "%d-%m-%Y %H:%M:%S",
        )

        if (
            pollutant not in latest
            or timestamp > latest[pollutant]["_timestamp"]
        ):
            latest[pollutant] = {
                **record,
                "_timestamp": timestamp,
            }

    return [
        {
            key: value
            for key, value in record.items()
            if key != "_timestamp"
        }
        for record in latest.values()
    ]


def main():

    try:

        records = fetch_station_data()

        print("\nSUCCESS: Latest CPCB readings")
        print("=" * 45)

        for record in records:

            print(f"\nPollutant: {record['pollutant_id']}")
            print(f"Average: {record.get('avg_value')}")
            print(f"Minimum: {record.get('min_value')}")
            print(f"Maximum: {record.get('max_value')}")
            print(f"Updated: {record.get('last_update')}")
            print(f"Latitude: {record.get('latitude')}")
            print(f"Longitude: {record.get('longitude')}")

        with open(
            "ashok_vihar_latest.json",
            "w",
            encoding="utf-8",
        ) as file:
            json.dump(records, file, indent=4)

        print("\nSaved to ashok_vihar_latest.json")

    except (RuntimeError, LookupError, ValueError) as exc:
        print(f"\nERROR: {exc}")


if __name__ == "__main__":
    main()
