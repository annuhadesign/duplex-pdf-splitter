"""V3 operations store. All actions authorize on the server; no public HPP query."""
from datetime import date, timedelta
from decimal import Decimal
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import streamlit as st
import settings
from hpp_access import identity, hpp_unlocked
from quote_history import account
from operations_roles import actor,roles,can,finance_unlocked
from operations_schema_v4 import migrate
from operations_core import (text, amount, percentage, freeze, final_price, number, today,
                             validate_expiry, expired, next_status, STAGES, CANCELLED)


def require(finance=False, permission=None, admin_pin=False):
    config=st.secrets.to_dict();who=actor(config);rs=roles(config)
    if not who or permission and permission not in rs:
        raise PermissionError('Akses internal tidak diizinkan untuk peran ini.')
    if admin_pin and not hpp_unlocked(config,admin_only=True):
        raise PermissionError('Admin dan PIN HPP diperlukan.')
    if finance and not ('admin' in rs and hpp_unlocked(config,admin_only=True) or finance_unlocked(config)):
        raise PermissionError('Akses keuangan dan PIN diperlukan.')
    return who


@st.cache_resource(ttl=3600, show_spinner=False)
def schema():
    with settings.connect() as c:
        # Separate tables; V2 settings, history, and personal quotes are not altered.
        c.execute('''CREATE TABLE IF NOT EXISTS litnus_v3_customers (
            id bigserial PRIMARY KEY, name text NOT NULL, company text NOT NULL, phone text NOT NULL,
            email text NOT NULL, address text NOT NULL, notes text NOT NULL, active boolean NOT NULL DEFAULT true,
            version int NOT NULL DEFAULT 1, created_at timestamptz NOT NULL DEFAULT now(), created_by text NOT NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS litnus_v3_quotes (
            id bigserial PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now(), created_by text NOT NULL,
            customer_id bigint NOT NULL REFERENCES litnus_v3_customers(id), customer jsonb NOT NULL, spec jsonb NOT NULL,
            tariff_version integer NOT NULL, valid_until date NOT NULL, status text NOT NULL,
            base_unit bigint NOT NULL CHECK(base_unit >= 0), min_unit bigint NOT NULL CHECK(min_unit >= 0),
            hpp_total numeric NOT NULL CHECK(hpp_total >= 0), qty bigint NOT NULL CHECK(qty > 0),
            adjustment bigint NOT NULL CHECK(adjustment >= 0), extra bigint NOT NULL CHECK(extra >= 0),
            shipping bigint CHECK(shipping >= 0), dp_percent numeric NOT NULL, payment_scheme text NOT NULL,
            requested_discount numeric NOT NULL, request_reason text NOT NULL, approved_discount numeric,
            unit bigint, printing bigint, service bigint, total bigint, minimum_dp bigint,
            decision_by text, decision_at timestamptz, decision_note text,
            nonce text NOT NULL UNIQUE)''')
        c.execute('''CREATE TABLE IF NOT EXISTS litnus_v3_orders (
            id bigserial PRIMARY KEY, quote_id bigint NOT NULL UNIQUE REFERENCES litnus_v3_quotes(id),
            created_at timestamptz NOT NULL DEFAULT now(), created_by text NOT NULL, due_date date,
            status text NOT NULL, shipping bigint CHECK(shipping >= 0), completed_at timestamptz,
            version integer NOT NULL DEFAULT 1)''')
        c.execute('''CREATE TABLE IF NOT EXISTS litnus_v3_payments (
            id bigserial PRIMARY KEY, order_id bigint NOT NULL REFERENCES litnus_v3_orders(id),
            paid_at timestamptz NOT NULL DEFAULT now(), actor text NOT NULL, amount bigint NOT NULL CHECK(amount > 0),
            method text NOT NULL, reference text NOT NULL, nonce text NOT NULL UNIQUE)''')
        c.execute('''CREATE TABLE IF NOT EXISTS litnus_v3_events (
            id bigserial PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now(), actor text NOT NULL,
            entity text NOT NULL, entity_id bigint NOT NULL, action text NOT NULL, note text NOT NULL)''')
        c.execute('CREATE INDEX IF NOT EXISTS litnus_v3_customer_name ON litnus_v3_customers (lower(name))')
        c.execute('CREATE INDEX IF NOT EXISTS litnus_v3_payment_order ON litnus_v3_payments(order_id)')
        c.execute('CREATE INDEX IF NOT EXISTS litnus_v3_events_entity ON litnus_v3_events(entity,entity_id,id DESC)')
        migrate(c)
    return True


