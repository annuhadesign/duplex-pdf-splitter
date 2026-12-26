"""V4 role-based screens. All writes route through authorized backend functions."""
import streamlit as st
import operations as op
import operations_v4 as v4
import operations_reports as reports
from operations_documents import invoice_pdf,receipt_pdf
from operations_roles import roles,render_finance_gate
from operations_core import STAGES,CANCELLED,today,number,rupiah,JAKARTA
from hpp_access import render_hpp_gate


def _date(value):return value.astimezone(JAKARTA).strftime('%d/%m/%Y %H:%M') if hasattr(value,'astimezone') else str(value or '—')


def order_view(secrets,execute,nonce):
    rs=roles(secrets);production='production' in rs;money=bool(rs&{'marketing','finance'});finance='finance' in rs;admin='admin' in rs
    st.subheader('Pesanan & produksi')
    a,b=st.columns([1.4,1]);search=a.text_input('Cari judul, pelanggan atau nomor',max_chars=200,key='order-search');status=b.selectbox('Status',['Semua',*STAGES,CANCELLED],key='order-status')
    records=op.orders(status,search)
    if not records:st.info('Belum ada pesanan. Buat dari penawaran yang sudah disetujui.');return
    lookup={o['id']:o for o in records};i=st.selectbox('Pilih pesanan',list(lookup),format_func=lambda i:f'{number(i,"PLO")} · {lookup[i]["spec"]["title"]} · {lookup[i]["status"]}',key='order-select');o=lookup[i];v=o['version']
    st.caption(f'{number(o["quote_id"],"PLQ")} · {o["customer"]["name"]} · {o["qty"]} eks · Target: {o["due_date"] or "Belum dijadwalkan"}')
    st.write('**Status:**',o['status'])
    if o['status'] in STAGES:st.progress(STAGES.index(o['status'])/(len(STAGES)-1),text=o['status'])
    if o['due_date'] and o['due_date']<today() and o['status'] not in (STAGES[-1],CANCELLED):st.warning('Target produksi terlewati.')
    with st.expander('Spesifikasi & pengiriman'):
        spec=o['spec'];st.text(' | '.join(str(spec[k]) for k in ('size','paper','mode','binding','cover','lamination','print_method') if spec.get(k)))
        st.text(f'{spec.get("color",0)} hlm warna + {spec.get("bw",0)} hlm hitam putih')
        if o['customer'].get('phone'):st.text('Kontak: '+o['customer']['phone'])
        st.text('Alamat: '+(spec.get('shipping_address') or o['customer'].get('address') or 'Belum diisi'));st.text('Kurir: '+(spec.get('shipping_vendor') or 'Belum ditentukan'))
    closed=o['status'] in (STAGES[-1],CANCELLED)
    if money:
        total=o['service']+(o['shipping'] or 0);balance=total-o['paid']
        a,b,c=st.columns(3);a.metric('Tagihan diketahui',rupiah(total));b.metric('Bayar neto',rupiah(o['paid']));c.metric('Sisa diketahui',rupiah(balance))
        if o['shipping'] is None:st.info('Ongkir belum diketahui. Tagihan bersifat sementara.')
        st.caption('Jatuh tempo pelunasan: '+str(o.get('payment_due') or 'Belum ditentukan'))
        if o.get('payment_due') and o['payment_due']<=today() and balance>0 and not closed:st.warning('Tagihan sudah jatuh tempo.')
        required=o['service']+(o['shipping'] or 0) if o['payment_scheme']=='Bayar penuh di awal' else o['minimum_dp']
        can_start=o['paid']>=required and (o['payment_scheme']!='Bayar penuh di awal' or o['shipping'] is not None)
        can_finish=o['shipping'] is not None and balance==0
        if not closed and o['shipping'] is None and 'marketing' in rs:
            with st.form(f'shipping:{i}:{v}'):
                ship=st.number_input('Ongkir final (Rp) — 0 bila ambil sendiri',min_value=0,step=1000)
                agreed=st.checkbox('Nominal sudah dikonfirmasi dengan pelanggan.')
                submit=st.form_submit_button('Tetapkan ongkir')
            if submit:
                if agreed:execute(lambda:op.confirm_shipping(i,v,ship),'Ongkir ditetapkan.')
                else:st.warning('Konfirmasi ongkir terlebih dahulu.')
    else:
        can_start=o['can_start'];can_finish=o['can_finish'];balance=None
        st.caption('Rincian harga dan pembayaran tidak ditampilkan pada peran produksi.')
    if production and not closed:
        if not can_start:st.warning('Pengerjaan tertahan: syarat pembayaran awal belum terpenuhi.')
        elif o['status']==STAGES[-2] and not can_finish:st.warning('Menunggu konfirmasi ongkir/pelunasan sebelum selesai.')
        desired=STAGES[STAGES.index(o['status'])+1]
        with st.form(f'order-step:{i}:{v}'):
            note=st.text_input('Catatan produksi (opsional)',max_chars=800)
            submit=st.form_submit_button(f'Lanjut ke {desired}',type='primary',disabled=not can_start or desired==STAGES[-1] and not can_finish)
        if submit:execute(lambda:op.move(i,v,desired,note),'Status produksi diperbarui.')
    if finance:
        with st.expander('Pembayaran, koreksi & dokumen (PIN)',expanded=False):
            if render_finance_gate(secrets,f'operations-payment:{i}'):
                doc_order,ledger=v4.document_order(i)
                if not closed and balance>0:
                    with st.form(f'payment:{i}:{v}'):
                        value=st.number_input('Pembayaran diterima (Rp)',min_value=0,max_value=int(balance),step=1000)
                        method=st.selectbox('Metode',['Transfer','Tunai','QRIS','Lainnya'])
                        reference=st.text_input('Referensi transaksi (wajib)',max_chars=200,help='Jangan masukkan PIN, nomor kartu atau password.')
                        confirmed=st.checkbox('Dana benar-benar diterima; ini hanya persetujuan untuk mencatat.')
                        submit=st.form_submit_button('Catat pembayaran',type='primary')
                    if submit:
                        if confirmed:execute(lambda:op.payment(i,v,value,method,reference,nonce(f'payment:{i}:{v}')),'Pembayaran tercatat.')
                        else:st.warning('Konfirmasi penerimaan dana dahulu.')
                if ledger:
                    st.dataframe([{'Tanggal':_date(p['recorded_at']),'Jenis':p['kind'],'Nominal':rupiah(p['signed_amount']),'No.':number(p['id'],'PLR' if p['kind']=='Penerimaan' else 'PLA')} for p in reversed(ledger)],hide_index=True,use_container_width=True)
                    chosen=st.selectbox('Cetak bukti transaksi',list(range(len(ledger))),format_func=lambda n:f'{ledger[n]["kind"]} · {number(ledger[n]["id"],"PLR" if ledger[n]["kind"]=="Penerimaan" else "PLA")} · {rupiah(ledger[n]["signed_amount"])}',key=f'ledger-pick:{i}')
                    entry=ledger[chosen];ref=number(entry['id'],'PLR' if entry['kind']=='Penerimaan' else 'PLA')
                    st.download_button('Unduh bukti PDF',receipt_pdf(doc_order,entry,ledger),file_name=f'{ref}.pdf',mime='application/pdf',key=f'receipt:{i}:{ref}',on_click='ignore',use_container_width=True)
                if o['status']!=CANCELLED:
                    st.download_button('Unduh invoice / tagihan PDF',invoice_pdf(doc_order,ledger),file_name=f'{number(i,"PLI")}.pdf',mime='application/pdf',key=f'invoice-v4:{i}',on_click='ignore',use_container_width=True)
                if not closed:
                    candidates=[p for p in v4.correction_candidates(i) if p['remaining']>0]
                    if candidates:
                        st.markdown('**Koreksi / refund pembayaran**')
                        lookup_p={p['id']:p for p in candidates}
                        pid=st.selectbox('Pilih penerimaan asal',list(lookup_p),format_func=lambda p:f'{number(p,"PLR")} · sisa dapat dibalik {rupiah(lookup_p[p]["remaining"])}',key=f'correct-pick:{i}:{v}')
                        with st.form(f'correct:{i}:{v}:{pid}'):
                            kind=st.radio('Jenis koreksi',['Koreksi','Refund'],horizontal=True)
                            value=st.number_input('Nominal yang dibalik (Rp)',min_value=0,max_value=int(lookup_p[pid]['remaining']),step=1000)
                            reason=st.text_input('Alasan koreksi/refund',max_chars=800)
                            reference=st.text_input('Referensi pembukuan/refund',max_chars=200)
                            confirmed=st.checkbox('Saya telah memverifikasi koreksi, atau dana refund benar-benar sudah dikembalikan. Aplikasi tidak mentransfer dana.')
                            submit=st.form_submit_button('Catat koreksi/refund')
                        if submit:
                            if confirmed:execute(lambda:v4.adjust_payment(i,v,pid,value,kind,reason,reference,nonce(f'adj:{i}:{v}:{pid}')),'Koreksi/refund tercatat.')
                            else:st.warning('Verifikasi transaksi sebelum mencatat.')
                    with st.form(f'shipping-correct:{i}:{v}'):
                        ship=st.number_input('Ongkir yang dikonfirmasi (Rp)',min_value=0,value=int(o['shipping'] or 0),step=1000)
                        reason=st.text_input('Alasan pengaturan/koreksi ongkir',max_chars=800)
                        submit=st.form_submit_button('Simpan ongkir')
                    if submit:execute(lambda:v4.update_shipping(i,v,ship,reason),'Ongkir diperbarui.')
                    with st.form(f'payment-due:{i}:{v}'):
                        due=st.date_input('Jatuh tempo pelunasan (kosong jika belum ada)',value=o.get('payment_due'))
                        reason=st.text_input('Alasan perubahan jatuh tempo',max_chars=800)
                        submit=st.form_submit_button('Simpan jatuh tempo')
                    if submit:execute(lambda:v4.update_payment_due(i,v,due,reason),'Jatuh tempo diperbarui.')
                if admin and not closed:
                    st.caption('Pembatalan membutuhkan pembayaran neto nol. Biaya produksi yang sudah terjadi harus direkonsiliasi terpisah.')
                    with st.form(f'cancel:{i}:{v}'):
                        reason=st.text_input('Alasan pembatalan',max_chars=800)
                        confirmed=st.checkbox('Saya mengonfirmasi pesanan dibatalkan.')
                        submit=st.form_submit_button('Batalkan pesanan',disabled=o['paid']!=0)
                    if submit:
                        if confirmed:execute(lambda:op.move(i,v,CANCELLED,reason),'Pesanan dibatalkan.')
                        else:st.warning('Konfirmasi pembatalan dahulu.')
                if admin and o['status']==STAGES[-1]:
                    with st.form(f'reopen:{i}:{v}'):
                        reason=st.text_input('Alasan membuka kembali pesanan selesai',max_chars=800)
                        submit=st.form_submit_button('Buka kembali ke Siap dikirim')
                    if submit:execute(lambda:v4.reopen(i,v,reason),'Pesanan dibuka kembali untuk koreksi.')
    with st.expander('Riwayat status produksi'):
        events=op.order_history(i)
        st.dataframe([{'Tanggal':_date(e['created_at']),'Aktivitas':e['action'],'Catatan':e['note']} for e in events],hide_index=True,use_container_width=True)


