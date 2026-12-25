-- Synthetic APAC payments ledger. All amounts are integers in the currency's
-- minor unit (SGD/MYR cents; JPY has no minor unit, so 500 means JPY 500).

CREATE TABLE currencies (currency TEXT PRIMARY KEY, decimals INTEGER NOT NULL);

CREATE TABLE rails (
  rail TEXT PRIMARY KEY, currency TEXT NOT NULL, country TEXT NOT NULL,
  supports_disputes INTEGER NOT NULL,
  partner_fee_bps INTEGER NOT NULL            -- contracted partner fee
);

-- How long each clearing account may stay open before it is late.
CREATE TABLE clearing_sla (
  account TEXT NOT NULL, rail TEXT NOT NULL, days INTEGER NOT NULL,
  day_type TEXT NOT NULL CHECK (day_type IN ('business','calendar')),
  PRIMARY KEY (account, rail)
);

-- One row per country and day. biz_idx counts business days so far;
-- weekday_idx does the same but ignores public holidays.
CREATE TABLE calendar (
  country TEXT NOT NULL, day TEXT NOT NULL,
  is_business INTEGER NOT NULL, biz_idx INTEGER NOT NULL,
  is_weekday INTEGER NOT NULL, weekday_idx INTEGER NOT NULL,
  holiday TEXT, PRIMARY KEY (country, day)
);

CREATE TABLE as_of (day TEXT NOT NULL);
CREATE TABLE merchants (business TEXT PRIMARY KEY, name TEXT NOT NULL, country TEXT NOT NULL);

CREATE TABLE payments (
  payment_id TEXT PRIMARY KEY, business TEXT NOT NULL REFERENCES merchants,
  rail TEXT NOT NULL REFERENCES rails, currency TEXT NOT NULL,
  gross_minor INTEGER NOT NULL CHECK (gross_minor > 0),
  merchant_fee_minor INTEGER NOT NULL, captured_on TEXT NOT NULL
);
CREATE TABLE refunds (
  refund_id TEXT PRIMARY KEY, payment_id TEXT NOT NULL REFERENCES payments,
  amount_minor INTEGER NOT NULL, requested_on TEXT NOT NULL
);
CREATE TABLE disputes (
  dispute_id TEXT PRIMARY KEY, payment_id TEXT NOT NULL REFERENCES payments,
  amount_minor INTEGER NOT NULL, opened_on TEXT NOT NULL
);
CREATE TABLE payouts (
  payout_id TEXT PRIMARY KEY, business TEXT NOT NULL, rail TEXT NOT NULL,
  currency TEXT NOT NULL, amount_minor INTEGER NOT NULL, initiated_on TEXT NOT NULL
);
CREATE TABLE payout_items (
  payout_id TEXT NOT NULL REFERENCES payouts, payment_id TEXT NOT NULL REFERENCES payments,
  net_minor INTEGER NOT NULL, PRIMARY KEY (payout_id, payment_id)
);

-- What the payment partners sent us.
CREATE TABLE partner_files (
  file_id TEXT PRIMARY KEY, rail TEXT NOT NULL, file_date TEXT NOT NULL
);
CREATE TABLE partner_lines (
  line_id TEXT PRIMARY KEY, file_id TEXT NOT NULL REFERENCES partner_files,
  reference TEXT NOT NULL, gross_minor INTEGER NOT NULL,
  fee_minor INTEGER NOT NULL, net_minor INTEGER NOT NULL, memo TEXT
);
CREATE TABLE partner_notices (
  notice_id TEXT PRIMARY KEY, received_on TEXT NOT NULL, sender TEXT NOT NULL, body TEXT NOT NULL
);

-- What upstream systems say happened. The ledger should hold exactly one event
-- for each row. clearing_delta_minor is the signed effect on the clearing account.
CREATE TABLE producer_events (
  producer_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, event_date TEXT NOT NULL,
  reference TEXT NOT NULL, clearing_account TEXT NOT NULL, clearing_delta_minor INTEGER NOT NULL
);

-- The ledger: append-only, double entry.
CREATE TABLE ledger_events (
  event_id TEXT PRIMARY KEY, producer_id TEXT NOT NULL,
  event_type TEXT NOT NULL, event_date TEXT NOT NULL
);
CREATE TABLE ledger_entries (
  entry_id INTEGER PRIMARY KEY, event_id TEXT NOT NULL REFERENCES ledger_events,
  account TEXT NOT NULL, is_clearing INTEGER NOT NULL,
  business TEXT NOT NULL, rail TEXT NOT NULL, currency TEXT NOT NULL, reference TEXT NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('debit','credit')),
  amount_minor INTEGER NOT NULL CHECK (typeof(amount_minor) = 'integer' AND amount_minor > 0)
);
CREATE INDEX ix_entries_ref ON ledger_entries (account, reference);
CREATE INDEX ix_entries_event ON ledger_entries (event_id);
CREATE INDEX ix_events_producer ON ledger_events (producer_id);
CREATE INDEX ix_lines_ref ON partner_lines (reference);
CREATE INDEX ix_producer_ref ON producer_events (reference);
