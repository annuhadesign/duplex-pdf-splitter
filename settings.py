"""Versioned PostgreSQL configuration. Secrets and business tariffs never in repo."""
import psycopg
from psycopg.types.json import Jsonb
import streamlit as st
from production_costs import COST_KEY, get_costs, validate_costs
from pricing import PRICING_KEY, validate_pricing, calculate_margin, number, get_policy
from catalog import PAGE_SIZES, available, package_options

DEFAULT = {PRICING_KEY: {}, COST_KEY: {}, 'simplex': None, 'hardcover': None, 'dp': None}


def connect():
    return psycopg.connect(st.secrets['database']['url'], connect_timeout=10)

@st.cache_resource(ttl=3600, show_spinner=False)
def ensure_schema():
    with connect() as c:
        c.execute('CREATE TABLE IF NOT EXISTS litnus_settings (id integer PRIMARY KEY, version integer NOT NULL, data jsonb NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS litnus_history (id bigserial PRIMARY KEY, created_at timestamptz DEFAULT now(), actor text NOT NULL, reason text NOT NULL, old_data jsonb NOT NULL, new_data jsonb NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS litnus_pin_attempt (actor text PRIMARY KEY, attempts integer NOT NULL, until_epoch numeric NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS litnus_access_log (id bigserial PRIMARY KEY, created_at timestamptz DEFAULT now(), actor text NOT NULL, event text NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS litnus_quotes (id bigserial PRIMARY KEY, created_at timestamptz DEFAULT now(), actor text NOT NULL, title text NOT NULL, spec jsonb NOT NULL, total bigint NOT NULL, tariff_version integer NOT NULL)')
        c.execute('INSERT INTO litnus_settings VALUES (1,1,%s) ON CONFLICT DO NOTHING', (Jsonb(DEFAULT),))
    return True

def setup():
    return ensure_schema()

@st.cache_data(ttl=30, show_spinner=False)
def read_cached():
    with connect() as c:
        return c.execute('SELECT version,data FROM litnus_settings WHERE id=1').fetchone()

def read():
    return read_cached()

def save(data, version, reason):
    from hpp_access import hpp_unlocked
    if not hpp_unlocked(st.secrets.to_dict(), admin_only=True):
        raise PermissionError('Akses admin dan PIN diperlukan.')
    validate(data)
    # Remove obsolete fixed price matrix from the active record; historical record is retained.
    data = dict(data)
    for key in ('prices','tiers','finishing_step','finishing_discount','finishing_cap'):
        data.pop(key, None)
    with connect() as c:
        old = c.execute('SELECT version,data FROM litnus_settings WHERE id=1 FOR UPDATE').fetchone()
        if old[0] != version:
            read_cached.clear()
            raise ValueError('Harga sudah diubah admin lain. Muat ulang sebelum menyimpan.')
        c.execute('UPDATE litnus_settings SET version=version+1,data=%s WHERE id=1', (Jsonb(data),))
        c.execute('INSERT INTO litnus_history(actor,reason,old_data,new_data) VALUES (%s,%s,%s,%s)', (st.user['email'], reason, Jsonb(old[1]), Jsonb(data)))
    read_cached.clear()

def validate(d):
    validate_pricing(d)
    costs = get_costs(d)
    validate_costs(costs)
    if not 0 <= number(d.get('dp'), 'DP') <= 100:
        raise ValueError('DP harus 0–100%.')
    minimum = number(get_policy(d)['minimum_margin_pct'], 'Margin minimum')
    for name, row in costs['catalog']['bindings'].items():
        if not row['active']:
            continue
        for size, sale in row['sale_overrides'].items():
            cost = row['rates'].get(size)
            if sale is not None and (cost is None or number(sale, 'Tarif jual jilid') < number(cost, 'HPP jilid') / (1-minimum/100)):
                raise ValueError(f'Tarif jual khusus {name} / {size} belum memenuhi aturan harga.')
    if not any(available(costs, 'papers', size) and package_options(costs, size) for size in PAGE_SIZES):
        raise ValueError('Siapkan setidaknya satu ukuran dengan kertas dan finishing lengkap.')

def ready(d):
    try:
        validate(d)
        return True
    except (ValueError, TypeError, KeyError, AttributeError):
        return False

def calculate(d, size, paper, mode, binding, qty, color, bw, override=None, **kwargs):
    return calculate_margin(d, size, paper, mode, binding, qty, color, bw, override, **kwargs)
