-- ============================================================
--  Insurance Analytics Copilot — Database Schema
--  PostgreSQL DDL + Sample Data
-- ============================================================

-- ─── Extensions ─────────────────────────────────────────────
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ─── Lookup / Reference Tables ──────────────────────────────

CREATE TABLE IF NOT EXISTS product (
    product_id      SERIAL PRIMARY KEY,
    product_code    VARCHAR(20)  NOT NULL UNIQUE,
    product_name    VARCHAR(100) NOT NULL,
    product_type    VARCHAR(50)  NOT NULL,  -- Motor, Health, Life, Property, Travel
    is_active       BOOLEAN DEFAULT TRUE,
    created_at      TIMESTAMP DEFAULT NOW()
);
COMMENT ON TABLE product IS 'Insurance product catalogue';

CREATE TABLE IF NOT EXISTS branch (
    branch_id       SERIAL PRIMARY KEY,
    branch_code     VARCHAR(20)  NOT NULL UNIQUE,
    branch_name     VARCHAR(100) NOT NULL,
    state           VARCHAR(50)  NOT NULL,
    city            VARCHAR(50)  NOT NULL,
    region          VARCHAR(50)  NOT NULL,
    is_active       BOOLEAN DEFAULT TRUE
);
COMMENT ON TABLE branch IS 'Company branch offices across India';

CREATE TABLE IF NOT EXISTS agent (
    agent_id        SERIAL PRIMARY KEY,
    agent_code      VARCHAR(20)  NOT NULL UNIQUE,
    agent_name      VARCHAR(100) NOT NULL,
    agent_type      VARCHAR(30)  NOT NULL,  -- Individual, Corporate, Bancassurance
    branch_id       INT REFERENCES branch(branch_id),
    license_number  VARCHAR(50),
    is_active       BOOLEAN DEFAULT TRUE,
    joining_date    DATE
);
COMMENT ON TABLE agent IS 'Agents and intermediaries who sell policies';

CREATE TABLE IF NOT EXISTS customer (
    customer_id     SERIAL PRIMARY KEY,
    customer_code   VARCHAR(20)  NOT NULL UNIQUE,
    full_name       VARCHAR(100) NOT NULL,
    date_of_birth   DATE,
    gender          CHAR(1),            -- M, F, O
    email           VARCHAR(150),
    mobile          VARCHAR(15),
    address_line1   VARCHAR(200),
    city            VARCHAR(50),
    state           VARCHAR(50),
    pincode         VARCHAR(10),
    customer_type   VARCHAR(20) DEFAULT 'Individual',  -- Individual, Corporate
    created_at      TIMESTAMP DEFAULT NOW()
);
COMMENT ON TABLE customer IS 'Policyholders and insured individuals';

-- ─── Core Policy Tables ─────────────────────────────────────

CREATE TABLE IF NOT EXISTS policy (
    policy_id           SERIAL PRIMARY KEY,
    policy_number       VARCHAR(30)  NOT NULL UNIQUE,
    product_id          INT NOT NULL REFERENCES product(product_id),
    customer_id         INT NOT NULL REFERENCES customer(customer_id),
    agent_id            INT REFERENCES agent(agent_id),
    branch_id           INT REFERENCES branch(branch_id),
    policy_status       VARCHAR(20)  NOT NULL DEFAULT 'ACTIVE',
                        -- ACTIVE, LAPSED, CANCELLED, EXPIRED, RENEWED
    issue_date          DATE NOT NULL,
    start_date          DATE NOT NULL,
    end_date            DATE NOT NULL,
    sum_insured         NUMERIC(15,2) NOT NULL,
    policy_term_months  INT NOT NULL,
    is_renewal          BOOLEAN DEFAULT FALSE,
    parent_policy_id    INT REFERENCES policy(policy_id),  -- previous term
    cancellation_date   DATE,
    cancellation_reason VARCHAR(200),
    created_at          TIMESTAMP DEFAULT NOW(),
    updated_at          TIMESTAMP DEFAULT NOW()
);
COMMENT ON TABLE policy IS 'Master policy table — one row per policy term';
CREATE INDEX idx_policy_status       ON policy(policy_status);
CREATE INDEX idx_policy_issue_date   ON policy(issue_date);
CREATE INDEX idx_policy_product      ON policy(product_id);
CREATE INDEX idx_policy_customer     ON policy(customer_id);