def event(c,who,entity,i,action,note=''):
    c.execute('INSERT INTO litnus_v3_events(actor,entity,entity_id,action,note) VALUES (%s,%s,%s,%s,%s)',(who,entity,i,action,note))


def customers(search='', include_archived=False, limit=200):
    require(permission="marketing")
    query = '%'+text(search,'Pencarian',200).lower()+'%'
    with settings.connect() as c, c.cursor(row_factory=dict_row) as cur:
        return cur.execute('''SELECT id,name,company,phone,email,address,notes,active,version,created_at
            FROM litnus_v3_customers WHERE (%s OR active) AND
            (lower(name) LIKE %s OR lower(company) LIKE %s OR lower(phone) LIKE %s OR lower(email) LIKE %s)
            ORDER BY name,id LIMIT %s''',(include_archived,query,query,query,query,min(500,max(1,int(limit))))).fetchall()


def save_customer(fields, customer_id=None, version=None):
    who = require(permission="marketing")
    v = tuple(text(fields.get(k,''),k,lim,required=k=='name') for k,lim in
              [('name',150),('company',150),('phone',50),('email',160),('address',700),('notes',1000)])
    if v[3] and '@' not in v[3]:
        raise ValueError('Format email pelanggan belum valid.')
    with settings.connect() as c:
        if customer_id is None:
            i = c.execute('INSERT INTO litnus_v3_customers(name,company,phone,email,address,notes,created_by) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id',(*v,who)).fetchone()[0]
            event(c,who,'customer',i,'created')
        else:
            row=c.execute('UPDATE litnus_v3_customers SET name=%s,company=%s,phone=%s,email=%s,address=%s,notes=%s,version=version+1 WHERE id=%s AND version=%s AND active RETURNING id',(*v,customer_id,version)).fetchone()
            if not row: raise ValueError('Pelanggan telah diubah atau diarsipkan. Muat ulang.')
            i=row[0];event(c,who,'customer',i,'updated')
    return i


def customer_history(i):
    require(permission="marketing")
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute('''SELECT q.id AS quote_id,q.created_at,q.spec->>'title' AS title,q.status AS quote_status,q.total,
            o.id AS order_id,o.status AS order_status FROM litnus_v3_quotes q LEFT JOIN litnus_v3_orders o ON o.quote_id=q.id
            WHERE q.customer_id=%s ORDER BY q.id DESC LIMIT 50''',(i,)).fetchall()


def set_customer_active(i, version, active):
    who=require(permission="marketing")
    with settings.connect() as c:
        row=c.execute('UPDATE litnus_v3_customers SET active=%s,version=version+1 WHERE id=%s AND version=%s RETURNING id',(bool(active),i,version)).fetchone()
        if not row: raise ValueError('Data sudah berubah. Muat ulang.')
        event(c,who,'customer',i,'activated' if active else 'archived')


