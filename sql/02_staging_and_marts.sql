-- 02_staging_and_marts.sql : PII hashing, stitching, and core marts
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Staging views (PII hashed with SHA-256, no raw email/phone exposed)
CREATE OR REPLACE VIEW staging.stg_customers AS
SELECT
    customer_id,
    encode(digest(lower(trim(coalesce(email, ''))), 'sha256'), 'hex') AS email_sha256,
    encode(digest(regexp_replace(coalesce(phone, ''), '[^0-9]', '', 'g'), 'sha256'), 'hex') AS phone_sha256,
    registration_date,
    coalesce(nullif(trim(gender), ''), 'Undisclosed') AS gender,
    coalesce(nullif(trim(age_group), ''), 'Unknown') AS age_group,
    initcap(trim(coalesce(city, 'Unknown'))) AS city,
    initcap(trim(coalesce(state, 'Unknown'))) AS state,
    country,
    acquisition_channel,
    acquisition_campaign_id,
    coalesce(customer_segment, 'Mass') AS customer_segment,
    email_opt_in,
    sms_opt_in,
    loyalty_enrolled,
    loyalty_status
FROM raw.customers;

CREATE OR REPLACE VIEW staging.stg_orders AS
SELECT
    o.order_id,
    o.customer_id,
    o.order_date,
    o.order_ts,
    date_trunc('month', o.order_date)::date AS order_month,
    o.order_status,
    o.payment_method,
    o.sales_channel,
    o.device_type,
    o.last_touch_channel,
    o.last_touch_campaign_id,
    o.currency,
    fx.inr_per_unit,
    o.gross_amount,
    o.discount_amount,
    o.tax_amount,
    o.shipping_amount,
    o.refund_amount,
    o.net_revenue,
    round(o.net_revenue * fx.inr_per_unit, 2) AS net_revenue_inr,
    CASE WHEN o.order_status <> 'cancelled' THEN true ELSE false END AS is_valid_order
FROM raw.orders o
JOIN raw.fx_rates fx ON o.currency = fx.currency;

-- Identity bridge: stitch anonymous_id to known customer_id where observed
DROP TABLE IF EXISTS staging.dim_identity_stitch CASCADE;
CREATE TABLE staging.dim_identity_stitch AS
WITH observed_links AS (
    SELECT
        anonymous_id,
        customer_id,
        count(*) AS link_events,
        max(event_timestamp) AS last_seen_ts
    FROM raw.web_events
    WHERE customer_id IS NOT NULL
    GROUP BY anonymous_id, customer_id
),
ranked AS (
    SELECT
        anonymous_id,
        customer_id,
        row_number() OVER (
            PARTITION BY anonymous_id
            ORDER BY link_events DESC, last_seen_ts DESC, customer_id ASC
        ) AS rn
    FROM observed_links
)
SELECT
    anonymous_id,
    customer_id AS stitched_customer_id,
    'deterministic_auth_link'::varchar(32) AS match_method
FROM ranked
WHERE rn = 1;

-- Mart dimensions & facts
DROP TABLE IF EXISTS mart.dim_customers CASCADE;
CREATE TABLE mart.dim_customers AS
SELECT
    c.customer_id,
    c.email_sha256,
    c.phone_sha256,
    c.registration_date,
    c.country,
    c.city,
    c.state,
    c.acquisition_channel,
    c.acquisition_campaign_id,
    c.customer_segment,
    c.loyalty_enrolled,
    c.loyalty_status,
    coalesce(o.total_orders, 0) AS total_orders,
    coalesce(o.valid_orders, 0) AS valid_orders,
    coalesce(o.net_revenue_inr, 0)::numeric(14,2) AS lifetime_net_revenue_inr,
    o.first_order_date,
    o.last_order_date
FROM staging.stg_customers c
LEFT JOIN (
    SELECT
        customer_id,
        count(*) AS total_orders,
        count(*) FILTER (WHERE is_valid_order) AS valid_orders,
        sum(net_revenue_inr) FILTER (WHERE is_valid_order) AS net_revenue_inr,
        min(order_date) FILTER (WHERE is_valid_order) AS first_order_date,
        max(order_date) FILTER (WHERE is_valid_order) AS last_order_date
    FROM staging.stg_orders
    GROUP BY customer_id
) o ON c.customer_id = o.customer_id;

DROP TABLE IF EXISTS mart.fct_orders CASCADE;
CREATE TABLE mart.fct_orders AS
SELECT
    order_id,
    customer_id,
    order_date,
    order_month,
    order_ts,
    order_status,
    payment_method,
    sales_channel,
    device_type,
    last_touch_channel,
    last_touch_campaign_id,
    currency,
    gross_amount,
    discount_amount,
    refund_amount,
    net_revenue,
    net_revenue_inr,
    is_valid_order
FROM staging.stg_orders;

DROP TABLE IF EXISTS mart.fct_web_events_stitched CASCADE;
CREATE TABLE mart.fct_web_events_stitched AS
SELECT
    e.event_id,
    coalesce(e.customer_id, s.stitched_customer_id) AS resolved_customer_id,
    e.customer_id IS NOT NULL AS is_authenticated_event,
    (s.stitched_customer_id IS NOT NULL AND e.customer_id IS NULL) AS is_stitched_event,
    e.anonymous_id,
    e.session_id,
    e.event_timestamp,
    e.event_name,
    e.product_id,
    e.device_type,
    e.traffic_source,
    e.campaign_id,
    e.order_id
FROM raw.web_events e
LEFT JOIN staging.dim_identity_stitch s
    ON e.anonymous_id = s.anonymous_id;