def stock_view(secrets,execute,nonce):
    st.subheader('Stok bahan produksi')
    st.caption('Catat kuantitas fisik sesuai satuan bahan. Stok tidak otomatis mengubah HPP atau terpotong dari perhitungan halaman.')
    search=st.text_input('Cari bahan',max_chars=200,key='v4-stock-search');archived=st.checkbox('Sertakan arsip stok',key='v4-stock-archived');records=v4.stock_list(search,archived)
    if records:
        st.dataframe([{'Bahan':r['name'],'Kategori':r['category'],'Saldo':float(r['balance']),'Satuan':r['unit'],'Minimum':float(r['minimum']),'Status':'Diarsipkan' if not r['active'] else 'Stok rendah' if r['balance']<=r['minimum'] else 'Tersedia'} for r in records],hide_index=True,use_container_width=True)
    lookup={r['id']:r for r in records};i=st.selectbox('Pilih bahan',[None]+list(lookup),format_func=lambda i:'＋ Tambah bahan' if i is None else f'{lookup[i]["name"]} · {lookup[i]["unit"]}',key='stock-pick');r=lookup.get(i,{})
    if not r or r['active']:
        with st.form(f'stock-item:{i}:{r.get("version",0)}'):
            a,b=st.columns(2);name=a.text_input('Nama bahan *',r.get('name',''),max_chars=150);category=b.selectbox('Kategori',v4.CATEGORIES,index=v4.CATEGORIES.index(r['category']) if r else 0)
            unit=a.text_input('Satuan (rim, lembar, gram, botol, dll.)',r.get('unit',''),max_chars=50);minimum=b.number_input('Minimum stok',min_value=0.,value=float(r.get('minimum',0)),step=1.,format='%.3f')
            submit=st.form_submit_button('Simpan bahan',type='primary')
        if submit:execute(lambda:v4.save_stock(name,category,unit,minimum,i,r.get('version')),'Bahan disimpan.')
    if r:
        ver=r['version'];st.metric('Saldo '+r['unit'],f'{r["balance"]:g}')
        if r['active']:
            with st.form(f'stock-move:{i}:{ver}'):
                direction=st.radio('Jenis mutasi',['Masuk','Keluar'],horizontal=True);value=st.number_input('Kuantitas',min_value=0.,step=1.,format='%.3f');order_id=st.number_input('ID pesanan terkait (0 jika tidak ada)',min_value=0,step=1,help='Masukkan angka nomor PLO, tanpa awalan.')
                reason=st.text_input('Alasan mutasi / nomor dokumen',max_chars=800);submit=st.form_submit_button('Catat mutasi stok',type='primary')
            if submit:execute(lambda:v4.stock_move(i,ver,value,direction,reason,order_id or None,nonce(f'stock:{i}:{ver}')),'Mutasi stok tercatat.')
        if st.button('Arsipkan bahan' if r['active'] else 'Aktifkan kembali bahan',key=f'stock-archive:{i}:{ver}'):
            execute(lambda:v4.archive_stock(i,ver,not r['active']),'Status bahan diperbarui.')
        with st.expander('Riwayat mutasi'):
            history=v4.stock_history(i)
            if history:st.dataframe([{'Tanggal':_date(m['created_at']),'Mutasi':float(m['delta']),'Pesanan':number(m['order_id'],'PLO') if m['order_id'] else '—','Alasan':m['reason']} for m in history],hide_index=True,use_container_width=True)


