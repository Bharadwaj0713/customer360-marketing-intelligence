import argparse
import hashlib
import json
from datetime import date, datetime, timedelta
from pathlib import Path
import numpy as np
import pandas as pd


CATEGORIES = {
    "Apparel": (700, 1800, 0.42),
    "Beauty": (600, 1500, 0.38),
    "Home": (900, 2400, 0.48),
    "Electronics Accessories": (1100, 3200, 0.56),
    "Health & Wellness": (650, 1700, 0.44),
}

CHANNELS = [
    ("Organic Search", "Organic", False, 0.23),
    ("Direct", "Organic", False, 0.14),
    ("Google Ads", "Paid Search", True, 0.18),
    ("Instagram", "Paid Social", True, 0.12),
    ("Meta Ads", "Paid Social", True, 0.10),
    ("Influencer", "Partnerships", True, 0.08),
    ("Affiliate", "Partnerships", True, 0.08),
    ("Email", "Owned CRM", False, 0.04),
    ("SMS", "Owned CRM", False, 0.03),
]

COUNTRIES = [
    ("India", "IN", 0.60, 0.18),
    ("United States", "US", 0.15, 0.07),
    ("United Kingdom", "UK", 0.13, 0.20),
    ("United Arab Emirates", "UAE", 0.12, 0.05),
]

PAYMENT_METHODS = ["UPI", "card", "COD", "wallet", "net banking", "BNPL"]
ORDER_STATUSES = ["delivered", "shipped", "processing", "cancelled", "returned", "partially_refunded"]


def build_fx_rates() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"currency": "INR", "inr_per_unit": 1.0, "note": "Base reporting currency"},
            {"currency": "USD", "inr_per_unit": 84.0, "note": "Reference rate"},
            {"currency": "GBP", "inr_per_unit": 107.0, "note": "Reference rate"},
            {"currency": "AED", "inr_per_unit": 23.0, "note": "Reference rate"},
        ]
    )


def build_products(rng: np.random.Generator, n_products: int) -> pd.DataFrame:
    cat_names = list(CATEGORIES.keys())
    cat_probs = [0.30, 0.17, 0.18, 0.15, 0.20]
    cats = rng.choice(cat_names, size=n_products, p=cat_probs)
    brands = ["Mitti", "Saanjh", "Sora", "Aarna", "Tara", "Hira", "Lumen", "Kaveri"]
    inv_status = rng.choice(
        ["in_stock", "low_stock", "out_of_stock", "discontinued"],
        size=n_products,
        p=[0.78, 0.14, 0.06, 0.02],
    )

    prices = np.empty(n_products, dtype=float)
    costs = np.empty(n_products, dtype=float)
    subcats = []

    for i, c in enumerate(cats):
        low, high, ratio = CATEGORIES[c]
        med = (low + high) / 2.0
        p = float(np.clip(rng.lognormal(mean=np.log(med), sigma=0.45), low * 0.5, high * 3.0))
        cost_ratio = float(np.clip(rng.normal(ratio, 0.08), 0.25, 0.78))
        prices[i] = round(p, 2)
        costs[i] = round(p * cost_ratio, 2)
        subcats.append(f"{c.split()[0]}_Sub_{(i % 12) + 1:02d}")

    return pd.DataFrame(
        {
            "product_id": [f"P{i+1:05d}" for i in range(n_products)],
            "product_name": [f"{brands[i % len(brands)]} {cats[i].split()[0]} {i+1}" for i in range(n_products)],
            "category": cats,
            "subcategory": subcats,
            "brand": [brands[i % len(brands)] for i in range(n_products)],
            "unit_price": prices,
            "product_cost": costs,
            "inventory_status": inv_status,
        }
    )


