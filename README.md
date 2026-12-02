# NYC Taxi | Dimensional modeling starter

Lecture 03 / Lab 02. Source: NYC Taxi and Limousine Commission, January 2024 Yellow Taxi trips and taxi zone lookup.

- `etl/`: working ingestion implementation for a fresh lab database.
- `sql/`: database schema.
- `dbt/`: source definitions, model skeletons and acceptance tests. SQL model TODOs are intentionally incomplete.
- `data/`: local downloaded inputs, excluded from Git.

Use Python 3.11 or 3.12, uv and a running local PostgreSQL server. Copy `.env.example` to `.env` and set local credentials. Create a dedicated database before running the loader. From the repository root:

```
uv sync --project etl
uv sync --project dbt
uv run --project etl python etl/load_january.py
uv run --project dbt --env-file .env dbt debug --project-dir dbt --profiles-dir dbt
uv run --project dbt --env-file .env dbt parse --project-dir dbt --profiles-dir dbt
```

The loader refuses to append to nonempty source tables; reuse a successful load. Do not run `dbt build` until the five model TODOs have been implemented. The LMS handout is distributed separately. Do not commit secrets or downloaded files.
