"""V4 transactions, stock, targets and reminders. All writes use row locks/audit."""
from datetime import date,timedelta
from decimal import Decimal
from psycopg.rows import dict_row
import streamlit as st
import settings
import operations as op
from operations_roles import roles,emails
from operations_core import amount,decimal,text,STAGES,CANCELLED,today,number


def correction_candidates(order_id):
    op.require(finance=True)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute('''SELECT p.id,p.paid_at,p.amount,p.method,p.reference,
            p.amount-COALESCE(a.adjusted,0) AS remaining FROM litnus_v3_payments p
            LEFT JOIN LATERAL (SELECT sum(amount) adjusted FROM litnus_v4_adjustments WHERE payment_id=p.id) a ON true
            WHERE p.order_id=%s ORDER BY p.id DESC''',(order_id,)).fetchall()


def adjust_payment(i,version,payment_id,value,kind,reason,reference,nonce):
    who=op.require(finance=True);value=amount(value,'Nominal');reason=text(reason,'Alasan',800,True);reference=text(reference,'Referensi',200,True);nonce=text(nonce,'ID koreksi',80,True)
    if not value or kind not in ('Refund','Koreksi'):raise ValueError('Nominal dan jenis koreksi tidak valid.')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        prior=cur.execute('SELECT id,actor,order_id,payment_id FROM litnus_v4_adjustments WHERE nonce=%s',(nonce,)).fetchone()
        if prior:
            if (prior['actor'],prior['order_id'],prior['payment_id'])!=(who,i,payment_id):raise PermissionError('Permintaan tidak valid.')
            return prior['id']
        o=op._order_locked(cur,i,version)
        if o['status'] in (STAGES[-1],CANCELLED):raise ValueError('Pesanan ditutup. Admin perlu membuka kembali pesanan selesai sebelum koreksi.')
        p=cur.execute('SELECT amount FROM litnus_v3_payments WHERE id=%s AND order_id=%s',(payment_id,i)).fetchone()
        if not p:raise ValueError('Pembayaran tidak ditemukan pada pesanan ini.')
        adjusted=cur.execute('SELECT COALESCE(sum(amount),0) n FROM litnus_v4_adjustments WHERE payment_id=%s',(payment_id,)).fetchone()['n']
        if value>p['amount']-adjusted or value>o['paid']:raise ValueError('Koreksi/refund melebihi saldo pembayaran yang belum dibalik.')
        row=cur.execute('''INSERT INTO litnus_v4_adjustments(order_id,payment_id,actor,amount,kind,reason,reference,nonce)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id''',(i,payment_id,who,value,kind,reason,reference,nonce)).fetchone()
        cur.execute('UPDATE litnus_v3_orders SET version=version+1 WHERE id=%s',(i,))
        op.event(c,who,'order',i,'refund_recorded' if kind=='Refund' else 'payment_corrected',f'{kind} #{row["id"]}; {reason}')
        return row['id']


def reopen(i,version,reason):
    who=op.require(admin_pin=True);reason=text(reason,'Alasan buka kembali',800,True)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        o=op._order_locked(cur,i,version)
        if o['status']!=STAGES[-1]:raise ValueError('Hanya pesanan selesai bisa dibuka kembali.')
        cur.execute('UPDATE litnus_v3_orders SET status=%s,completed_at=NULL,version=version+1 WHERE id=%s',(STAGES[-2],i))
        op.event(c,who,'order',i,'reopened',reason)


def update_payment_due(i,version,due,reason):
    who=op.require(finance=True);reason=text(reason,'Alasan',800,True)
    if due is not None and not isinstance(due,date):raise ValueError('Tanggal jatuh tempo tidak valid.')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        o=op._order_locked(cur,i,version)
        if o['status'] in (STAGES[-1],CANCELLED):raise ValueError('Pesanan sudah ditutup.')
        cur.execute('UPDATE litnus_v3_orders SET payment_due=%s,version=version+1 WHERE id=%s',(due,i))
        op.event(c,who,'order',i,'payment_due_changed',f'{due or "dihapus"}; {reason}')


