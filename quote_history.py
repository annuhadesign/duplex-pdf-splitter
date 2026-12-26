"""Explicitly saved public quote snapshots, scoped to the authenticated Google account."""
import time
import streamlit as st
from psycopg.types.json import Jsonb


def account():
    u = st.user
    if not u.get('is_logged_in', False) or u.get('email_verified') is not True or not u.get('sub') or not u.get('email'):
        return None
    try:
        if u.get('exp') is not None and float(u['exp']) <= time.time():
            return None
    except (TypeError, ValueError):
        return None
    return f"{u['sub']}:{u['email'].strip().lower()}"


PUBLIC_KEYS = ('size', 'orientation', 'paper', 'mode', 'binding', 'cover', 'lamination',
               'package', 'qty', 'color', 'bw', 'customer', 'special_discount_pct',
               'unit', 'subtotal', 'title')


def save_quote(spec, total, version):
    from settings import connect
    who = account()
    if not who:
        raise PermissionError('Masuk dengan Google untuk menyimpan penawaran.')
    safe = {k: spec[k] for k in PUBLIC_KEYS if k in spec}
    with connect() as c:
        row = c.execute('INSERT INTO litnus_quotes(actor,title,spec,total,tariff_version) VALUES (%s,%s,%s,%s,%s) RETURNING id',
                         (who, str(safe.get('title','Cetak buku'))[:200], Jsonb(safe), int(total), int(version))).fetchone()
    return row[0]


def list_quotes():
    from settings import connect
    who = account()
    if not who:
        return []
    with connect() as c:
        return c.execute('SELECT id,created_at,title,spec,total,tariff_version FROM litnus_quotes WHERE actor=%s ORDER BY id DESC LIMIT 50', (who,)).fetchall()