def marketing_view(secrets,execute):
    st.subheader('Performa marketing')
    admin='admin' in roles(secrets);month=st.date_input('Bulan target',value=today().replace(day=1),key='marketing-month')
    if admin:
        if not render_hpp_gate(secrets,'marketing-admin',admin_only=True):return
        accounts=v4.marketing_accounts(secrets)
        with st.form('target-form'):
            email=st.selectbox('Akun marketing/admin',accounts);target=st.number_input('Target omzet cetak per bulan (Rp)',min_value=0,step=100000)
            submit=st.form_submit_button('Simpan target',type='primary')
        if submit:execute(lambda:v4.set_target(month,email,target),'Target disimpan.')
    records=v4.marketing(month,admin)
    for r in records:
        with st.container(border=True):
            st.text(r['email']);a,b,c=st.columns(3);a.metric('Penawaran',r['quote_count']);b.metric('Pesanan masuk',r['order_count']);c.metric('Omzet cetak',rupiah(r['turnover']))
            if r['target'] is not None and r['target']>0:
                pct=float(r['turnover']/r['target']);st.progress(min(1.,max(0.,pct)),text=f'{pct*100:.1f}% dari target {rupiah(r["target"])}')
            else:st.caption('Target belum ditetapkan.')
    st.caption('Penawaran dihitung saat dibuat; omzet dari pesanan nonbatal yang masuk pada bulan terpilih, dikaitkan dengan pembuat penawaran. Bukan kas masuk atau laba.')


