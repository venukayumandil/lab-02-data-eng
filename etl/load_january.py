"""Load the two official January 2024 lab inputs into a fresh database."""
from pathlib import Path
import csv
import os
import argparse
import time

import polars as pl
import psycopg
import requests
from dotenv import load_dotenv
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
TRIPS = ROOT / 'data/raw/yellow_taxi/yellow_tripdata_2024-01.parquet'
ZONES = ROOT / 'data/raw/reference/taxi_zone_lookup.csv'
TRIP_URL = 'https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2024-01.parquet'
ZONE_URL = 'https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv'
MAPPING = {
    'VendorID': 'vendor_id',
    'tpep_pickup_datetime': 'pickup_datetime',
    'tpep_dropoff_datetime': 'dropoff_datetime',
    'passenger_count': 'passenger_count',
    'trip_distance': 'trip_distance',
    'PULocationID': 'pickup_location_id',
    'DOLocationID': 'dropoff_location_id',
    'payment_type': 'payment_type',
    'fare_amount': 'fare_amount',
    'tip_amount': 'tip_amount',
    'total_amount': 'total_amount',
}


def download(url, path):
    if path.is_file() and path.stat().st_size:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.part')
    try:
        with requests.get(url, stream=True, timeout=(10, 120)) as response:
            response.raise_for_status()
            with temporary.open('wb') as output:
                for chunk in response.iter_content(1024 * 1024):
                    output.write(chunk)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def transform(frame):
    frame = frame.select(list(MAPPING)).rename(MAPPING)
    return frame.with_columns(
        pl.col('vendor_id', 'passenger_count', 'pickup_location_id',
               'dropoff_location_id', 'payment_type').cast(pl.Int32),
        pl.col('pickup_datetime', 'dropoff_datetime').cast(pl.Datetime('us')),
        pl.col('trip_distance', 'fare_amount', 'tip_amount',
               'total_amount').cast(pl.Float64),
    ).filter(
        pl.col('pickup_datetime').is_not_null()
        & pl.col('dropoff_datetime').is_not_null()
        & (pl.col('dropoff_datetime') >= pl.col('pickup_datetime'))
        & (pl.col('trip_distance').is_null() | (pl.col('trip_distance') >= 0))
    )


def connect():
    load_dotenv(ROOT / '.env')
    return psycopg.connect(
        host=os.environ['DB_HOST'], port=os.environ['DB_PORT'],
        dbname=os.environ['DB_NAME'], user=os.environ['DB_USER'],
        password=os.environ['DB_PASSWORD'], connect_timeout=10,
    )


def counts(cur):
    cur.execute('SELECT count(*) FROM raw.yellow_taxi_trips')
    trips = cur.fetchone()[0]
    cur.execute('SELECT count(*) FROM raw.taxi_zones')
    zones = cur.fetchone()[0]
    return trips, zones


def load(trips_path, zones_path):
    started = time.monotonic()
    source = pl.read_parquet(trips_path, columns=list(MAPPING))
    cleaned = transform(source)
    if cleaned.height == 0:
        raise ValueError('No accepted trip records')
    with zones_path.open(newline='', encoding='utf-8-sig') as handle:
        zone_rows = [(int(r['LocationID']), r['Borough'] or None,
                      r['Zone'] or None, r['service_zone'] or None)
                     for r in csv.DictReader(handle)]
    if not zone_rows or len({r[0] for r in zone_rows}) != len(zone_rows):
        raise ValueError('Zone lookup empty or contains duplicate IDs')
    with connect() as conn, conn.cursor() as cur:
        cur.execute((ROOT / 'sql/init.sql').read_text(encoding='utf-8'))
        if counts(cur) != (0, 0):
            raise RuntimeError('Raw tables already contain rows. Reuse the existing lab load or create a new dedicated database.')
        with cur.copy('COPY raw.taxi_zones (location_id, borough, zone, service_zone) FROM STDIN') as copy:
            for row in zone_rows:
                copy.write_row(row)
        statement = sql.SQL('COPY raw.yellow_taxi_trips ({}) FROM STDIN WITH (FORMAT CSV)').format(
            sql.SQL(', ').join(map(sql.Identifier, cleaned.columns)))
        with cur.copy(statement) as copy:
            for chunk in cleaned.iter_slices(n_rows=50000):
                copy.write(chunk.write_csv(include_header=False, null_value=''))
        actual = counts(cur)
        if actual != (cleaned.height, len(zone_rows)):
            raise RuntimeError(f'Unexpected loaded counts: {actual}')
    print(f'Source trips: {source.height:,}')
    print(f'Accepted/loaded trips: {cleaned.height:,}')
    print(f'Filtered trips: {source.height-cleaned.height:,}')
    print(f'Loaded zones: {len(zone_rows):,}')
    print(f'Elapsed seconds: {time.monotonic()-started:.1f}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true', help='Check loaded raw tables only')
    args = parser.parse_args()
    if args.check:
        with connect() as conn, conn.cursor() as cur:
            print('Trips, zones:', counts(cur))
    else:
        load(download(TRIP_URL, TRIPS), download(ZONE_URL, ZONES))
