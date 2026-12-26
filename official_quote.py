"""Customer-only formal quotation PDF; no internal fields passed into the layout."""
from datetime import datetime
from pathlib import Path
import fitz
from operations_core import number, rupiah, JAKARTA


def quote_pdf(q):
    if q['status'] not in ('Disetujui','Dipesan') or q.get('unit') is None:
        raise ValueError('Hanya penawaran yang sudah disetujui dapat dicetak.')
    teal=(0.055,0.44,0.42);ink=(0.10,0.18,0.19);gray=(0.33,0.40,0.41)
    doc=fitz.open();page=None;y=0
    font=fitz.Font('helv')
    logo=Path(__file__).resolve().parent/'assets'/'wordmark.png'
    def new_page():
        nonlocal page,y
        page=doc.new_page(width=595,height=842)
        page.draw_rect(fitz.Rect(0,0,595,8),fill=teal,color=None)
        if logo.is_file():page.insert_image(fitz.Rect(42,32,240,62),filename=str(logo),keep_proportion=True)
        page.insert_text((42,96),'PENAWARAN HARGA CETAK',fontsize=20,fontname='hebo',color=ink)
        page.insert_text((42,118),number(q['id'],'PLQ'),fontsize=11,fontname='hebo',color=teal)
        page.draw_line((42,132),(553,132),color=(0.78,0.85,0.84),width=1)
        y=156
    def emit(line,size=11,bold=False,color=ink):
        nonlocal y
        if y>786:new_page()
        page.insert_text((42,y),line,fontsize=size,fontname='hebo' if bold else 'helv',color=color)
        y+=size+6
    def wrap(value,size=11):
        # Standard PDF font supports Latin Indonesian; replace unsupported control/code points.
        safe=str(value).replace('\r','').encode('cp1252','replace').decode('cp1252')
        for para in safe.split('\n'):
            current=''
            for word in para.split():
                while font.text_length(word,fontsize=size)>505:
                    n=max(1,int(len(word)*500/font.text_length(word,fontsize=size)))
                    if current:yield current;current=''
                    yield word[:n];word=word[n:]
                candidate=(current+' '+word).strip()
                if font.text_length(candidate,fontsize=size)>505 and current:
                    yield current;current=word
                else:current=candidate
            yield current
    def field(label,value):
        emit(label,9,True,gray)
        for line in wrap(value):emit(line)
        gap(4)
    def gap(n):
        nonlocal y;y+=n
    new_page()
    created=q['created_at']
    if isinstance(created,datetime):created=created.astimezone(JAKARTA).strftime('%d/%m/%Y')
    field('Tanggal / berlaku sampai',f'{created}  |  {q["valid_until"].strftime("%d/%m/%Y")}')
    customer=q['customer'];spec=q['spec']
    field('Kepada',customer.get('name','')+(' / '+customer['company'] if customer.get('company') else ''))
    if spec.get('shipping_address') or customer.get('address'):field('Alamat pengiriman',spec.get('shipping_address') or customer['address'])
    if spec.get('shipping_vendor'):field('Kurir',spec['shipping_vendor'])
    if spec.get('service'):field('Layanan',spec['service'])
    field('Judul buku',spec['title'])
    field('Spesifikasi',' | '.join(str(spec[k]) for k in ('size','orientation','paper','mode','binding','cover','lamination','print_method') if spec.get(k)))
    field('Isi & oplah',f'{spec.get("color",0)} hlm warna + {spec.get("bw",0)} hlm hitam putih | {q["qty"]:,} eks'.replace(',','.'))
    gap(7);emit('RINCIAN HARGA',12,True,teal);gap(4)
    field('Harga per eksemplar',rupiah(q['unit']))
    field('Subtotal cetak',rupiah(q['printing']))
    if q['approved_discount']:field('Diskon khusus',f'{q["approved_discount"]:g}% (sudah termasuk dalam harga per eks)')
    if q['adjustment']:field('Penyesuaian berkas',rupiah(q['adjustment']))
    if q['extra']:field('Biaya tambahan',rupiah(q['extra'])+(' - '+spec['extra_note'] if spec.get('extra_note') else ''))
    field('Ongkir / packing','Belum ditentukan' if q['shipping'] is None else rupiah(q['shipping']))
    emit(('TOTAL SEMENTARA' if q['shipping'] is None else 'TOTAL PENAWARAN')+' : '+rupiah(q['total']),14,True,teal)
    field('Pembayaran awal'+(' sementara' if q['shipping'] is None else ''),rupiah(q['minimum_dp'])+' | '+q['payment_scheme'])
    if spec.get('notes'):field('Catatan',spec['notes'])
    gap(5);emit('Penawaran berlaku hingga tanggal yang tercantum.',10,False,gray)
    if q['shipping'] is None:emit('Ongkir belum termasuk; total akhir mengikuti konfirmasi pengiriman.',9,False,gray)
    for i,p in enumerate(doc):
        p.draw_line((42,805),(553,805),color=(0.78,0.85,0.84),width=.7)
        p.insert_text((42,822),'Litnus PrintLab  |  Penawaran cetak buku',fontsize=9,color=gray)
        p.insert_text((505,822),f'{i+1}/{len(doc)}',fontsize=9,color=gray)
    data=doc.tobytes(garbage=3,deflate=True);doc.close();return data