def build_campaigns(rng: np.random.Generator, n_campaigns: int) -> pd.DataFrame:
    start_base = date(2024, 12, 1)
    ch_names = [c[0] for c in CHANNELS]
    ch_probs = np.array([c[3] for c in CHANNELS], dtype=float)
    ch_probs = ch_probs / ch_probs.sum()
    objectives = ["Awareness", "Conversion", "Retention"]

    rows = []
    for i in range(n_campaigns):
        ch = str(rng.choice(ch_names, p=ch_probs))
        c_start = start_base + timedelta(days=int(rng.integers(0, 650)))
        dur = int(rng.integers(15, 90))
        c_end = min(date(2026, 11, 30), c_start + timedelta(days=dur))
        is_paid = ch in {"Google Ads", "Meta Ads", "Instagram", "Influencer", "Affiliate"}
        budget = float(rng.uniform(80_000, 1_200_000) if is_paid else rng.uniform(5_000, 40_000))
        cost = round(budget * float(rng.uniform(0.65, 1.05)), 2)
        cpm = float(rng.uniform(120, 650) if is_paid else rng.uniform(15, 45))
        impressions = int(max(1000, (cost / cpm) * 1000))
        reach = int(impressions * float(rng.uniform(0.35, 0.72)))
        ctr = float(rng.uniform(0.009, 0.036))
        clicks = int(max(10, impressions * ctr))
        conversions = int(clicks * float(rng.uniform(0.02, 0.09)))
        overclaim = float(rng.uniform(1.15, 2.35) if is_paid else rng.uniform(1.05, 1.25))
        attr_rev = round(conversions * float(rng.uniform(1800, 3400)) * overclaim, 2)

        cid = f"CMP{i+1:04d}"
        obj = str(rng.choice(objectives))
        rows.append(
            {
                "campaign_id": cid,
                "campaign_name": f"{ch} / {obj} / {c_start.strftime('%Y-%m')} / {i+1:04d}",
                "marketing_channel": ch,
                "campaign_objective": obj,
                "campaign_start_date": c_start,
                "campaign_end_date": c_end,
                "campaign_budget": round(budget, 2),
                "impressions": impressions,
                "reach": reach,
                "clicks": clicks,
                "conversions": conversions,
                "campaign_cost": cost,
                "attributed_revenue": attr_rev,
            }
        )
    return pd.DataFrame(rows)


def build_customers(rng: np.random.Generator, n_customers: int, campaigns_df: pd.DataFrame) -> pd.DataFrame:
    start_dt = date(2024, 12, 1)
    end_dt = date(2026, 11, 30)
    span_days = (end_dt - start_dt).days

    reg_offsets = np.sort(rng.integers(0, span_days + 1, size=n_customers))
    reg_dates = [start_dt + timedelta(days=int(d)) for d in reg_offsets]

    c_names = [c[0] for c in COUNTRIES]
    c_probs = np.array([c[2] for c in COUNTRIES], dtype=float)
    c_probs = c_probs / c_probs.sum()
    countries = rng.choice(c_names, size=n_customers, p=c_probs)

    ch_names = [c[0] for c in CHANNELS]
    ch_probs = np.array([c[3] for c in CHANNELS], dtype=float)
    ch_probs = ch_probs / ch_probs.sum()
    acq_channels = rng.choice(ch_names, size=n_customers, p=ch_probs)

    camp_ids = campaigns_df["campaign_id"].to_numpy()
    paid_mask = np.isin(acq_channels, ["Google Ads", "Meta Ads", "Instagram", "Influencer", "Affiliate"])
    acq_camps = np.where(paid_mask, rng.choice(camp_ids, size=n_customers), None)

    genders = rng.choice(["Female", "Male", "Non-binary", "Undisclosed"], size=n_customers, p=[0.48, 0.46, 0.03, 0.03])
    age_groups = rng.choice(["18-24", "25-34", "35-44", "45-54", "55+"], size=n_customers, p=[0.22, 0.38, 0.23, 0.11, 0.06])
    tiers = rng.choice(["Premium", "Mass", "Value"], size=n_customers, p=[0.20, 0.55, 0.25])
    loyalty_enrolled = rng.random(n_customers) < 0.62
    loyalty_status = np.where(
        ~loyalty_enrolled,
        "Not enrolled",
        rng.choice(["Silver", "Gold", "Platinum"], size=n_customers, p=[0.62, 0.28, 0.10]),
    )

    cids = [f"C{i+1:06d}" for i in range(n_customers)]
    emails = [f"user{i+1}@novacart.example" for i in range(n_customers)]
    phones = [f"+9198{i+10000000:08d}"[-13:] for i in range(n_customers)]

    return pd.DataFrame(
        {
            "customer_id": cids,
            "first_name": [f"Guest{i+1}" for i in range(n_customers)],
            "email": emails,
            "phone": phones,
            "registration_date": reg_dates,
            "gender": genders,
            "age_group": age_groups,
            "city": [f"City_{(i % 40) + 1}" for i in range(n_customers)],
            "state": [f"State_{(i % 12) + 1}" for i in range(n_customers)],
            "country": countries,
            "acquisition_channel": acq_channels,
            "acquisition_campaign_id": acq_camps,
            "customer_segment": tiers,
            "email_opt_in": rng.random(n_customers) < 0.74,
            "sms_opt_in": rng.random(n_customers) < 0.58,
            "loyalty_enrolled": loyalty_enrolled,
            "loyalty_status": loyalty_status,
        }
    )