CREATE TABLE IF NOT EXISTS policy_premium (
    premium_id          SERIAL PRIMARY KEY,
    policy_id           INT NOT NULL REFERENCES policy(policy_id),
    premium_type        VARCHAR(30) NOT NULL,
                        -- GROSS, NET, REINSURANCE, COINSURANCE, ENDORSEMENT
    premium_amount      NUMERIC(15,2) NOT NULL,
    gst_amount          NUMERIC(15,2) DEFAULT 0,
    total_amount        NUMERIC(15,2) GENERATED ALWAYS AS (premium_amount + gst_amount) STORED,
    payment_mode        VARCHAR(20),  -- ANNUAL, HALF_YEARLY, QUARTERLY, MONTHLY
    due_date            DATE,
    paid_date           DATE,
    payment_status      VARCHAR(20) DEFAULT 'PENDING',  -- PAID, PENDING, OVERDUE
    transaction_ref     VARCHAR(50),
    created_at          TIMESTAMP DEFAULT NOW()
);
COMMENT ON TABLE policy_premium IS 'Premium transactions linked to policies';
CREATE INDEX idx_premium_policy    ON policy_premium(policy_id);
CREATE INDEX idx_premium_paid_date ON policy_premium(paid_date);
CREATE INDEX idx_premium_status    ON policy_premium(payment_status);

-- ─── Claims Tables ──────────────────────────────────────────

CREATE TABLE IF NOT EXISTS claim (
    claim_id            SERIAL PRIMARY KEY,
    claim_number        VARCHAR(30)  NOT NULL UNIQUE,
    policy_id           INT NOT NULL REFERENCES policy(policy_id),
    customer_id         INT NOT NULL REFERENCES customer(customer_id),
    claim_type          VARCHAR(50)  NOT NULL,  -- OWN_DAMAGE, THIRD_PARTY, THEFT, HEALTH, etc.
    incident_date       DATE NOT NULL,
    intimation_date     DATE NOT NULL,
    claim_status        VARCHAR(30)  NOT NULL DEFAULT 'INTIMATED',
                        -- INTIMATED, UNDER_INVESTIGATION, APPROVED, REJECTED, SETTLED, CLOSED
    claimed_amount      NUMERIC(15,2) NOT NULL,
    approved_amount     NUMERIC(15,2),
    settled_amount      NUMERIC(15,2),
    rejection_reason    VARCHAR(500),
    settlement_date     DATE,
    surveyor_name       VARCHAR(100),
    created_at          TIMESTAMP DEFAULT NOW(),
    updated_at          TIMESTAMP DEFAULT NOW()
);
COMMENT ON TABLE claim IS 'Insurance claims filed by customers';
CREATE INDEX idx_claim_policy      ON claim(policy_id);
CREATE INDEX idx_claim_status      ON claim(claim_status);
CREATE INDEX idx_claim_intimation  ON claim(intimation_date);

CREATE TABLE IF NOT EXISTS claim_payment (
    payment_id          SERIAL PRIMARY KEY,
    claim_id            INT NOT NULL REFERENCES claim(claim_id),
    payment_date        DATE NOT NULL,
    payment_amount      NUMERIC(15,2) NOT NULL,
    payment_mode        VARCHAR(30),
    bank_reference      VARCHAR(50),
    created_at          TIMESTAMP DEFAULT NOW()
);
COMMENT ON TABLE claim_payment IS 'Actual payment disbursements for approved claims';