def create_quote(customer_id,spec,result,tariff_version,dp_percent,shipping_fee,extra_fee,payment_scheme,requested,reason,valid_until,nonce):
    who=require(permission="marketing"); spec,b=freeze(spec,result,dp_percent,shipping_fee,extra_fee,payment_scheme)
    requested=percentage(requested); reason=text(reason,'Alasan permintaan diskon',800,required=bool(requested))
    validate_expiry(valid_until); nonce=text(nonce,'ID permintaan',80,True)
    status='Menunggu persetujuan' if requested else 'Disetujui'
    price=None if requested else final_price(b,0)
    with settings.connect() as c, c.cursor(row_factory=dict_row) as cur:
        prev=cur.execute('SELECT id,created_by FROM litnus_v3_quotes WHERE nonce=%s',(nonce,)).fetchone()
        if prev:
            if prev['created_by']!=who: raise PermissionError('Permintaan tidak valid.')
            return prev['id']
        # Lock settings row so a stale/current-race cannot silently produce a quote at another tariff version.
        active=cur.execute('SELECT version FROM litnus_settings WHERE id=1 FOR SHARE').fetchone()
        if not active or active['version']!=tariff_version:
            raise ValueError('Tarif baru tersedia. Muat ulang dan hitung kembali sebelum menyimpan.')
        customer=cur.execute('SELECT name,company,phone,email,address FROM litnus_v3_customers WHERE id=%s AND active FOR SHARE',(customer_id,)).fetchone()
        if not customer: raise ValueError('Pelanggan tidak aktif atau tidak ditemukan.')
        row=cur.execute('''INSERT INTO litnus_v3_quotes(created_by,customer_id,customer,spec,tariff_version,valid_until,status,
            base_unit,min_unit,hpp_total,qty,adjustment,extra,shipping,dp_percent,payment_scheme,requested_discount,request_reason,
            approved_discount,unit,printing,service,total,minimum_dp,nonce)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(nonce) DO NOTHING RETURNING id''', (who,customer_id,Jsonb(customer),Jsonb(spec),tariff_version,valid_until,status,
            b['base_unit'],b['floor'],b['hpp_total'],b['qty'],b['adjustment'],b['extra'],b['shipping'],b['dp_percent'],b['payment_scheme'],requested,reason,
            price['percent'] if price else None,price['unit'] if price else None,price['printing'] if price else None,price['service'] if price else None,price['total'] if price else None,price['dp'] if price else None,nonce)).fetchone()
        if row:
            i=row['id'];event(c,who,'quote',i,'requested' if requested else 'approved_auto');return i
        prev=cur.execute('SELECT id,created_by FROM litnus_v3_quotes WHERE nonce=%s',(nonce,)).fetchone()
        if not prev or prev['created_by']!=who: raise PermissionError('Permintaan tidak valid.')
        return prev['id']


# Explicit public projections: no min_unit, hpp_total, or margin ever returned from these queries.
QUOTE_PUBLIC = '''q.id,q.created_at,q.created_by,q.customer_id,q.customer,q.spec,q.tariff_version,q.valid_until,q.status,
 q.base_unit,q.qty,q.adjustment,q.extra,q.shipping,q.dp_percent,q.payment_scheme,q.requested_discount,q.request_reason,
 q.approved_discount,q.unit,q.printing,q.service,q.total,q.minimum_dp,q.decision_note'''


def quotes(status='Semua',search='',limit=150):
    require(permission="marketing");search='%'+text(search,'Pencarian',200).lower()+'%'
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute(f'''SELECT {QUOTE_PUBLIC},o.id AS order_id FROM litnus_v3_quotes q
            LEFT JOIN litnus_v3_orders o ON o.quote_id=q.id
            WHERE (%s='Semua' OR q.status=%s) AND (lower(q.customer->>'name') LIKE %s OR lower(q.spec->>'title') LIKE %s OR ('PLQ-'||lpad(q.id::text,7,'0')) ILIKE %s)
            ORDER BY q.id DESC LIMIT %s''',(status,status,search,search,search,min(300,max(1,int(limit))))).fetchall()


