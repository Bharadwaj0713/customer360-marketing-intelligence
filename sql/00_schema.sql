-- 00_schema.sql : NovaCart Customer 360 (PostgreSQL 16)
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS audit;

-- Audit & observability tables
CREATE TABLE IF NOT EXISTS audit.etl_watermarks (
    source_name     varchar(64) PRIMARY KEY,
    watermark_ts    timestamp   NOT NULL,
    updated_at      timestamp   NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit.etl_runs (
    run_id          uuid        PRIMARY KEY,
    step_name       varchar(64) NOT NULL,
    status          varchar(16) NOT NULL CHECK (status IN ('RUNNING', 'PASSED', 'FAILED')),
    rows_affected   bigint,
    started_at      timestamp   NOT NULL DEFAULT now(),
    finished_at     timestamp,
    error_message   text
);

CREATE TABLE IF NOT EXISTS audit.dq_results (
    check_id        varchar(16) NOT NULL,
    dimension       varchar(32) NOT NULL,
    severity        varchar(16) NOT NULL CHECK (severity IN ('BLOCKING', 'WARNING', 'INFO')),
    description     text        NOT NULL,
    failed_rows     bigint      NOT NULL DEFAULT 0,
    passed          boolean     NOT NULL,
    checked_at      timestamp   NOT NULL DEFAULT now()
);

-- 1. Reference / Catalog tables
CREATE TABLE IF NOT EXISTS raw.fx_rates (
    currency        char(3)     PRIMARY KEY,
    inr_per_unit    numeric(12,4) NOT NULL CHECK (inr_per_unit > 0),
    note            text
);

CREATE TABLE IF NOT EXISTS raw.products (
    product_id          varchar(16) PRIMARY KEY,
    product_name        text        NOT NULL,
    category            varchar(64) NOT NULL,
    subcategory         varchar(64) NOT NULL,
    brand               varchar(64) NOT NULL,
    unit_price          numeric(12,2) NOT NULL CHECK (unit_price >= 0),
    product_cost        numeric(12,2) NOT NULL CHECK (product_cost >= 0),
    inventory_status    varchar(32) NOT NULL CHECK (inventory_status IN ('in_stock', 'low_stock', 'out_of_stock', 'discontinued'))
);

CREATE TABLE IF NOT EXISTS raw.campaigns (
    campaign_id             varchar(16) PRIMARY KEY,
    campaign_name           text        NOT NULL,
    marketing_channel       varchar(64) NOT NULL,
    campaign_objective      varchar(32) NOT NULL CHECK (campaign_objective IN ('Awareness', 'Conversion', 'Retention')),
    campaign_start_date     date        NOT NULL,
    campaign_end_date       date        NOT NULL CHECK (campaign_end_date >= campaign_start_date),
    campaign_budget         numeric(14,2) NOT NULL CHECK (campaign_budget >= 0),
    impressions             bigint      NOT NULL DEFAULT 0 CHECK (impressions >= 0),
    reach                   bigint      NOT NULL DEFAULT 0 CHECK (reach >= 0),
    clicks                  bigint      NOT NULL DEFAULT 0 CHECK (clicks >= 0),
    conversions             bigint      NOT NULL DEFAULT 0 CHECK (conversions >= 0),
    campaign_cost           numeric(14,2) NOT NULL DEFAULT 0 CHECK (campaign_cost >= 0),
    attributed_revenue      numeric(14,2) NOT NULL DEFAULT 0 CHECK (attributed_revenue >= 0)
);

-- 2. Core Customer entity
CREATE TABLE IF NOT EXISTS raw.customers (
    customer_id             varchar(16) PRIMARY KEY,
    first_name              text,
    email                   text        NOT NULL,
    phone                   text,
    registration_date       date        NOT NULL,
    gender                  varchar(32),
    age_group               varchar(32),
    city                    varchar(128),
    state                   varchar(128),
    country                 varchar(64) NOT NULL,
    acquisition_channel     varchar(64) NOT NULL,
    acquisition_campaign_id varchar(16) REFERENCES raw.campaigns(campaign_id),
    customer_segment        varchar(32),
    email_opt_in            boolean     NOT NULL DEFAULT false,
    sms_opt_in              boolean     NOT NULL DEFAULT false,
    loyalty_enrolled        boolean     NOT NULL DEFAULT false,
    loyalty_status          varchar(32) NOT NULL
);

-- 3. Orders & Line items
CREATE TABLE IF NOT EXISTS raw.orders (
    order_id                varchar(24) PRIMARY KEY,
    customer_id             varchar(16) NOT NULL REFERENCES raw.customers(customer_id),
    order_date              date        NOT NULL,
    order_ts                timestamp   NOT NULL,
    order_status            varchar(32) NOT NULL CHECK (order_status IN ('delivered', 'shipped', 'processing', 'cancelled', 'returned', 'partially_refunded')),
    payment_method          varchar(32) NOT NULL CHECK (payment_method IN ('UPI', 'card', 'COD', 'wallet', 'net banking', 'BNPL')),
    sales_channel           varchar(32) NOT NULL CHECK (sales_channel IN ('web', 'app', 'marketplace')),
    device_type             varchar(32) NOT NULL CHECK (device_type IN ('mobile_web', 'desktop', 'tablet', 'mobile_app', 'marketplace')),
    last_touch_channel      varchar(64) NOT NULL,
    gross_amount            numeric(14,2) NOT NULL CHECK (gross_amount >= 0),
    discount_amount         numeric(14,2) NOT NULL CHECK (discount_amount >= 0 AND discount_amount <= gross_amount),
    tax_amount              numeric(14,2) NOT NULL DEFAULT 0 CHECK (tax_amount >= 0),
    shipping_amount         numeric(14,2) NOT NULL DEFAULT 0 CHECK (shipping_amount >= 0),
    net_revenue             numeric(14,2) NOT NULL CHECK (net_revenue >= 0),
    refund_amount           numeric(14,2) NOT NULL DEFAULT 0 CHECK (refund_amount >= 0),
    currency                char(3)     NOT NULL REFERENCES raw.fx_rates(currency),
    last_touch_campaign_id  varchar(16) REFERENCES raw.campaigns(campaign_id)
);

CREATE TABLE IF NOT EXISTS raw.order_items (
    order_id                varchar(24) NOT NULL REFERENCES raw.orders(order_id),
    line_number             smallint    NOT NULL CHECK (line_number >= 1),
    product_id              varchar(16) NOT NULL REFERENCES raw.products(product_id),
    quantity                smallint    NOT NULL CHECK (quantity >= 1),
    unit_price              numeric(12,2) NOT NULL CHECK (unit_price >= 0),
    line_gross_amount       numeric(14,2) NOT NULL CHECK (line_gross_amount >= 0),
    line_discount_amount    numeric(14,2) NOT NULL CHECK (line_discount_amount >= 0),
    unit_cost               numeric(12,2) NOT NULL CHECK (unit_cost >= 0),
    PRIMARY KEY (order_id, line_number)
);

-- 4. Post-order & Interaction tables
CREATE TABLE IF NOT EXISTS raw.refunds (
    refund_id       varchar(24) PRIMARY KEY,
    order_id        varchar(24) NOT NULL REFERENCES raw.orders(order_id),
    customer_id     varchar(16) NOT NULL REFERENCES raw.customers(customer_id),
    refund_date     date        NOT NULL,
    refund_amount   numeric(14,2) NOT NULL CHECK (refund_amount >= 0),
    refund_type     varchar(16),
    refund_method   varchar(32)
);

CREATE TABLE IF NOT EXISTS raw.returns (
    return_id       varchar(24) PRIMARY KEY,
    order_id        varchar(24) NOT NULL REFERENCES raw.orders(order_id),
    customer_id     varchar(16) NOT NULL REFERENCES raw.customers(customer_id),
    return_date     date        NOT NULL,
    return_reason   varchar(64),
    return_status   varchar(32)
);

CREATE TABLE IF NOT EXISTS raw.loyalty_transactions (
    loyalty_txn_id  varchar(24) PRIMARY KEY,
    customer_id     varchar(16) NOT NULL REFERENCES raw.customers(customer_id),
    order_id        varchar(24) REFERENCES raw.orders(order_id),
    txn_date        date        NOT NULL,
    txn_type        varchar(16) NOT NULL CHECK (txn_type IN ('earn', 'redeem')),
    points          integer     NOT NULL
);

CREATE TABLE IF NOT EXISTS raw.product_reviews (
    review_id           varchar(24) PRIMARY KEY,
    customer_id         varchar(16) NOT NULL REFERENCES raw.customers(customer_id),
    product_id          varchar(16) NOT NULL REFERENCES raw.products(product_id),
    order_id            varchar(24) REFERENCES raw.orders(order_id),
    review_date         date        NOT NULL,
    rating              smallint    NOT NULL CHECK (rating BETWEEN 1 AND 5),
    verified_purchase   boolean
);

CREATE TABLE IF NOT EXISTS raw.support_tickets (
    ticket_id           varchar(24) PRIMARY KEY,
    customer_id         varchar(16) NOT NULL REFERENCES raw.customers(customer_id),
    order_id            varchar(24) REFERENCES raw.orders(order_id),
    created_at          timestamp   NOT NULL,
    channel             varchar(64),
    category            varchar(64),
    priority            varchar(16),
    resolution_hours    numeric(10,2),
    status              varchar(32),
    csat_score          smallint    CHECK (csat_score BETWEEN 1 AND 5)
);

-- 5. Marketing touches & CRM engagement
CREATE TABLE IF NOT EXISTS raw.marketing_touches (
    touch_id        varchar(32) PRIMARY KEY,
    order_id        varchar(24) NOT NULL REFERENCES raw.orders(order_id),
    customer_id     varchar(16) NOT NULL REFERENCES raw.customers(customer_id),
    touch_date      date        NOT NULL,
    touch_position  smallint    NOT NULL CHECK (touch_position >= 1),
    path_length     smallint    NOT NULL CHECK (path_length >= touch_position),
    channel         varchar(64) NOT NULL,
    campaign_id     varchar(16) REFERENCES raw.campaigns(campaign_id)
);

CREATE TABLE IF NOT EXISTS raw.email_engagement (
    customer_id     varchar(16) NOT NULL REFERENCES raw.customers(customer_id),
    month           date        NOT NULL,
    emails_sent     integer     NOT NULL DEFAULT 0 CHECK (emails_sent >= 0),
    emails_opened   integer     NOT NULL DEFAULT 0 CHECK (emails_opened >= 0 AND emails_opened <= emails_sent),
    emails_clicked  integer     NOT NULL DEFAULT 0 CHECK (emails_clicked >= 0 AND emails_clicked <= emails_opened),
    unsubscribed    boolean     NOT NULL DEFAULT false,
    PRIMARY KEY (customer_id, month)
);

CREATE TABLE IF NOT EXISTS raw.sms_engagement (
    customer_id     varchar(16) NOT NULL REFERENCES raw.customers(customer_id),
    month           date        NOT NULL,
    sms_sent        integer     NOT NULL DEFAULT 0 CHECK (sms_sent >= 0),
    sms_clicked     integer     NOT NULL DEFAULT 0 CHECK (sms_clicked >= 0 AND sms_clicked <= sms_sent),
    opted_out       boolean     NOT NULL DEFAULT false,
    PRIMARY KEY (customer_id, month)
);

-- 6. Clickstream & Experimentation
CREATE TABLE IF NOT EXISTS raw.web_events (
    event_id        varchar(32) PRIMARY KEY,
    customer_id     varchar(16) REFERENCES raw.customers(customer_id),
    anonymous_id    varchar(32) NOT NULL,
    session_id      varchar(32) NOT NULL,
    event_timestamp timestamp   NOT NULL,
    event_name      varchar(32) NOT NULL CHECK (event_name IN ('page_view', 'product_view', 'search', 'add_to_cart', 'remove_from_cart', 'begin_checkout', 'add_payment_info', 'purchase')),
    page_url        text,
    product_id      varchar(16) REFERENCES raw.products(product_id),
    device_type     varchar(32) NOT NULL,
    traffic_source  varchar(64) NOT NULL,
    campaign_id     varchar(16) REFERENCES raw.campaigns(campaign_id),
    order_id        varchar(24) REFERENCES raw.orders(order_id)
);

CREATE TABLE IF NOT EXISTS raw.ab_test_checkout (
    user_id         varchar(32) PRIMARY KEY,
    experiment_id   varchar(64) NOT NULL,
    variant         varchar(32) NOT NULL CHECK (variant IN ('A_control', 'B_one_page_checkout')),
    assigned_at     date        NOT NULL,
    device_type     varchar(32) NOT NULL,
    converted       boolean     NOT NULL,
    order_value     numeric(14,2) NOT NULL DEFAULT 0 CHECK (order_value >= 0)
);

SELECT count(*) AS raw_tables
FROM information_schema.tables
WHERE table_schema = 'raw';