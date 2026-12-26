"""Guarded XLSX reports and bounded logical backup, never Secrets or credentials."""
from datetime import date,datetime
from decimal import Decimal
from io import BytesIO
import json
from psycopg import sql
from psycopg.rows import dict_row
from openpyxl import Workbook
from openpyxl.styles import Font,PatternFill,Alignment
from openpyxl.utils import get_column_letter
import settings
import operations as op
from operations_v4 import bounds,marketing
from operations_core import JAKARTA,STAGES,CANCELLED

# Exact allowlist. Authentication lockouts and hashes are deliberately excluded; no Secrets.
TABLES=('litnus_settings','litnus_history','litnus_quotes','litnus_access_log',
        'litnus_v3_customers','litnus_v3_quotes','litnus_v3_orders','litnus_v3_payments','litnus_v3_events',
        'litnus_v4_adjustments','litnus_v4_stock','litnus_v4_stock_moves','litnus_v4_targets')
MAX_ROWS=100_000;MAX_BYTES=50*1024*1024


def backup_json():
    op.require(admin_pin=True);result={'format':'litnus-logical-backup-v4','created_at':datetime.now(JAKARTA).isoformat(),'tables':{}}
    count=0;bytes_used=0
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        for table in TABLES:
            cur.execute(sql.SQL('SELECT * FROM {} ORDER BY {} LIMIT %s').format(sql.Identifier(table),sql.Identifier('id' if table!='litnus_v4_targets' else 'month')),(MAX_ROWS+1,))
            rows=[]
            while True:
                batch=cur.fetchmany(500)
                if not batch:break
                for record in batch:
                    count+=1;encoded=json.dumps(record,ensure_ascii=False,default=_json)
                    bytes_used+=len(encoded.encode('utf-8'))
                    if count>MAX_ROWS or bytes_used>MAX_BYTES:raise ValueError('Backup melebihi batas aman. Gunakan backup PostgreSQL dari penyedia database.')
                    rows.append(json.loads(encoded))
            result['tables'][table]=rows
    raw=json.dumps(result,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    if len(raw)>MAX_BYTES:raise ValueError('Backup terlalu besar; gunakan pg_dump/provider.')
    return raw


def _json(value):
    if isinstance(value,(date,datetime)):return value.isoformat()
    if isinstance(value,Decimal):return str(value)
    raise TypeError('Tipe data backup tidak didukung.')


def cash_breakdown(month):
    op.require(admin_pin=True);start,end=bounds(month)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        return cur.execute('''SELECT COALESCE(sum(signed_amount) FILTER(WHERE kind='Penerimaan'),0) received,
            COALESCE(-sum(signed_amount) FILTER(WHERE kind='Refund'),0) refunded,
            COALESCE(-sum(signed_amount) FILTER(WHERE kind='Koreksi'),0) corrected,
            COALESCE(sum(signed_amount),0) net FROM litnus_v4_ledger
            WHERE (recorded_at AT TIME ZONE 'Asia/Jakarta')::date >= %s AND (recorded_at AT TIME ZONE 'Asia/Jakarta')::date < %s''',(start,end)).fetchone()


def _sheet(wb,title,headers,rows):
    ws=wb.create_sheet(title);ws.append(headers)
    for cell in ws[1]:cell.fill=PatternFill('solid',fgColor='0D7773');cell.font=Font(color='FFFFFF',bold=True);cell.alignment=Alignment(vertical='center',wrap_text=True)
    ws.freeze_panes='A2';ws.row_dimensions[1].height=30
    for row in rows:
        ws.append([_excel(v) for v in row])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value,str):cell.data_type='s'  # no spreadsheet formulas from user-provided notes/names
            elif isinstance(cell.value,(int,float)):
                cell.number_format='#,##0.###;[Red](#,##0.###);0'
    ws.auto_filter.ref=ws.dimensions
    for idx,head in enumerate(headers,1):
        vals=[len(str(ws.cell(r,idx).value or '')) for r in range(1,min(70,ws.max_row)+1)]
        ws.column_dimensions[get_column_letter(idx)].width=min(45,max(15,max(vals,default=0)+3))
    return ws


def _excel(v):
    if isinstance(v,datetime):return v.astimezone(JAKARTA).replace(tzinfo=None).strftime('%Y-%m-%d %H:%M WIB')
    if isinstance(v,date):return v.isoformat()
    if isinstance(v,Decimal):return float(v)
    return v