def decide(i,approve,percent,note):
    who=require(admin_pin=True);note=text(note,'Catatan keputusan',800,True)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        q=cur.execute('SELECT * FROM litnus_v3_quotes WHERE id=%s FOR UPDATE',(i,)).fetchone()
        if not q or q['status']!='Menunggu persetujuan':raise ValueError('Pengajuan sudah diproses.')
        if not approve:
            cur.execute("UPDATE litnus_v3_quotes SET status='Ditolak',decision_by=%s,decision_at=now(),decision_note=%s WHERE id=%s",(who,note,i))
            event(c,who,'quote',i,'rejected',note);return
        active=cur.execute('SELECT version FROM litnus_settings WHERE id=1 FOR SHARE').fetchone()
        if expired(q['valid_until']) or not active or active['version']!=q['tariff_version']:
            raise ValueError('Penawaran kedaluwarsa atau tarif berubah. Buat penawaran baru.')
        pct=percentage(percent)
        if pct>q['requested_discount']:raise ValueError('Persetujuan tidak boleh melebihi permintaan.')
        price=final_price(dict(base_unit=q['base_unit'],floor=q['min_unit'],qty=q['qty'],adjustment=q['adjustment'],extra=q['extra'],shipping=q['shipping'],dp_percent=q['dp_percent'],payment_scheme=q['payment_scheme']),pct)
        cur.execute("""UPDATE litnus_v3_quotes SET status='Disetujui',approved_discount=%s,unit=%s,printing=%s,service=%s,total=%s,minimum_dp=%s,
            decision_by=%s,decision_at=now(),decision_note=%s WHERE id=%s""",(price['percent'],price['unit'],price['printing'],price['service'],price['total'],price['dp'],who,note,i))
        event(c,who,'quote',i,'approved',note)


def quote_private(i):
    require(admin_pin=True)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute('SELECT hpp_total,min_unit,qty,base_unit FROM litnus_v3_quotes WHERE id=%s',(i,)).fetchone()


def convert(i,due_date,payment_due=None):
    who=require(permission="marketing")
    if due_date and (not isinstance(due_date,date) or due_date<today()):raise ValueError('Target selesai tidak boleh di masa lalu.')
    if payment_due and (not isinstance(payment_due,date) or payment_due<today()):raise ValueError('Jatuh tempo tidak boleh di masa lalu.')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        q=cur.execute('SELECT status,valid_until,shipping FROM litnus_v3_quotes WHERE id=%s FOR UPDATE',(i,)).fetchone()
        if not q:raise ValueError('Penawaran tidak ditemukan.')
        if q['status']=='Dipesan':
            old=cur.execute('SELECT id FROM litnus_v3_orders WHERE quote_id=%s',(i,)).fetchone()
            return old['id']
        if q['status']!='Disetujui' or expired(q['valid_until']):raise ValueError('Hanya penawaran disetujui dan belum kedaluwarsa yang bisa menjadi pesanan.')
        oid=cur.execute('INSERT INTO litnus_v3_orders(quote_id,created_by,due_date,status,shipping,payment_due) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id',(i,who,due_date,STAGES[0],q['shipping'],payment_due)).fetchone()['id']
        cur.execute("UPDATE litnus_v3_quotes SET status='Dipesan' WHERE id=%s",(i,))
        event(c,who,'order',oid,'created',f'Penawaran {number(i,"PLQ")}');return oid


ORDER_PUBLIC = '''o.id,o.quote_id,o.status,o.version,o.due_date,o.payment_due,o.created_at,o.completed_at,o.shipping,
 q.customer,q.spec,q.qty,q.service,q.printing,q.unit,q.minimum_dp,q.payment_scheme,q.adjustment,q.extra,
 COALESCE(p.paid,0) AS paid'''


ORDER_PRODUCTION = """o.id,o.quote_id,o.status,o.version,o.due_date,o.created_at,o.completed_at,
    jsonb_build_object('name',q.customer->>'name','phone',q.customer->>'phone','address',q.customer->>'address') AS customer,
    q.spec,q.qty,(o.shipping IS NOT NULL) AS shipping_known,
    CASE WHEN q.payment_scheme='Bayar penuh di awal' THEN o.shipping IS NOT NULL AND COALESCE(p.paid,0)>=q.service+o.shipping
        ELSE COALESCE(p.paid,0)>=q.minimum_dp END AS can_start,
    o.shipping IS NOT NULL AND COALESCE(p.paid,0)>=q.service+o.shipping AS can_finish"""