def build_orders_and_items(
    rng: np.random.Generator,
    customers_df: pd.DataFrame,
    products_df: pd.DataFrame,
    campaigns_df: pd.DataFrame,
    target_orders: int,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    end_dt = date(2026, 11, 30)
    n_cust = len(customers_df)
    buyer_mask = rng.random(n_cust) < 0.84
    buyer_indices = np.where(buyer_mask)[0]

    raw_weights = rng.pareto(a=1.6, size=len(buyer_indices)) + 1.0
    order_counts = np.maximum(1, np.round(raw_weights / raw_weights.sum() * target_orders).astype(int))

    prod_ids = products_df["product_id"].to_numpy()
    prod_prices = products_df["unit_price"].to_numpy()
    prod_costs = products_df["product_cost"].to_numpy()
    camp_ids = campaigns_df["campaign_id"].to_numpy()
    ch_names = [c[0] for c in CHANNELS]

    hour_weights = np.array([1, 1, 1, 1, 1, 1, 2, 3, 4, 5, 6, 7, 7, 7, 8, 8, 9, 10, 12, 13, 11, 9, 5, 2], dtype=float)
    hour_probs = hour_weights / hour_weights.sum()

    order_rows = []
    item_rows = []
    touch_rows = []
    refund_rows = []
    return_rows = []

    order_seq = 0
    for idx, cnt in zip(buyer_indices, order_counts):
        cust = customers_df.iloc[idx]
        reg_date = cust["registration_date"]
        max_days = max(0, (end_dt - reg_date).days)
        first_offset = int(rng.integers(0, min(30, max_days + 1)))
        cur_date = reg_date + timedelta(days=first_offset)

        for _ in range(int(cnt)):
            if cur_date > end_dt:
                break
            order_seq += 1
            oid = f"ORD{order_seq:08d}"
            hour = int(rng.choice(np.arange(24), p=hour_probs))
            order_ts = datetime.combine(cur_date, datetime.min.time()) + timedelta(
                hours=hour, minutes=int(rng.integers(0, 60))
            )

            n_lines = int(rng.integers(1, 5))
            p_idxs = rng.integers(0, len(products_df), size=n_lines)
            line_gross_list = []
            line_disc_list = []
            disc_rate = float(
                rng.choice([0.0, 0.0, 0.0, 0.10, 0.15, 0.20, 0.25], p=[0.35, 0.15, 0.15, 0.12, 0.10, 0.08, 0.05])
            )

            for ln, pi in enumerate(p_idxs, start=1):
                qty = int(rng.integers(1, 4))
                up = float(prod_prices[pi])
                uc = float(prod_costs[pi])
                lg = round(up * qty, 2)
                ld = round(lg * disc_rate, 2)
                line_gross_list.append(lg)
                line_disc_list.append(ld)
                item_rows.append(
                    {
                        "order_id": oid,
                        "line_number": ln,
                        "product_id": str(prod_ids[pi]),
                        "quantity": qty,
                        "unit_price": up,
                        "line_gross_amount": lg,
                        "line_discount_amount": ld,
                        "unit_cost": uc,
                    }
                )

            gross = round(sum(line_gross_list), 2)
            discount = round(min(gross, sum(line_disc_list)), 2)
            status = str(rng.choice(ORDER_STATUSES, p=[0.74, 0.08, 0.04, 0.07, 0.04, 0.03]))

            if status == "cancelled":
                refund_amt = 0.0
                net_rev = 0.0
            elif status == "returned":
                refund_amt = round(gross - discount, 2)
                net_rev = 0.0
                return_rows.append(
                    {
                        "return_id": f"RET{order_seq:08d}",
                        "order_id": oid,
                        "customer_id": cust["customer_id"],
                        "return_date": min(end_dt, cur_date + timedelta(days=int(rng.integers(3, 18)))),
                        "return_reason": str(
                            rng.choice(["Size/fit", "Damaged", "Not as described", "Changed mind", "Late delivery"])
                        ),
                        "return_status": "completed",
                    }
                )
            elif status == "partially_refunded":
                refund_amt = round((gross - discount) * float(rng.uniform(0.20, 0.60)), 2)
                net_rev = round(gross - discount - refund_amt, 2)
            else:
                refund_amt = 0.0
                net_rev = round(gross - discount, 2)

            if refund_amt > 0:
                refund_rows.append(
                    {
                        "refund_id": f"REF{order_seq:08d}",
                        "order_id": oid,
                        "customer_id": cust["customer_id"],
                        "refund_date": min(end_dt, cur_date + timedelta(days=int(rng.integers(2, 21)))),
                        "refund_amount": refund_amt,
                        "refund_type": "Full" if status == "returned" else "Partial",
                        "refund_method": str(rng.choice(["original_payment", "store_credit"])),
                    }
                )

            tax_rate = 0.18 if cust["country"] == "India" else 0.07
            tax_amt = round(max(0.0, gross - discount) * tax_rate, 2)
            ship_amt = 0.0 if (gross - discount) >= 999 else 70.0

            sales_ch = str(rng.choice(["web", "app", "marketplace"], p=[0.48, 0.34, 0.18]))
            dev = (
                "marketplace"
                if sales_ch == "marketplace"
                else (
                    "mobile_app"
                    if sales_ch == "app"
                    else str(rng.choice(["mobile_web", "desktop", "tablet"], p=[0.62, 0.32, 0.06]))
                )
            )
            lt_ch = str(rng.choice(ch_names))
            lt_camp = (
                str(rng.choice(camp_ids))
                if lt_ch in {"Google Ads", "Meta Ads", "Instagram", "Influencer", "Affiliate", "Email", "SMS"}
                else None
            )

            order_rows.append(
                {
                    "order_id": oid,
                    "customer_id": cust["customer_id"],
                    "order_date": cur_date,
                    "order_ts": order_ts,
                    "order_status": status,
                    "payment_method": str(rng.choice(PAYMENT_METHODS)),
                    "sales_channel": sales_ch,
                    "device_type": dev,
                    "last_touch_channel": lt_ch,
                    "gross_amount": gross,
                    "discount_amount": discount,
                    "tax_amount": tax_amt,
                    "shipping_amount": ship_amt,
                    "net_revenue": net_rev,
                    "refund_amount": refund_amt,
                    "currency": "INR",
                    "last_touch_campaign_id": lt_camp,
                }
            )

            path_len = int(rng.integers(1, 5))
            for pos in range(1, path_len + 1):
                t_ch = lt_ch if pos == path_len else str(rng.choice(ch_names))
                t_camp = (
                    lt_camp
                    if pos == path_len
                    else (
                        str(rng.choice(camp_ids))
                        if t_ch in {"Google Ads", "Meta Ads", "Instagram", "Influencer", "Affiliate", "Email", "SMS"}
                        else None
                    )
                )
                touch_rows.append(
                    {
                        "touch_id": f"TCH{order_seq:08d}_{pos}",
                        "order_id": oid,
                        "customer_id": cust["customer_id"],
                        "touch_date": max(reg_date, cur_date - timedelta(days=int(rng.integers(0, 25)))),
                        "touch_position": pos,
                        "path_length": path_len,
                        "channel": t_ch,
                        "campaign_id": t_camp,
                    }
                )

            cur_date = cur_date + timedelta(days=int(rng.integers(7, 55)))

    return (
        pd.DataFrame(order_rows),
        pd.DataFrame(item_rows),
        pd.DataFrame(touch_rows),
        pd.DataFrame(refund_rows),
    )


def build_events_and_ab(
    rng: np.random.Generator,
    orders_df: pd.DataFrame,
    products_df: pd.DataFrame,
    campaigns_df: pd.DataFrame,
    event_orders_cap: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    cutoff = date(2026, 10, 16)
    recent_orders = orders_df[orders_df["order_date"] >= cutoff].head(event_orders_cap)
    prod_ids = products_df["product_id"].to_numpy()
    camp_ids = campaigns_df["campaign_id"].to_numpy()

    event_rows = []
    ev_seq = 0
    stage_seq = ["page_view", "product_view", "add_to_cart", "begin_checkout", "add_payment_info", "purchase"]

    for _, o in recent_orders.iterrows():
        sid = f"SES_{o['order_id']}"
        is_guest_stitch = bool(rng.random() < 0.40)
        anon_id = f"V_{hashlib.md5(sid.encode()).hexdigest()[:12]}" if is_guest_stitch else f"A_{o['customer_id']}"
        base_ts = o["order_ts"] - timedelta(minutes=int(rng.integers(4, 25)))
        for idx, ename in enumerate(stage_seq):
            ev_seq += 1
            event_rows.append(
                {
                    "event_id": f"EV{ev_seq:010d}",
                    "customer_id": None if (is_guest_stitch and idx < 4) else o["customer_id"],
                    "anonymous_id": anon_id,
                    "session_id": sid,
                    "event_timestamp": base_ts + timedelta(seconds=idx * 45),
                    "event_name": ename,
                    "page_url": f"/{ename.replace('_', '-')}",
                    "product_id": str(rng.choice(prod_ids)) if ename != "page_view" else None,
                    "device_type": o["device_type"],
                    "traffic_source": o["last_touch_channel"],
                    "campaign_id": o["last_touch_campaign_id"] if rng.random() < 0.7 else str(rng.choice(camp_ids)),
                    "order_id": o["order_id"] if ename == "purchase" else None,
                }
            )

    n_ab = min(84_000, max(2_000, len(recent_orders)))
    variants = rng.choice(["A_control", "B_one_page_checkout"], size=n_ab)
    devs = rng.choice(["mobile_web", "mobile_app", "desktop"], size=n_ab, p=[0.55, 0.15, 0.30])
    base_cr = np.where(devs == "mobile_web", 0.348, np.where(devs == "mobile_app", 0.438, 0.425))
    lift = np.where((variants == "B_one_page_checkout") & (devs == "mobile_web"), 0.018, 0.004)
    converted = rng.random(n_ab) < np.clip(base_cr + lift, 0.05, 0.90)
    order_val = np.where(converted, np.round(rng.lognormal(mean=np.log(2030), sigma=0.45, size=n_ab), 2), 0.0)

    ab_df = pd.DataFrame(
        {
            "user_id": [f"ABU{i+1:06d}" for i in range(n_ab)],
            "experiment_id": "EXP_ONE_PAGE_CHECKOUT_2026Q4",
            "variant": variants,
            "assigned_at": [date(2026, 10, 16) + timedelta(days=int(i % 30)) for i in range(n_ab)],
            "device_type": devs,
            "converted": converted,
            "order_value": order_val,
        }
    )
    return pd.DataFrame(event_rows), ab_df


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["sample", "full"], default="sample")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()

    rng = np.random.default_rng(args.seed)

    if args.mode == "sample":
        n_products, n_campaigns, n_customers, target_orders, event_cap = 1_000, 100, 2_000, 5_000, 1_500
        out_dir = Path(args.out or "data/sample")
    else:
        n_products, n_campaigns, n_customers, target_orders, event_cap = 50_000, 500, 100_000, 505_946, 51_725
        out_dir = Path(args.out or "data/generated")

    out_dir.mkdir(parents=True, exist_ok=True)

    fx_df = build_fx_rates()
    products_df = build_products(rng, n_products)
    campaigns_df = build_campaigns(rng, n_campaigns)
    customers_df = build_customers(rng, n_customers, campaigns_df)
    orders_df, items_df, touches_df, refunds_df = build_orders_and_items(
        rng, customers_df, products_df, campaigns_df, target_orders
    )
    events_df, ab_df = build_events_and_ab(rng, orders_df, products_df, campaigns_df, event_cap)

    tables = {
        "fx_rates": fx_df,
        "products": products_df,
        "campaigns": campaigns_df,
        "customers": customers_df,
        "orders": orders_df,
        "order_items": items_df,
        "marketing_touches": touches_df,
        "refunds": refunds_df,
        "web_events": events_df,
        "ab_test_checkout": ab_df,
    }

    manifest = {"mode": args.mode, "seed": args.seed, "counts": {}}
    for name, df in tables.items():
        df.to_csv(out_dir / f"{name}.csv", index=False)
        manifest["counts"][name] = len(df)

    non_cancel = orders_df[orders_df["order_status"] != "cancelled"]
    max_rev_diff = (
        float(
            (
                non_cancel["net_revenue"]
                - (non_cancel["gross_amount"] - non_cancel["discount_amount"] - non_cancel["refund_amount"])
            )
            .abs()
            .max()
        )
        if len(non_cancel)
        else 0.0
    )
    assert max_rev_diff < 0.05, f"Net revenue identity failed: {max_rev_diff}"
    assert orders_df["order_id"].is_unique, "Duplicate order_id"
    assert set(orders_df["customer_id"]).issubset(set(customers_df["customer_id"])), "Orphan order customer_id"

    (out_dir / "generation_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()