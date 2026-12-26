"""Additive V4 migration and immutable ledger view."""


def migrate(c):
    c.execute('ALTER TABLE litnus_v3_orders ADD COLUMN IF NOT EXISTS payment_due date')
    c.execute('''CREATE TABLE IF NOT EXISTS litnus_v4_adjustments (
        id bigserial PRIMARY KEY, order_id bigint NOT NULL REFERENCES litnus_v3_orders(id),
        payment_id bigint NOT NULL REFERENCES litnus_v3_payments(id),
        created_at timestamptz NOT NULL DEFAULT now(), actor text NOT NULL,
        amount bigint NOT NULL CHECK(amount > 0), kind text NOT NULL CHECK(kind IN ('Refund','Koreksi')),
        reason text NOT NULL, reference text NOT NULL, nonce text NOT NULL UNIQUE)''')
    c.execute('CREATE INDEX IF NOT EXISTS litnus_v4_adjustment_order ON litnus_v4_adjustments(order_id)')
    c.execute('CREATE INDEX IF NOT EXISTS litnus_v4_adjustment_payment ON litnus_v4_adjustments(payment_id)')
    c.execute('''CREATE OR REPLACE VIEW litnus_v4_ledger AS
        SELECT id,order_id,paid_at AS recorded_at,actor,amount AS signed_amount,'Penerimaan'::text AS kind,method,reference,id AS payment_id,''::text AS reason
        FROM litnus_v3_payments
        UNION ALL SELECT id,order_id,created_at,actor,-amount,kind,''::text,reference,payment_id,reason FROM litnus_v4_adjustments''')
    c.execute('''CREATE TABLE IF NOT EXISTS litnus_v4_stock (
        id bigserial PRIMARY KEY, name text NOT NULL, category text NOT NULL, unit text NOT NULL,
        minimum numeric(18,3) NOT NULL CHECK(minimum>=0), active boolean NOT NULL DEFAULT true,
        version int NOT NULL DEFAULT 1, created_at timestamptz NOT NULL DEFAULT now(), created_by text NOT NULL)''')
    c.execute('CREATE UNIQUE INDEX IF NOT EXISTS litnus_v4_stock_unique ON litnus_v4_stock(lower(name),lower(unit))')
    c.execute('''CREATE TABLE IF NOT EXISTS litnus_v4_stock_moves (
        id bigserial PRIMARY KEY,item_id bigint NOT NULL REFERENCES litnus_v4_stock(id),
        order_id bigint REFERENCES litnus_v3_orders(id), created_at timestamptz NOT NULL DEFAULT now(),
        actor text NOT NULL, delta numeric(18,3) NOT NULL CHECK(delta<>0), reason text NOT NULL, nonce text NOT NULL UNIQUE)''')
    c.execute('CREATE INDEX IF NOT EXISTS litnus_v4_stock_moves_item ON litnus_v4_stock_moves(item_id)')
    c.execute('''CREATE TABLE IF NOT EXISTS litnus_v4_targets (
        month date NOT NULL, email text NOT NULL, target bigint NOT NULL CHECK(target>=0),
        updated_at timestamptz NOT NULL DEFAULT now(), actor text NOT NULL, PRIMARY KEY(month,email))''')