def orders(status='Semua',search='',limit=150):
    require(); rs=roles(); projection=ORDER_PUBLIC if rs.intersection({'marketing','finance'}) else ORDER_PRODUCTION
    search='%'+text(search,'Pencarian',200).lower()+'%'
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute(f'''SELECT {projection} FROM litnus_v3_orders o JOIN litnus_v3_quotes q ON q.id=o.quote_id
            LEFT JOIN LATERAL (SELECT sum(signed_amount) paid FROM litnus_v4_ledger WHERE order_id=o.id) p ON true
            WHERE (%s='Semua' OR o.status=%s) AND (lower(q.customer->>'name') LIKE %s OR lower(q.spec->>'title') LIKE %s OR ('PLO-'||lpad(o.id::text,7,'0')) ILIKE %s)
            ORDER BY o.id DESC LIMIT %s''',(status,status,search,search,search,min(300,max(1,int(limit))))).fetchall()


def _order_locked(cur,i,version):
    row=cur.execute('''SELECT o.*,q.service,q.minimum_dp,q.payment_scheme FROM litnus_v3_orders o JOIN litnus_v3_quotes q ON q.id=o.quote_id WHERE o.id=%s FOR UPDATE OF o''',(i,)).fetchone()
    if not row or row['version']!=version:raise ValueError('Pesanan telah berubah. Muat ulang.')
    row['paid']=cur.execute('SELECT COALESCE(sum(signed_amount),0) paid FROM litnus_v4_ledger WHERE order_id=%s',(i,)).fetchone()['paid']
    return row


def confirm_shipping(i,version,shipping):
    rs=roles(); who=require(permission='marketing') if 'marketing' in rs else require(finance=True);shipping=amount(shipping,'Ongkir')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        o=_order_locked(cur,i,version)
        if o['shipping'] is not None or o['status'] in (STAGES[-1],CANCELLED):raise ValueError('Ongkir sudah ditetapkan atau pesanan ditutup.')
        amount(o['service']+shipping,'Total tagihan')
        cur.execute('UPDATE litnus_v3_orders SET shipping=%s,version=version+1 WHERE id=%s',(shipping,i))
        event(c,who,'order',i,'shipping_confirmed',str(shipping))


def payment(i,version,value,method,reference,nonce):
    who=require(finance=True);value=amount(value,'Pembayaran');method=text(method,'Metode bayar',60,True);reference=text(reference,'Referensi pembayaran',200,True);nonce=text(nonce,'ID pembayaran',80,True)
    if not value:raise ValueError('Pembayaran harus lebih dari nol.')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        old=cur.execute('SELECT id,order_id,actor FROM litnus_v3_payments WHERE nonce=%s',(nonce,)).fetchone()
        if old:
            if old['order_id']!=i or old['actor']!=who:raise PermissionError('ID pembayaran tidak valid.')
            return old['id']
        o=_order_locked(cur,i,version)
        if o['status'] in (STAGES[-1],CANCELLED) or value>o['service']+(o['shipping'] or 0)-o['paid']:
            raise ValueError('Nominal melebihi tagihan yang diketahui atau pesanan ditutup.')
        p=cur.execute('INSERT INTO litnus_v3_payments(order_id,actor,amount,method,reference,nonce) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id',(i,who,value,method,reference,nonce)).fetchone()['id']
        cur.execute('UPDATE litnus_v3_orders SET version=version+1 WHERE id=%s',(i,));event(c,who,'order',i,'payment_recorded',f'Pembayaran {p}');return p


