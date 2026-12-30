import os
import psycopg2
from dotenv import load_dotenv


CHECKS = [
    (
        "DQ01", "Completeness", "BLOCKING",
        "No NULL customer_id in mart.dim_customers",
        "SELECT count(*) FROM mart.dim_customers WHERE customer_id IS NULL",
    ),
    (
        "DQ02", "Uniqueness", "BLOCKING",
        "No duplicate order_id in mart.fct_orders",
        """
        SELECT coalesce(sum(cnt - 1), 0)
        FROM (SELECT count(*) AS cnt FROM mart.fct_orders GROUP BY order_id HAVING count(*) > 1) t
        """,
    ),
    (
        "DQ03", "Referential", "BLOCKING",
        "All mart.fct_orders customer_id exist in mart.dim_customers",
        """
        SELECT count(*)
        FROM mart.fct_orders o
        LEFT JOIN mart.dim_customers c ON o.customer_id = c.customer_id
        WHERE c.customer_id IS NULL
        """,
    ),
    (
        "DQ04", "Consistency", "BLOCKING",
        "Non-cancelled orders satisfy net_revenue = gross - discount - refund (tolerance 0.05)",
        """
        SELECT count(*)
        FROM raw.orders
        WHERE order_status <> 'cancelled'
          AND abs(net_revenue - (gross_amount - discount_amount - refund_amount)) > 0.05
        """,
    ),
    (
        "DQ05", "Validity", "BLOCKING",
        "No negative gross, discount, or refund amounts in raw.orders",
        """
        SELECT count(*)
        FROM raw.orders
        WHERE gross_amount < 0 OR discount_amount < 0 OR refund_amount < 0
        """,
    ),
    (
        "DQ06", "Privacy", "BLOCKING",
        "SHA-256 email hashes in mart.dim_customers are 64 hex chars",
        """
        SELECT count(*)
        FROM mart.dim_customers
        WHERE email_sha256 !~ '^[0-9a-f]{64}$'
        """,
    ),
    (
        "DQ07", "Stitching", "WARNING",
        "At least some anonymous web events stitched to known customers",
        """
        SELECT CASE WHEN count(*) FILTER (WHERE is_stitched_event) > 0 THEN 0 ELSE 1 END
        FROM mart.fct_web_events_stitched
        """,
    ),
]


def get_conn():
    load_dotenv()
    return psycopg2.connect(
        host=os.getenv("PGHOST", "localhost"),
        port=int(os.getenv("PGPORT", "5432")),
        user=os.getenv("PGUSER", "postgres"),
        password=os.getenv("PGPASSWORD", ""),
        dbname=os.getenv("PGDATABASE", "novacart"),
    )


def main() -> None:
    conn = get_conn()
    blocking_failures = 0

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("TRUNCATE TABLE audit.dq_results")
                for check_id, dim, severity, desc, sql in CHECKS:
                    cur.execute(sql)
                    failed_rows = int(cur.fetchone()[0] or 0)
                    passed = failed_rows == 0
                    cur.execute(
                        """
                        INSERT INTO audit.dq_results
                            (check_id, dimension, severity, description, failed_rows, passed)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (check_id, dim, severity, desc, failed_rows, passed),
                    )
                    status = "PASS" if passed else "FAIL"
                    print(f"[{status}] {check_id} ({severity}) - {desc}: failed_rows={failed_rows}")
                    if severity == "BLOCKING" and not passed:
                        blocking_failures += 1
    finally:
        conn.close()

    if blocking_failures > 0:
        raise SystemExit(f"DQ GATE FAILED: {blocking_failures} blocking check(s) failed.")
    print("DQ GATE PASSED: All blocking checks clean.")


if __name__ == "__main__":
    main()