def update_shipping(i,version,value,reason):
    who=op.require(finance=True);value=amount(value,'Ongkir');reason=text(reason,'Alasan',800,True)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        o=op._order_locked(cur,i,version)
        if o['status'] in (STAGES[-1],CANCELLED):raise ValueError('Pesanan sudah ditutup.')
        total=amount(o['service']+value,'Tagihan')
        if o['paid']>total:raise ValueError('Ongkir baru membuat pembayaran melebihi tagihan. Catat refund/koreksi terlebih dahulu.')
        cur.execute('UPDATE litnus_v3_orders SET shipping=%s,version=version+1 WHERE id=%s',(value,i))
        op.event(c,who,'order',i,'shipping_corrected',f'{o["shipping"]} → {value}; {reason}')


def document_order(i):
    op.require(finance=True)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        o=cur.execute(f'''SELECT {op.ORDER_PUBLIC} FROM litnus_v3_orders o JOIN litnus_v3_quotes q ON q.id=o.quote_id
          LEFT JOIN LATERAL(SELECT sum(signed_amount) paid FROM litnus_v4_ledger WHERE order_id=o.id)p ON true WHERE o.id=%s''',(i,)).fetchone()
        if not o:raise ValueError('Pesanan tidak ditemukan.')
        ledger=cur.execute('SELECT id,payment_id,recorded_at,signed_amount,kind,method FROM litnus_v4_ledger WHERE order_id=%s ORDER BY recorded_at,id',(i,)).fetchall()
        return o,ledger


CATEGORIES=('Kertas isi','Kertas cover','Toner','Laminasi','Bahan jilid','Lainnya')


def stock_qty(value):
    n=decimal(value,'Kuantitas stok')
    if n<0 or n>Decimal('999999999999999') or n!=n.quantize(Decimal('.001')):raise ValueError('Kuantitas harus nonnegatif, maksimal 3 desimal.')
    return n


STOCK_STATUSES=('Semua','Tersedia','Stok rendah','Stok habis','Diarsipkan')


def stock_summary():
    """Counts across all active materials, not limited to search results."""
    op.require(permission='production')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute("""SELECT count(*) AS active,
            count(*) FILTER(WHERE COALESCE(m.balance,0)=0) AS empty,
            count(*) FILTER(WHERE COALESCE(m.balance,0)>0 AND m.balance<=i.minimum) AS low
            FROM litnus_v4_stock i LEFT JOIN LATERAL(
            SELECT sum(delta) balance FROM litnus_v4_stock_moves WHERE item_id=i.id
            )m ON true WHERE i.active""").fetchone()


def stock_list(search='',archived=False,category=None,status='Semua'):
    op.require(permission='production');s='%'+text(search,'Pencarian',200).lower()+'%'
    if category is not None and category not in CATEGORIES:raise ValueError('Kategori tidak dikenali.')
    if status not in STOCK_STATUSES:raise ValueError('Status stok tidak dikenali.')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute("""SELECT i.*,COALESCE(m.balance,0) balance FROM litnus_v4_stock i
          LEFT JOIN LATERAL(SELECT sum(delta) balance FROM litnus_v4_stock_moves WHERE item_id=i.id)m ON true
          WHERE (%s OR i.active) AND (lower(i.name) LIKE %s OR lower(i.unit) LIKE %s)
            AND (%s::text IS NULL OR i.category=%s)
            AND CASE %s
              WHEN 'Tersedia' THEN i.active AND COALESCE(m.balance,0)>i.minimum
              WHEN 'Stok rendah' THEN i.active AND COALESCE(m.balance,0)>0 AND m.balance<=i.minimum
              WHEN 'Stok habis' THEN i.active AND COALESCE(m.balance,0)=0
              WHEN 'Diarsipkan' THEN NOT i.active
              ELSE true END
          ORDER BY i.active DESC,i.name,i.id LIMIT 500""",(archived or status=='Diarsipkan',s,s,category,category,status)).fetchall()


