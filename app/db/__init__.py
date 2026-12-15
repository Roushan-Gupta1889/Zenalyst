"""Database code: plain SQL through psycopg 3.

Safety rule for names that come from school files: source column names are only ever sent as
bound parameters (`row_data ->> %s`). Identifiers in SQL are built only from our own values
(job IDs we generate, and `meaning`, which is a fixed list) and always go through sql.Identifier.
Every function that touches tenant data takes the tenant and filters by it.
"""