def report_xlsx(month):
    op.require(admin_pin=True);start,end=bounds(month)
    with settings.connect() as c,c.cursor(row_factory=dict_row) as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        order_rows=cur.execute('''SELECT o.id,o.created_at,o.status,o.due_date,o.payment_due,q.spec->>'title' title,q.customer->>'name' customer,
            q.qty,q.printing,q.hpp_total,q.adjustment,q.extra,o.shipping,q.service+COALESCE(o.shipping,0) total,
            COALESCE(p.paid,0) paid,q.service+COALESCE(o.shipping,0)-COALESCE(p.paid,0) balance
            FROM litnus_v3_orders o JOIN litnus_v3_quotes q ON q.id=o.quote_id
            LEFT JOIN LATERAL(SELECT sum(signed_amount) paid FROM litnus_v4_ledger WHERE order_id=o.id) p ON true
            WHERE (o.created_at AT TIME ZONE 'Asia/Jakarta')::date >= %s AND (o.created_at AT TIME ZONE 'Asia/Jakarta')::date < %s ORDER BY o.id LIMIT 10001''',(start,end)).fetchall()
        ledger=cur.execute('''SELECT id,order_id,payment_id,recorded_at,kind,signed_amount,method,reference,reason FROM litnus_v4_ledger
            WHERE (recorded_at AT TIME ZONE 'Asia/Jakarta')::date >= %s AND (recorded_at AT TIME ZONE 'Asia/Jakarta')::date < %s ORDER BY recorded_at,id LIMIT 10001''',(start,end)).fetchall()
        stock=cur.execute('''SELECT i.name,i.category,i.unit,i.minimum,i.active,COALESCE(m.balance,0) balance FROM litnus_v4_stock i
            LEFT JOIN LATERAL(SELECT sum(delta) balance FROM litnus_v4_stock_moves WHERE item_id=i.id)m ON true ORDER BY i.name LIMIT 10001''').fetchall()
    if any(len(x)>10000 for x in (order_rows,ledger,stock)):raise ValueError('Data terlalu banyak untuk ekspor Excel. Gunakan laporan periode lebih kecil atau backup provider.')
    # Marketing stats are a separate read, timestamped as a current report rather than accounting close.
    perf=marketing(month,True)
    valid=[o for o in order_rows if o['status']!=CANCELLED]
    turnover=sum(o['printing'] for o in valid);hpp=sum(o['hpp_total'] for o in valid)
    received=sum(p['signed_amount'] for p in ledger if p['kind']=='Penerimaan');refund=-sum(p['signed_amount'] for p in ledger if p['kind']=='Refund');corrected=-sum(p['signed_amount'] for p in ledger if p['kind']=='Koreksi')
    wb=Workbook();wb.remove(wb.active)
    _sheet(wb,'Ringkasan',['Metrik','Nilai'],[('Periode',start.isoformat()),('Pesanan masuk (nonbatal)',len(valid)),('Omzet cetak pesanan masuk',turnover),('HPP snapshot',hpp),('Estimasi laba kotor cetak',turnover-hpp),('Penerimaan tercatat',received),('Refund tercatat',refund),('Koreksi pembukuan',corrected),('Neto ledger',received-refund-corrected),('Tagihan masih terbuka',sum(o['balance'] for o in valid)),('Catatan','Bukan laporan akuntansi atau laba bersih; stok & saldo adalah kondisi saat ekspor.')])
    keys=['id','created_at','status','due_date','payment_due','title','customer','qty','printing','hpp_total','adjustment','extra','shipping','total','paid','balance']
    _sheet(wb,'Pesanan',['ID','Tanggal','Status','Target produksi','Jatuh tempo','Judul','Pelanggan','Oplah','Omzet cetak','HPP snapshot','Penyesuaian','Tambahan','Ongkir','Tagihan diketahui','Bayar neto','Sisa diketahui'],([r[k] for k in keys] for r in order_rows))
    keys=['id','order_id','payment_id','recorded_at','kind','signed_amount','method','reference','reason']
    _sheet(wb,'Ledger',['ID transaksi','Pesanan','Penerimaan asal','Tanggal','Jenis','Nominal bertanda','Metode','Referensi','Alasan'],([r[k] for k in keys] for r in ledger))
    _sheet(wb,'Stok saat ini',['Bahan','Kategori','Satuan','Minimum','Aktif','Saldo'],([r[k] for k in ('name','category','unit','minimum','active','balance')] for r in stock))
    _sheet(wb,'Marketing',['Email','Penawaran','Pending','Pesanan','Omzet cetak','Target'],([r[k] for k in ('email','quote_count','pending','order_count','turnover','target')] for r in perf))
    stream=BytesIO();wb.save(stream);return stream.getvalue()