def alerts_view():
    st.subheader('Pengingat internal')
    data=v4.alerts();rs=roles();items=[('Terlambat produksi','late')]
    if rs&{'marketing','finance'}:items.append(('Jatuh tempo','unpaid'))
    if 'production' in rs:items.append(('Stok rendah','low'))
    for col,(label,key) in zip(st.columns(len(items)),items):col.metric(label,len(data[key]))
    for key,title in [('late','Produksi melewati target'),('unpaid','Tagihan jatuh tempo / ongkir belum final'),('low','Stok mencapai minimum')]:
        if data[key]:
            st.markdown('**'+title+'**')
            st.dataframe([{k:(rupiah(v) if k=='balance' and key=='unpaid' else float(v) if key=='low' and k in ('balance','minimum') else str(v)) for k,v in r.items()} for r in data[key]],hide_index=True,use_container_width=True)
    if not any(data.values()):st.success('Tidak ada pengingat pada peranmu saat ini.')
    st.caption('Pengingat diperbarui saat halaman dimuat ulang; maksimum 200 per kategori. Belum ada pesan otomatis WhatsApp/email.')


def reports_view(secrets):
    st.subheader('Laporan & backup privat')
    if not render_hpp_gate(secrets,'v4-report',admin_only=True):return
    month=st.date_input('Bulan laporan Excel',value=today().replace(day=1),key='report-month')
    st.warning('Laporan dan backup dapat memuat HPP, harga dan data pelanggan. Simpan secara privat, jangan unggah ke GitHub.')
    if st.button('Siapkan laporan Excel',key='xlsx-prepare'):
        try:
            data=reports.report_xlsx(month);st.download_button('Unduh laporan Excel',data,file_name=f'Litnus-laporan-{month:%Y-%m}.xlsx',mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',on_click='ignore',use_container_width=True)
        except (ValueError,PermissionError) as e:st.error(str(e))
    st.markdown('**Backup logis data aplikasi**')
    st.caption('JSON memuat tabel aplikasi, bukan kredensial, file PDF naskah, atau konfigurasi database. Tidak menggantikan backup PostgreSQL provider.')
    confirmed=st.checkbox('Saya akan menyimpan backup di lokasi privat yang aman.',key='backup-confirm')
    if st.button('Siapkan backup JSON',key='backup-prepare',disabled=not confirmed):
        try:
            data=reports.backup_json();st.download_button('Unduh backup privat',data,file_name=f'litnus-backup-private-{today().isoformat()}.json',mime='application/json',on_click='ignore',use_container_width=True)
        except (ValueError,PermissionError) as e:st.error(str(e))
