import os
import numpy as np
import pandas as pd
import psycopg2
from dotenv import load_dotenv


def get_conn():
    load_dotenv()
    return psycopg2.connect(
        host=os.getenv("PGHOST", "localhost"),
        port=int(os.getenv("PGPORT", "5432")),
        user=os.getenv("PGUSER", "postgres"),
        password=os.getenv("PGPASSWORD", ""),
        dbname=os.getenv("PGDATABASE", "novacart"),
    )


def compute_attribution(conn) -> pd.DataFrame:
    orders = pd.read_sql(
        """
        SELECT order_id, order_date, net_revenue_inr
        FROM mart.fct_orders
        WHERE is_valid_order = true
        """,
        conn,
    )
    touches = pd.read_sql(
        """
        SELECT order_id, touch_position, path_length, touch_date, channel, campaign_id
        FROM raw.marketing_touches
        """,
        conn,
    )
    if orders.empty or touches.empty:
        return pd.DataFrame()

    merged = touches.merge(orders, on="order_id", how="inner")
    merged["touch_date"] = pd.to_datetime(merged["touch_date"])
    merged["order_date"] = pd.to_datetime(merged["order_date"])

    # First-touch & Last-touch weights
    merged["first_w"] = (merged["touch_position"] == 1).astype(float)
    merged["last_w"] = (merged["touch_position"] == merged["path_length"]).astype(float)

    # Linear weights
    merged["linear_w"] = 1.0 / merged["path_length"].clip(lower=1)

    # Time-decay weights (half-life = 7 days)
    days_before = (merged["order_date"] - merged["touch_date"]).dt.days.clip(lower=0)
    raw_decay = np.power(0.5, days_before / 7.0)
    decay_sum = raw_decay.groupby(merged["order_id"]).transform("sum").replace(0, 1.0)
    merged["decay_w"] = raw_decay / decay_sum

    for col, out_col in [
        ("first_w", "first_touch_rev_inr"),
        ("last_w", "last_touch_rev_inr"),
        ("linear_w", "linear_rev_inr"),
        ("decay_w", "time_decay_rev_inr"),
    ]:
        merged[out_col] = merged["net_revenue_inr"] * merged[col]

    agg = (
        merged.groupby(["channel"], as_index=False)[
            ["first_touch_rev_inr", "last_touch_rev_inr", "linear_rev_inr", "time_decay_rev_inr"]
        ]
        .sum()
        .round(2)
    )
    return agg


def compute_customer_risk(conn) -> pd.DataFrame:
    df = pd.read_sql(
        """
        SELECT
            c.customer_id,
            c.country,
            c.customer_segment,
            c.loyalty_enrolled,
            c.total_orders,
            c.valid_orders,
            c.lifetime_net_revenue_inr,
            c.first_order_date,
            c.last_order_date
        FROM mart.dim_customers c
        """,
        conn,
    )
    ref_date = pd.to_datetime("2026-11-30")
    last_dt = pd.to_datetime(df["last_order_date"])
    recency_days = (ref_date - last_dt).dt.days.fillna(365).clip(lower=0)

    # Interpretable propensity / churn-risk score (0..1) grounded in RFM signals
    recency_norm = np.clip(recency_days / 180.0, 0.0, 1.0)
    freq_factor = np.clip(1.0 - (df["valid_orders"] / 8.0), 0.1, 1.0)
    loyalty_adj = np.where(df["loyalty_enrolled"], -0.08, 0.05)

    churn_prob = np.clip(0.55 * recency_norm + 0.35 * freq_factor + loyalty_adj, 0.02, 0.98)
    risk_tier = np.where(churn_prob >= 0.70, "High Risk", np.where(churn_prob >= 0.40, "Medium Risk", "Low Risk"))

    out = pd.DataFrame(
        {
            "customer_id": df["customer_id"],
            "recency_days": recency_days.astype(int),
            "frequency_valid_orders": df["valid_orders"].astype(int),
            "monetary_inr": df["lifetime_net_revenue_inr"].astype(float),
            "churn_risk_score": np.round(churn_prob, 4),
            "churn_risk_tier": risk_tier,
        }
    )
    return out


def main() -> None:
    conn = get_conn()
    try:
        attr_df = compute_attribution(conn)
        risk_df = compute_customer_risk(conn)

        with conn:
            with conn.cursor() as cur:
                cur.execute("DROP TABLE IF EXISTS mart.fct_channel_attribution CASCADE")
                cur.execute(
                    """
                    CREATE TABLE mart.fct_channel_attribution (
                        channel varchar(64) PRIMARY KEY,
                        first_touch_rev_inr numeric(16,2),
                        last_touch_rev_inr numeric(16,2),
                        linear_rev_inr numeric(16,2),
                        time_decay_rev_inr numeric(16,2)
                    )
                    """
                )
                for r in attr_df.itertuples(index=False, name=None):
                    cur.execute(
                        "INSERT INTO mart.fct_channel_attribution VALUES (%s, %s, %s, %s, %s)",
                        r,
                    )

                cur.execute("DROP TABLE IF EXISTS mart.customer_churn_scores CASCADE")
                cur.execute(
                    """
                    CREATE TABLE mart.customer_churn_scores (
                        customer_id varchar(16) PRIMARY KEY,
                        recency_days integer,
                        frequency_valid_orders integer,
                        monetary_inr numeric(16,2),
                        churn_risk_score numeric(6,4),
                        churn_risk_tier varchar(16)
                    )
                    """
                )
                from psycopg2.extras import execute_values

                execute_values(
                    cur,
                    "INSERT INTO mart.customer_churn_scores VALUES %s",
                    [tuple(r) for r in risk_df.itertuples(index=False, name=None)],
                    page_size=5000,
                )

        print(f"Attribution channels: {len(attr_df)} | Churn scores: {len(risk_df)}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()