-- ─── Renewal Tracking ───────────────────────────────────────

CREATE TABLE IF NOT EXISTS renewal_notice (
    notice_id           SERIAL PRIMARY KEY,
    policy_id           INT NOT NULL REFERENCES policy(policy_id),
    notice_date         DATE NOT NULL,
    notice_type         VARCHAR(20),  -- EMAIL, SMS, CALL, LETTER
    notice_status       VARCHAR(20),  -- SENT, DELIVERED, FAILED
    response_received   BOOLEAN DEFAULT FALSE,
    response_date       DATE,
    created_at          TIMESTAMP DEFAULT NOW()
);
COMMENT ON TABLE renewal_notice IS 'Renewal reminders sent to customers';

-- ─── Endorsements ───────────────────────────────────────────

CREATE TABLE IF NOT EXISTS endorsement (
    endorsement_id      SERIAL PRIMARY KEY,
    policy_id           INT NOT NULL REFERENCES policy(policy_id),
    endorsement_type    VARCHAR(50) NOT NULL,
                        -- ADDITION, DELETION, MODIFICATION, CANCELLATION
    endorsement_date    DATE NOT NULL,
    description         TEXT,
    premium_impact      NUMERIC(12,2) DEFAULT 0,  -- positive = additional, negative = refund
    approved_by         VARCHAR(100),
    created_at          TIMESTAMP DEFAULT NOW()
);
COMMENT ON TABLE endorsement IS 'Mid-term policy modifications';

-- ─── Reinsurance ────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS reinsurance (
    ri_id               SERIAL PRIMARY KEY,
    policy_id           INT NOT NULL REFERENCES policy(policy_id),
    reinsurer_name      VARCHAR(100) NOT NULL,
    ri_type             VARCHAR(30),  -- FACULTATIVE, TREATY
    ceded_premium       NUMERIC(15,2) NOT NULL,
    ceded_percentage    NUMERIC(5,2),
    effective_date      DATE,
    created_at          TIMESTAMP DEFAULT NOW()
);
COMMENT ON TABLE reinsurance IS 'Reinsurance cession details per policy';

-- ============================================================
--  VIEWS — Pre-built business metrics
-- ============================================================

CREATE OR REPLACE VIEW v_policy_summary AS
SELECT
    p.policy_number,
    p.policy_status,
    p.issue_date,
    p.start_date,
    p.end_date,
    p.sum_insured,
    p.is_renewal,
    pr.product_name,
    pr.product_type,
    c.full_name     AS customer_name,
    c.state         AS customer_state,
    a.agent_name,
    b.branch_name,
    b.state         AS branch_state,
    b.region,
    COALESCE(pp.total_premium, 0) AS total_premium_paid
FROM policy p
JOIN product pr   ON p.product_id  = pr.product_id
JOIN customer c   ON p.customer_id = c.customer_id
LEFT JOIN agent a ON p.agent_id    = a.agent_id
LEFT JOIN branch b ON p.branch_id  = b.branch_id
LEFT JOIN (
    SELECT policy_id, SUM(total_amount) AS total_premium
    FROM policy_premium
    WHERE payment_status = 'PAID'
    GROUP BY policy_id
) pp ON p.policy_id = pp.policy_id;

COMMENT ON VIEW v_policy_summary IS 'Denormalised policy view with customer, product, agent and premium data';

CREATE OR REPLACE VIEW v_claims_summary AS
SELECT
    cl.claim_number,
    cl.claim_status,
    cl.claim_type,
    cl.incident_date,
    cl.intimation_date,
    cl.settlement_date,
    cl.claimed_amount,
    cl.approved_amount,
    cl.settled_amount,
    cl.rejection_reason,
    DATE_PART('day', COALESCE(cl.settlement_date, CURRENT_DATE) - cl.intimation_date) AS days_to_settle,
    p.policy_number,
    pr.product_name,
    pr.product_type,
    c.full_name  AS customer_name,
    c.state      AS customer_state