def save_stock(name,category,unit,minimum,item_id=None,version=None):
    who=op.require(permission='production');name=text(name,'Nama bahan',150,True);unit=text(unit,'Satuan',50,True);minimum=stock_qty(minimum)
    if category not in CATEGORIES:raise ValueError('Kategori tidak dikenali.')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        if item_id is None:
            row=cur.execute('''INSERT INTO litnus_v4_stock(name,category,unit,minimum,created_by) VALUES(%s,%s,%s,%s,%s)
              ON CONFLICT DO NOTHING RETURNING id''',(name,category,unit,minimum,who)).fetchone()
            if not row:raise ValueError('Nama dan satuan sudah terdaftar.')
            i=row['id'];op.event(c,who,'stock',i,'created');return i
        row=cur.execute('SELECT * FROM litnus_v4_stock WHERE id=%s FOR UPDATE',(item_id,)).fetchone()
        if not row or row['version']!=version or not row['active']:raise ValueError('Data bahan telah berubah.')
        if row['unit']!=unit and cur.execute('SELECT 1 FROM litnus_v4_stock_moves WHERE item_id=%s LIMIT 1',(item_id,)).fetchone():raise ValueError('Satuan tidak boleh diubah setelah ada pergerakan.')
        if cur.execute('SELECT 1 FROM litnus_v4_stock WHERE lower(name)=lower(%s) AND lower(unit)=lower(%s) AND id<>%s',(name,unit,item_id)).fetchone():raise ValueError('Nama dan satuan sudah terdaftar.')
        cur.execute('UPDATE litnus_v4_stock SET name=%s,category=%s,unit=%s,minimum=%s,version=version+1 WHERE id=%s',(name,category,unit,minimum,item_id))
        op.event(c,who,'stock',item_id,'updated');return item_id


def archive_stock(i,version,active):
    who=op.require(permission='production')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        row=cur.execute('SELECT version FROM litnus_v4_stock WHERE id=%s FOR UPDATE',(i,)).fetchone()
        if not row or row['version']!=version:raise ValueError('Data bahan berubah.')
        balance=cur.execute('SELECT COALESCE(sum(delta),0) n FROM litnus_v4_stock_moves WHERE item_id=%s',(i,)).fetchone()['n']
        if not active and balance!=0:raise ValueError('Arsip hanya ketika stok bernilai nol.')
        cur.execute('UPDATE litnus_v4_stock SET active=%s,version=version+1 WHERE id=%s',(bool(active),i));op.event(c,who,'stock',i,'activated' if active else 'archived')


def stock_move(i,version,value,direction,reason,order_id,nonce):
    who=op.require(permission='production');value=stock_qty(value);reason=text(reason,'Alasan',800,True);nonce=text(nonce,'ID pergerakan',80,True)
    if not value or direction not in ('Masuk','Keluar'):raise ValueError('Kuantitas dan arah pergerakan tidak valid.')
    delta=value if direction=='Masuk' else -value
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        previous=cur.execute('SELECT id,actor,item_id FROM litnus_v4_stock_moves WHERE nonce=%s',(nonce,)).fetchone()
        if previous:
            if previous['actor']!=who or previous['item_id']!=i:raise PermissionError('Permintaan pergerakan tidak valid.')
            return previous['id']
        item=cur.execute('SELECT version,active FROM litnus_v4_stock WHERE id=%s FOR UPDATE',(i,)).fetchone()
        if not item or not item['active'] or item['version']!=version:raise ValueError('Bahan telah berubah atau diarsipkan. Muat ulang.')
        balance=cur.execute('SELECT COALESCE(sum(delta),0) n FROM litnus_v4_stock_moves WHERE item_id=%s',(i,)).fetchone()['n']
        if balance+delta<0:raise ValueError('Stok tidak mencukupi.')
        stock_qty(balance+delta)
        if order_id is not None:
            order=cur.execute('SELECT status FROM litnus_v3_orders WHERE id=%s',(order_id,)).fetchone()
            if not order:raise ValueError('Nomor pesanan tidak ditemukan.')
            if direction=='Keluar' and order['status']==CANCELLED:raise ValueError('Pesanan sudah dibatalkan.')
        m=cur.execute('INSERT INTO litnus_v4_stock_moves(item_id,order_id,actor,delta,reason,nonce) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id',(i,order_id,who,delta,reason,nonce)).fetchone()['id']
        cur.execute('UPDATE litnus_v4_stock SET version=version+1 WHERE id=%s',(i,));op.event(c,who,'stock',i,'movement',f'Mutasi #{m}');return m


def stock_history(i):
    op.require(permission='production')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute('SELECT id,created_at,actor,order_id,delta,reason FROM litnus_v4_stock_moves WHERE item_id=%s ORDER BY id DESC LIMIT 150',(i,)).fetchall()


def bounds(month):
    if not isinstance(month,date):raise ValueError('Bulan tidak valid.')
    start=month.replace(day=1);return start,(start.replace(day=28)+timedelta(days=4)).replace(day=1)


def marketing_accounts(config):
    section=config.get('operations',{});return sorted(emails(section.get('marketing_emails',[]))|emails(section.get('staff_emails',[]))|emails(config.get('admin_emails',[])))


