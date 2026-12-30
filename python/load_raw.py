import argparse
import os
import uuid
from pathlib import Path
import pandas as pd
import psycopg2
from psycopg2.extras import execute_values
from dotenv import load_dotenv


LOAD_ORDER = [
    ("fx_rates", ["currency", "inr_per_unit", "note"]),
    ("products", [
        "product_id", "product_name", "category", "subcategory",
        "brand", "unit_price", "product_cost", "inventory_status",
    ]),
    ("campaigns", [
        "campaign_id", "campaign_name", "marketing_channel", "campaign_objective",
        "campaign_start_date", "campaign_end_date", "campaign_budget",
        "impressions", "reach", "clicks", "conversions",
        "campaign_cost", "attributed_revenue",
    ]),
    ("customers", [
        "customer_id", "first_name", "email", "phone", "registration_date",
        "gender", "age_group", "city", "state", "country",
        "acquisition_channel", "acquisition_campaign_id", "customer_segment",
        "email_opt_in", "sms_opt_in", "loyalty_enrolled", "loyalty_status",
    ]),
    ("orders", [
        "order_id", "customer_id", "order_date", "order_ts", "order_status",
        "payment_method", "sales_channel", "device_type", "last_touch_channel",
        "gross_amount", "discount_amount", "tax_amount", "shipping_amount",
        "net_revenue", "refund_amount", "currency", "last_touch_campaign_id",
    ]),
    ("order_items", [
        "order_id", "line_number", "product_id", "quantity",
        "unit_price", "line_gross_amount", "line_discount_amount", "unit_cost",
    ]),
    ("refunds", [
        "refund_id", "order_id", "customer_id", "refund_date",
        "refund_amount", "refund_type", "refund_method",
    ]),
    ("marketing_touches", [
        "touch_id", "order_id", "customer_id", "touch_date",
        "touch_position", "path_length", "channel", "campaign_id",
    ]),
    ("web_events", [
        "event_id", "customer_id", "anonymous_id", "session_id",
        "event_timestamp", "event_name", "page_url", "product_id",
        "device_type", "traffic_source", "campaign_id", "order_id",
    ]),
    ("ab_test_checkout", [
        "user_id", "experiment_id", "variant", "assigned_at",
        "device_type", "converted", "order_value",
    ]),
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=["sample", "full"], default="sample")
    args = parser.parse_args()

    data_dir = Path("data/sample" if args.source == "sample" else "data/generated")
    run_id = str(uuid.uuid4())
    total_rows = 0

    conn = get_conn()
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO audit.etl_runs (run_id, step_name, status)
                    VALUES (%s, %s, 'RUNNING')
                    """,
                    (run_id, f"load_raw_{args.source}"),
                )

                # Truncate in reverse FK order for idempotent re-runs
                cur.execute(
                    """
                    TRUNCATE TABLE
                        raw.web_events,
                        raw.marketing_touches,
                        raw.refunds,
                        raw.order_items,
                        raw.orders,
                        raw.customers,
                        raw.campaigns,
                        raw.products,
                        raw.fx_rates,
                        raw.ab_test_checkout
                    CASCADE
                    """
                )

                for table, cols in LOAD_ORDER:
                    csv_path = data_dir / f"{table}.csv"
                    df = pd.read_csv(csv_path, keep_default_na=True)[cols]
                    df = df.astype(object)
                    df = df.where(pd.notna(df), None)
                    rows = [
                        tuple(None if (isinstance(v, float) and pd.isna(v)) else v for v in r)
                        for r in df.itertuples(index=False, name=None)
                    ]
                    if not rows:
                        continue

                    col_sql = ", ".join(cols)
                    sql = f"INSERT INTO raw.{table} ({col_sql}) VALUES %s"
                    execute_values(cur, sql, rows, page_size=5000)
                    total_rows += len(rows)
                    print(f"Loaded raw.{table}: {len(rows)} rows")

                cur.execute(
                    """
                    UPDATE audit.etl_runs
                    SET status = 'PASSED', rows_affected = %s, finished_at = now()
                    WHERE run_id = %s
                    """,
                    (total_rows, run_id),
                )
    except Exception as exc:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE audit.etl_runs
                    SET status = 'FAILED', finished_at = now(), error_message = %s
                    WHERE run_id = %s
                    """,
                    (str(exc), run_id),
                )
        raise
    finally:
        conn.close()

    print(f"DONE: {total_rows} total rows loaded (run_id={run_id})")


if __name__ == "__main__":
    main()