FROM claim cl
JOIN policy p   ON cl.policy_id  = p.policy_id
JOIN product pr ON p.product_id  = pr.product_id
JOIN customer c ON cl.customer_id = c.customer_id;

COMMENT ON VIEW v_claims_summary IS 'Enriched claims view with policy and customer context';

CREATE OR REPLACE VIEW v_premium_leakage AS
-- Identifies renewal policies where premium dropped vs previous term
SELECT
    curr.policy_number          AS current_policy,
    prev.policy_number          AS previous_policy,
    pr.product_name,
    pr.product_type,
    c.full_name                 AS customer_name,
    c.state,
    b.branch_name,
    b.region,
    prev_pp.total_prev_premium  AS previous_premium,
    curr_pp.total_curr_premium  AS current_premium,
    prev_pp.total_prev_premium - curr_pp.total_curr_premium AS premium_leakage,
    ROUND(
        (prev_pp.total_prev_premium - curr_pp.total_curr_premium)
        / NULLIF(prev_pp.total_prev_premium, 0) * 100, 2
    )                           AS leakage_percentage
FROM policy curr
JOIN policy prev  ON curr.parent_policy_id = prev.policy_id
JOIN product pr   ON curr.product_id        = pr.product_id
JOIN customer c   ON curr.customer_id       = c.customer_id
LEFT JOIN branch b ON curr.branch_id        = b.branch_id
JOIN (
    SELECT policy_id, SUM(premium_amount) AS total_prev_premium
    FROM policy_premium WHERE payment_status = 'PAID'
    GROUP BY policy_id
) prev_pp ON prev.policy_id = prev_pp.policy_id
JOIN (
    SELECT policy_id, SUM(premium_amount) AS total_curr_premium
    FROM policy_premium WHERE payment_status = 'PAID'
    GROUP BY policy_id
) curr_pp ON curr.policy_id = curr_pp.policy_id
WHERE curr.is_renewal = TRUE
  AND curr_pp.total_curr_premium < prev_pp.total_prev_premium;

COMMENT ON VIEW v_premium_leakage IS 'Renewal policies where premium is lower than the previous term (premium leakage)';

-- ============================================================
--  SAMPLE DATA
-- ============================================================

INSERT INTO product (product_code, product_name, product_type) VALUES
  ('MOT-COMP', 'Motor Comprehensive',      'Motor'),
  ('MOT-TP',   'Motor Third Party',        'Motor'),
  ('HLT-IND',  'Individual Health',        'Health'),
  ('HLT-FAM',  'Family Floater Health',    'Health'),
  ('LIF-TERM', 'Term Life',                'Life'),
  ('LIF-ULIP', 'ULIP',                     'Life'),
  ('PROP-HOME','Home Insurance',            'Property'),
  ('TRVL-INT', 'International Travel',     'Travel')
ON CONFLICT DO NOTHING;

INSERT INTO branch (branch_code, branch_name, state, city, region) VALUES
  ('MUM-001', 'Mumbai Central',    'Maharashtra', 'Mumbai',    'West'),
  ('BLR-001', 'Bangalore Main',    'Karnataka',   'Bangalore', 'South'),
  ('DEL-001', 'Delhi CP',          'Delhi',       'New Delhi', 'North'),
  ('CHN-001', 'Chennai Anna Nagar','Tamil Nadu',  'Chennai',   'South'),
  ('HYD-001', 'Hyderabad Banjara', 'Telangana',   'Hyderabad', 'South'),
  ('KOL-001', 'Kolkata Park St',   'West Bengal', 'Kolkata',   'East'),
  ('PUN-001', 'Pune Shivaji Nagar','Maharashtra', 'Pune',      'West'),
  ('AHM-001', 'Ahmedabad CG Road', 'Gujarat',     'Ahmedabad', 'West')
ON CONFLICT DO NOTHING;