def move(i,version,desired,note=''):
    who=require(admin_pin=True) if desired==CANCELLED else require(permission='production');note=text(note,'Catatan status',800,required=desired==CANCELLED)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        o=_order_locked(cur,i,version)
        if desired==CANCELLED:
            if o['status'] in (STAGES[-1],CANCELLED) or o['paid']!=0:raise ValueError('Pembatalan hanya untuk pesanan aktif dengan saldo pembayaran neto nol. Catat refund/koreksi terlebih dahulu.')
        else:
            required=o['service']+(o['shipping'] or 0) if o['payment_scheme']=='Bayar penuh di awal' else o['minimum_dp']
            if o['paid']<required:raise ValueError('Pembayaran awal belum memenuhi syarat produksi.')
            next_status(o['status'],desired,paid=o['paid'],minimum_dp=o['minimum_dp'],service=o['service'],shipping=o['shipping'],payment_scheme=o['payment_scheme'])
        cur.execute('UPDATE litnus_v3_orders SET status=%s,version=version+1,completed_at=CASE WHEN %s THEN now() ELSE NULL END WHERE id=%s',(desired,desired==STAGES[-1],i))
        event(c,who,'order',i,desired,note)


def order_history(i):
    require();all_notes=bool(roles().intersection({'marketing','finance'}))
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute("SELECT created_at,action,CASE WHEN %s OR action=ANY(%s) THEN note ELSE '' END AS note FROM litnus_v3_events WHERE entity='order' AND entity_id=%s ORDER BY id DESC LIMIT 100",(all_notes,list(STAGES),i)).fetchall()


def payments(i):
    require(finance=True)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute('SELECT recorded_at AS paid_at,signed_amount AS amount,method,reference,kind,payment_id,id,reason FROM litnus_v4_ledger WHERE order_id=%s ORDER BY recorded_at DESC,id DESC',(i,)).fetchall()


def dashboard(month):
    require(admin_pin=True)
    start=date(month.year,month.month,1);end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        data=cur.execute('''SELECT count(*) orders,COALESCE(sum(q.printing),0) printing,COALESCE(sum(q.hpp_total),0) hpp,
            COALESCE(sum(q.service+COALESCE(o.shipping,0)),0) billed,
            COALESCE(sum(greatest(q.service+COALESCE(o.shipping,0)-COALESCE(p.paid,0),0)),0) outstanding,
            count(*) FILTER (WHERE o.shipping IS NULL) unknown_shipping
            FROM litnus_v3_orders o JOIN litnus_v3_quotes q ON q.id=o.quote_id
            LEFT JOIN LATERAL (SELECT sum(signed_amount) paid FROM litnus_v4_ledger WHERE order_id=o.id) p ON true
            WHERE o.status<>%s AND (o.created_at AT TIME ZONE 'Asia/Jakarta')::date >= %s AND (o.created_at AT TIME ZONE 'Asia/Jakarta')::date < %s''',(CANCELLED,start,end)).fetchone()
        cash=cur.execute('''SELECT COALESCE(sum(signed_amount),0) paid FROM litnus_v4_ledger WHERE
            (recorded_at AT TIME ZONE 'Asia/Jakarta')::date >= %s AND (recorded_at AT TIME ZONE 'Asia/Jakarta')::date < %s''',(start,end)).fetchone()['paid']
        done=cur.execute('''SELECT count(*) count,COALESCE(sum(q.printing),0) printing,COALESCE(sum(q.hpp_total),0) hpp
            FROM litnus_v3_orders o JOIN litnus_v3_quotes q ON q.id=o.quote_id WHERE o.status=%s AND
            (o.completed_at AT TIME ZONE 'Asia/Jakarta')::date >= %s AND (o.completed_at AT TIME ZONE 'Asia/Jakarta')::date < %s''',(STAGES[-1],start,end)).fetchone()
        stages=cur.execute('''SELECT status,count(*) count FROM litnus_v3_orders WHERE
            (created_at AT TIME ZONE 'Asia/Jakarta')::date >= %s AND (created_at AT TIME ZONE 'Asia/Jakarta')::date < %s GROUP BY status''',(start,end)).fetchall()
    return dict(cohort=data,cash=cash,completed=done,stages=stages)
