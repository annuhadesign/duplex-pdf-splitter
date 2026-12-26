"""Invoice and transaction receipt PDF with only customer-facing values."""
from datetime import datetime
from pathlib import Path
import fitz
from operations_core import number,rupiah,JAKARTA,STAGES,CANCELLED


def _date(value):
    if value is None:return 'Belum ditentukan'
    if isinstance(value,datetime):return value.astimezone(JAKARTA).strftime('%d/%m/%Y %H:%M WIB')
    return value.strftime('%d/%m/%Y')


def _pdf(title,ref,fields,disclaimer):
    doc=fitz.open();page=None;y=0;teal=(.05,.43,.41);ink=(.09,.17,.19);muted=(.33,.40,.41)
    font=fitz.Font('helv');logo=Path(__file__).resolve().parent/'assets'/'wordmark.png'
    def new():
        nonlocal page,y
        page=doc.new_page(width=595,height=842);page.draw_rect(fitz.Rect(0,0,595,8),fill=teal,color=None)
        if logo.is_file():page.insert_image(fitz.Rect(42,30,238,61),filename=str(logo),keep_proportion=True)
        page.insert_text((42,94),title,fontsize=20,fontname='hebo',color=ink)
        page.insert_text((42,116),ref,fontsize=12,fontname='hebo',color=teal)
        page.draw_line((42,132),(553,132),color=(.76,.84,.83));y=154
    def emit(s,size=11,bold=False,color=ink):
        nonlocal y
        if y>783:new()
        page.insert_text((42,y),s,fontsize=size,fontname='hebo' if bold else 'helv',color=color);y+=size+7
    def wrap(value,size,width=510):
        safe=str(value).replace('\r','').encode('cp1252','replace').decode('cp1252')
        for para in safe.split('\n'):
            cur=''
            for word in para.split():
                while font.text_length(word,fontsize=size)>width:
                    n=max(1,int(len(word)*(width-10)/font.text_length(word,fontsize=size)))
                    if cur:yield cur;cur=''
                    yield word[:n];word=word[n:]
                candidate=(cur+' '+word).strip()
                if cur and font.text_length(candidate,fontsize=size)>width:yield cur;cur=word
                else:cur=candidate
            yield cur
    new()
    for label,value,accent in fields:
        size=14 if accent else 11
        labels=list(wrap(label,9,185))
        values=list(wrap(value,size,303))
        step=max(size,11)+6
        rows=max(len(labels),len(values))
        if y+step*rows>783 and rows*step<600:new()
        for i in range(rows):
            if y>783:new()
            if i<len(labels):page.insert_text((42,y),labels[i],fontsize=9,fontname='hebo',color=muted)
            if i<len(values):page.insert_text((244,y),values[i],fontsize=size,fontname='hebo' if accent else 'helv',color=teal if accent else ink)
            y+=step
        page.draw_line((42,y-4),(553,y-4),color=(.9,.93,.92),width=.45)
        y+=5
    y+=5
    for line in wrap(disclaimer,9):emit(line,9,False,muted)
    for i,p in enumerate(doc):
        p.draw_line((42,806),(553,806),color=(.77,.84,.83),width=.7)
        p.insert_text((42,822),'Litnus PrintLab | Administrasi cetak',fontsize=9,color=muted)
        p.insert_text((505,822),f'{i+1}/{len(doc)}',fontsize=9,color=muted)
    data=doc.tobytes(garbage=3,deflate=True);doc.close();return data


def invoice_pdf(o,ledger=()):
    if o['status']==CANCELLED:raise ValueError('Pesanan dibatalkan, invoice aktif tidak dapat dibuat.')
    total=o['service']+(o['shipping'] or 0);paid=o['paid'];balance=total-paid
    if balance<0:raise ValueError('Saldo pembayaran tidak valid; lakukan rekonsiliasi.')
    known=o['shipping'] is not None
    status='LUNAS' if known and balance==0 else 'BELUM LUNAS' if balance>0 else 'MENUNGGU ONGKIR'
    cust=o['customer'];spec=o['spec']
    fields=[('Nomor pesanan / penawaran',number(o['id'],'PLO')+' / '+number(o['quote_id'],'PLQ'),False),
        ('Tanggal pesanan',_date(o['created_at']),False),('Tanggal cetak ulang',_date(datetime.now(JAKARTA)),False),
        ('Jatuh tempo pembayaran',_date(o.get('payment_due')),False),('Kepada',cust.get('name','')+(' / '+cust['company'] if cust.get('company') else ''),False),
        ('Judul buku',spec['title'],False),('Spesifikasi',' | '.join(str(spec[k]) for k in ('size','orientation','paper','mode','binding','cover','lamination','print_method') if spec.get(k)),False),
        ('Jumlah / harga per eksemplar',f'{o["qty"]} eks × {rupiah(o["unit"])}',False),('Subtotal cetak',rupiah(o['printing']),False),
        ('Penyesuaian berkas',rupiah(o.get('adjustment',0)),False),('Biaya tambahan',rupiah(o.get('extra',0)),False),
        ('Ongkir / packing',rupiah(o['shipping']) if known else 'Belum ditentukan',False),
        ('Total tagihan' if known else 'Total sementara',rupiah(total),True),('Pembayaran neto tercatat',rupiah(paid),False),('Sisa tagihan diketahui',rupiah(balance),True),('Status pembayaran',status,True)]
    if spec.get('shipping_address') or cust.get('address'):fields.insert(5,('Alamat pengiriman',spec.get('shipping_address') or cust['address'],False))
    if not known:fields.append(('Catatan','Ongkir belum termasuk. Dokumen ini masih berupa tagihan sementara.',False))
    return _pdf('INVOICE CETAK' if known else 'TAGIHAN SEMENTARA',number(o['id'],'PLI'),fields,'Dicetak dari catatan internal saat ini; versi terbaru mengikuti ledger. Bukan faktur pajak atau konfirmasi bank.')


def receipt_pdf(o,entry,ledger):
    kind=entry['kind'];original=entry['payment_id'];is_payment=kind=='Penerimaan'
    adjusted=sum(-row['signed_amount'] for row in ledger if row['payment_id']==original and row['signed_amount']<0)
    ref=number(entry['id'],'PLR' if is_payment else 'PLA')
    title='BUKTI PENCATATAN PEMBAYARAN' if is_payment else 'BUKTI PENCATATAN '+kind.upper()
    fields=[('Nomor pesanan',number(o['id'],'PLO'),False),('Pelanggan',o['customer']['name'],False),('Judul buku',o['spec']['title'],False),
        ('Tanggal pencatatan',_date(entry['recorded_at']),False),('Jenis transaksi',kind,False),('Nominal',rupiah(abs(entry['signed_amount'])),True)]
    if is_payment:
        fields.extend([('Metode',entry['method'],False),('Jumlah dibalik setelah pencatatan',rupiah(adjusted),False),('Nilai penerimaan yang masih berlaku',rupiah(entry['signed_amount']-adjusted),True)])
    else:fields.append(('Referensi penerimaan asal',number(original,'PLR'),False))
    return _pdf(title,ref,fields,'Bukti ini menunjukkan transaksi yang dicatat staf. Refund/koreksi mengikuti ledger; dokumen bukan bukti transfer bank atau faktur pajak.')