def set_target(month,email,value):
    who=op.require(admin_pin=True);start,_=bounds(month);email=text(email,'Email',160,True).lower();value=amount(value,'Target omzet')
    if email not in marketing_accounts(st.secrets.to_dict()):raise ValueError('Email belum terdaftar sebagai marketing/admin.')
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        cur.execute('''INSERT INTO litnus_v4_targets(month,email,target,actor) VALUES(%s,%s,%s,%s)
          ON CONFLICT(month,email) DO UPDATE SET target=excluded.target,actor=excluded.actor,updated_at=now()''',(start,email,value,who))
        op.event(c,who,'marketing_target',0,'updated',f'{start} {email}: {value}')


def marketing(month,all_staff=False):
    who=op.require(admin_pin=True) if all_staff else op.require(permission='marketing');start,end=bounds(month)
    email=st.user.get('email','').strip().lower()
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        rows=cur.execute('''WITH q AS (SELECT lower(regexp_replace(created_by,'^[^:]*:','')) email,count(*) quote_count,
            count(*) FILTER(WHERE status='Menunggu persetujuan') pending FROM litnus_v3_quotes
            WHERE (created_at AT TIME ZONE 'Asia/Jakarta')::date >= %s AND (created_at AT TIME ZONE 'Asia/Jakarta')::date < %s
            GROUP BY 1), o AS (SELECT lower(regexp_replace(q.created_by,'^[^:]*:','')) email,count(*) order_count,COALESCE(sum(q.printing),0) turnover
            FROM litnus_v3_orders o JOIN litnus_v3_quotes q ON o.quote_id=q.id
            WHERE o.status<>%s AND (o.created_at AT TIME ZONE 'Asia/Jakarta')::date >= %s AND (o.created_at AT TIME ZONE 'Asia/Jakarta')::date < %s GROUP BY 1),
            t AS (SELECT email,target FROM litnus_v4_targets WHERE month=%s),
            people AS (SELECT email FROM q UNION SELECT email FROM o UNION SELECT email FROM t UNION SELECT %s::text)
            SELECT people.email,COALESCE(q.quote_count,0) quote_count,COALESCE(q.pending,0) pending,COALESCE(o.order_count,0) order_count,
            COALESCE(o.turnover,0) turnover,t.target FROM people LEFT JOIN q USING(email) LEFT JOIN o USING(email) LEFT JOIN t USING(email)
            WHERE (%s OR people.email=%s) ORDER BY turnover DESC,people.email''',(start,end,CANCELLED,start,end,start,email,all_staff,email)).fetchall()
    return rows


def alerts():
    op.require();rs=roles();financial=bool(rs.intersection({'marketing','finance'}));production='production' in rs
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        late=cur.execute('''SELECT o.id,q.spec->>'title' title,o.due_date,o.status FROM litnus_v3_orders o JOIN litnus_v3_quotes q ON q.id=o.quote_id
          WHERE o.status NOT IN (%s,%s) AND o.due_date < %s ORDER BY o.due_date,id LIMIT 200''',(STAGES[-1],CANCELLED,today())).fetchall() if production or financial else []
        unpaid=cur.execute('''SELECT o.id,q.spec->>'title' title,o.payment_due,q.service+COALESCE(o.shipping,0)-COALESCE(p.paid,0) balance,
          o.shipping IS NULL AS shipping_unknown FROM litnus_v3_orders o JOIN litnus_v3_quotes q ON q.id=o.quote_id
          LEFT JOIN LATERAL (SELECT sum(signed_amount) paid FROM litnus_v4_ledger WHERE order_id=o.id)p ON true
          WHERE o.status NOT IN (%s,%s) AND o.payment_due<=%s AND (q.service+COALESCE(o.shipping,0)>COALESCE(p.paid,0) OR o.shipping IS NULL)
          ORDER BY o.payment_due,id LIMIT 200''',(STAGES[-1],CANCELLED,today())).fetchall() if financial else []
        low=cur.execute('''SELECT i.id,i.name,i.unit,i.minimum,COALESCE(m.balance,0) balance FROM litnus_v4_stock i
          LEFT JOIN LATERAL(SELECT sum(delta) balance FROM litnus_v4_stock_moves WHERE item_id=i.id)m ON true
          WHERE i.active AND COALESCE(m.balance,0)<=i.minimum ORDER BY i.name LIMIT 200''').fetchall() if production else []
    return dict(late=late,unpaid=unpaid,low=low)
