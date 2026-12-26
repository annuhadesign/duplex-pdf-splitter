"""Internal business workspace and calculator-to-quote integration."""
import uuid
from datetime import timedelta
import streamlit as st
import operations as op
from operations_core import STAGES,CANCELLED,today,number,rupiah,expired
from official_quote import quote_pdf
from hpp_access import identity, hpp_unlocked, render_hpp_gate


def nonce(key):
    return st.session_state.setdefault('op:nonce:'+key,uuid.uuid4().hex)


def clear_nonce(key):
    st.session_state.pop('op:nonce:'+key,None)


def execute(action,success,rerun=True):
    try:
        result=action()
    except (ValueError,PermissionError) as e:
        st.warning(str(e));return None
    except Exception:
        st.error('Tindakan belum berhasil. Periksa koneksi database atau coba muat ulang.');return None
    if rerun:
        st.session_state['operations_flash']=success
        st.rerun()
    else:st.success(success)
    return result


def customer_label(c):
    return f'PLC-{c["id"]:07d} · {c["name"]}'+(f' / {c["company"]}' if c.get('company') else '')


def create_from_calculator(secrets,spec,result,version,dp_percent,shipping_fee,extra_fee,payment_scheme,discount,key):
    if not op.actor(secrets):return
    with st.expander('Buat penawaran resmi / ajukan diskon',expanded=False):
        st.caption('Penawaran menyimpan hasil kalkulasi ini sebagai snapshot. Pembayaran dicatat terpisah pada menu Operasional.')
        try:
            op.schema();records=op.customers(limit=500)
        except Exception:
            st.warning('Database operasional belum tersedia.');return
        if not records:
            st.info('Tambahkan pelanggan dahulu di Operasional → Pelanggan.')
            return
        lookup={c['id']:c for c in records}
        with st.form(f'op-create:{key}'):
            cid=st.selectbox('Pelanggan CRM',options=list(lookup),format_func=lambda i:customer_label(lookup[i]),key=f'op-customer:{key}')
            valid=st.date_input('Berlaku sampai',value=today()+timedelta(days=14),min_value=today(),max_value=today()+timedelta(days=365),key=f'op-valid:{key}')
            requested=st.number_input('Ajukan diskon khusus (%) — opsional',min_value=0.,max_value=100.,step=.1,value=float(discount or 0),key=f'op-disc:{key}')
            reason=st.text_input('Alasan diskon (wajib jika diajukan)',max_chars=800,key=f'op-reason:{key}')
            st.caption('Diskon khusus harus disetujui admin dengan PIN. Permintaan tidak langsung mengubah harga dan tidak mengungkap batas margin.')
            submitted=st.form_submit_button('Simpan penawaran resmi',type='primary',use_container_width=True)
        if submitted:
            n=nonce('quote:'+key)
            i=execute(lambda:op.create_quote(cid,spec,result,version,dp_percent,shipping_fee,extra_fee,payment_scheme,requested,reason,valid,n),
                      'Penawaran tersimpan.',rerun=False)
            if i:
                clear_nonce('quote:'+key)
                st.success(f'{number(i,"PLQ")} dibuat. Buka Operasional → Penawaran untuk melihat status dan unduh PDF.')


def customer_view():
    st.subheader('Pelanggan')
    search=st.text_input('Cari nama, instansi, telepon atau email',key='crm-search',max_chars=200)
    archived=st.checkbox('Sertakan pelanggan diarsipkan',key='crm-archived')
    records=op.customers(search,archived)
    st.caption(f'{len(records)} data ditampilkan (maksimum 200; gunakan pencarian).')
    lookup={c['id']:c for c in records}
    cid=st.selectbox('Pilih pelanggan atau tambah baru',[None]+list(lookup),format_func=lambda i:'＋ Tambah pelanggan baru' if i is None else customer_label(lookup[i])+(' · arsip' if not lookup[i]['active'] else ''),key='crm-select')
    c=lookup.get(cid,{})
    if not c or c['active']:
        with st.form(f'crm-form:{cid}:{c.get("version",0)}'):
            a,b=st.columns(2)
            name=a.text_input('Nama pelanggan *',c.get('name',''),max_chars=150)
            company=b.text_input('Instansi / penerbit',c.get('company',''),max_chars=150)
            phone=a.text_input('Telepon / WhatsApp',c.get('phone',''),max_chars=50)
            email=b.text_input('Email',c.get('email',''),max_chars=160)
            address=st.text_area('Alamat',c.get('address',''),max_chars=700)
            notes=st.text_area('Catatan internal pelanggan',c.get('notes',''),max_chars=1000)
            submit=st.form_submit_button('Simpan pelanggan',type='primary',use_container_width=True)
        if submit:
            execute(lambda:op.save_customer(dict(name=name,company=company,phone=phone,email=email,address=address,notes=notes),cid,c.get('version')),'Pelanggan tersimpan.')
    if c:
        with st.expander('Riwayat penawaran & pesanan pelanggan'):
            records=op.customer_history(cid)
            if not records:st.caption('Belum ada riwayat penawaran resmi.')
            else:st.dataframe([{'Penawaran':number(r['quote_id'],'PLQ'),'Judul':r['title'],'Status penawaran':r['quote_status'],'Harga':rupiah(r['total']) if r['total'] is not None else 'Menunggu','Pesanan':number(r['order_id'],'PLO') if r['order_id'] else '—','Status produksi':r['order_status'] or '—'} for r in records],hide_index=True,use_container_width=True)
        st.caption('Arsip tidak menghapus riwayat penawaran dan pesanan.')
        if st.button('Arsipkan pelanggan' if c['active'] else 'Aktifkan kembali pelanggan',key=f'crm-archive:{cid}:{c["version"]}'):
            execute(lambda:op.set_customer_active(cid,c['version'],not c['active']),'Status pelanggan diperbarui.')
        if st.button('Gunakan pelanggan di kalkulator manual',key=f'crm-draft:{cid}',disabled=not c['active']):
            for field,value in [('customer',c['name']),('shipping_address',c['address'])]:
                k=f'draft:Jumlah halaman saja:{field}';st.session_state[k]=value;st.session_state.pop(f'widget:{k}',None)
            st.session_state['workspace']='Kalkulator Cepat';st.rerun()


def quote_view(secrets):
    st.subheader('Penawaran resmi')
    a,b=st.columns([1.4,1]);search=a.text_input('Cari judul, pelanggan, atau nomor',max_chars=200,key='quote-search')
    status=b.selectbox('Status',['Semua','Menunggu persetujuan','Disetujui','Ditolak','Dipesan'],key='quote-status')
    records=op.quotes(status,search)
    if not records:
        st.info('Belum ada penawaran. Gunakan kalkulator → Estimasi & nota → Buat penawaran resmi.');return
    lookup={q['id']:q for q in records}
    i=st.selectbox('Pilih penawaran',list(lookup),format_func=lambda i:f'{number(i,"PLQ")} · {lookup[i]["spec"]["title"]} · {lookup[i]["status"]}',key='quote-select')
    q=lookup[i];spec=q['spec'];is_expired=expired(q['valid_until'])
    st.caption(f'{q["status"]} · berlaku sampai {q["valid_until"].strftime("%d/%m/%Y")} · versi tarif {q["tariff_version"]}')
    st.write('**Pelanggan:**',q['customer']['name']);st.write('**Judul:**',spec['title']);st.write(' · '.join(str(spec[k]) for k in ('size','paper','mode','binding','cover','lamination') if spec.get(k)))
    a,b,c=st.columns(3);a.metric('Jumlah',f'{q["qty"]} eks');b.metric('Harga per eks',rupiah(q['unit'] if q['unit'] is not None else q['base_unit']));c.metric('Total penawaran','Menunggu' if q['total'] is None else rupiah(q['total']))
    if q['shipping'] is None:st.caption('Ongkir belum termasuk. Total sementara sebelum konfirmasi.')
    if q['decision_note']:st.text('Catatan keputusan: '+q['decision_note'])
    if q['status']=='Menunggu persetujuan':
        st.info(f'Diskon diminta: {q["requested_discount"]:g}%');st.text(q['request_reason'])
        if identity(secrets,admin_only=True):
            with st.expander('Keputusan admin (PIN)',expanded=True):
                if render_hpp_gate(secrets,f'operations-discount:{i}',admin_only=True):
                    internal=op.quote_private(i)
                    st.caption(f'Internal · HPP cetak {rupiah(internal["hpp_total"])} · minimum per eks {rupiah(internal["min_unit"])}')
                    with st.form(f'quote-decision:{i}'):
                        pct=st.number_input('Diskon yang disetujui (%)',min_value=0.,max_value=float(q['requested_discount']),value=float(q['requested_discount']),step=.01)
                        note=st.text_input('Catatan keputusan untuk staf (tanpa HPP)',max_chars=800)
                        choice=st.radio('Keputusan',['Setujui','Tolak'],horizontal=True)
                        submit=st.form_submit_button('Terapkan keputusan',type='primary')
                    if submit:execute(lambda:op.decide(i,choice=='Setujui',pct,note),'Keputusan disimpan.')
        else:st.caption('Menunggu keputusan admin yang membuka PIN.')
    if q['status'] in ('Disetujui','Dipesan'):
        if is_expired:st.warning('Penawaran telah kedaluwarsa. Tidak dapat menjadi pesanan baru.')
        st.download_button('Unduh penawaran resmi PDF',quote_pdf(q),file_name=f'{number(i,"PLQ")}.pdf',mime='application/pdf',key=f'quote-pdf:{i}',use_container_width=True)
        if q['status']=='Disetujui' and not is_expired:
            with st.form(f'convert:{i}'):
                due=st.date_input('Target selesai (opsional)',value=None,min_value=today())
                ok=st.checkbox('Pelanggan sudah menyetujui penawaran ini.')
                submit=st.form_submit_button('Buat pesanan produksi',type='primary')
            if submit:
                if not ok:st.warning('Centang konfirmasi persetujuan pelanggan.')
                else:execute(lambda:op.convert(i,due),'Pesanan dibuat. Buka menu Pesanan.')
        if q.get('order_id'):st.caption('Nomor pesanan: '+number(q['order_id'],'PLO'))


def order_view(secrets):
    st.subheader('Pesanan & produksi')
    a,b=st.columns([1.4,1]);search=a.text_input('Cari judul, pelanggan atau nomor',max_chars=200,key='order-search');status=b.selectbox('Status',['Semua',*STAGES,CANCELLED],key='order-status')
    records=op.orders(status,search)
    if not records:st.info('Belum ada pesanan. Buat dari penawaran yang sudah disetujui.');return
    lookup={o['id']:o for o in records};i=st.selectbox('Pilih pesanan',list(lookup),format_func=lambda i:f'{number(i,"PLO")} · {lookup[i]["spec"]["title"]} · {lookup[i]["status"]}',key='order-select');o=lookup[i];v=o['version']
    st.caption(f'{number(o["quote_id"],"PLQ")} · {o["customer"]["name"]} · {o["qty"]} eks · Target: {o["due_date"] or "Belum dijadwalkan"}')
    st.write('**Status:**',o['status'])
    with st.expander('Spesifikasi & pengiriman'):
        spec=o['spec'];st.text(' | '.join(str(spec[k]) for k in ('size','paper','mode','binding','cover','lamination','print_method') if spec.get(k)))
        st.text(f'{spec.get("color",0)} hlm warna + {spec.get("bw",0)} hlm hitam putih')
        if o['customer'].get('phone'):st.text('Kontak: '+o['customer']['phone'])
        st.text('Alamat: '+(spec.get('shipping_address') or o['customer'].get('address') or 'Belum diisi'))
        st.text('Kurir: '+(spec.get('shipping_vendor') or 'Belum ditentukan'))
    if o['status'] in STAGES:st.progress(STAGES.index(o['status'])/(len(STAGES)-1),text=' → '.join(STAGES))
    if o['due_date'] and o['due_date']<today() and o['status'] not in (STAGES[-1],CANCELLED):st.warning('Target produksi terlewati.')
    total=o['service']+(o['shipping'] or 0);balance=total-o['paid']
    a,b,c=st.columns(3);a.metric('Tagihan diketahui',rupiah(total));b.metric('Diterima',rupiah(o['paid']));c.metric('Sisa tagihan',rupiah(balance))
    if o['shipping'] is None:st.info('Ongkir belum diketahui. Tagihan bersifat sementara.')
    closed=o['status'] in (STAGES[-1],CANCELLED)
    if not closed and o['shipping'] is None:
        with st.form(f'shipping:{i}:{v}'):
            ship=st.number_input('Ongkir final (Rp) — 0 bila ambil sendiri',min_value=0,step=1000)
            agreed=st.checkbox('Nominal sudah dikonfirmasi dengan pelanggan; tidak dapat diubah di V3 awal.')
            submit=st.form_submit_button('Tetapkan ongkir')
        if submit:
            if not agreed:st.warning('Konfirmasi ongkir terlebih dahulu.')
            else:execute(lambda:op.confirm_shipping(i,v,ship),'Ongkir ditetapkan.')
    if not closed and o['status'] in STAGES:
        desired=STAGES[STAGES.index(o['status'])+1]
        with st.form(f'order-step:{i}:{v}'):
            note=st.text_input('Catatan produksi (opsional)',max_chars=800)
            submit=st.form_submit_button(f'Lanjut ke {desired}',type='primary')
        if submit:execute(lambda:op.move(i,v,desired,note),'Status produksi diperbarui.')
    if identity(secrets,admin_only=True):
        with st.expander('Pembayaran & administrasi (PIN)',expanded=False):
            if render_hpp_gate(secrets,f'operations-payment:{i}',admin_only=True):
                if not closed and balance>0:
                    with st.form(f'payment:{i}:{v}'):
                        value=st.number_input('Pembayaran diterima (Rp)',min_value=0,max_value=int(balance),step=1000)
                        method=st.selectbox('Metode',['Transfer','Tunai','QRIS','Lainnya'])
                        reference=st.text_input('Referensi / catatan pembayaran (wajib)',max_chars=200,help='Jangan masukkan PIN, password atau nomor kartu.')
                        confirmed=st.checkbox('Dana benar-benar sudah diterima. Ini hanya pencatatan, bukan pengiriman uang.')
                        submit=st.form_submit_button('Catat pembayaran',type='primary')
                    if submit:
                        if not confirmed:st.warning('Konfirmasi penerimaan dana dahulu.')
                        else:
                            n=nonce(f'payment:{i}:{v}');execute(lambda:op.payment(i,v,value,method,reference,n),'Pembayaran tercatat.')
                history=op.payments(i)
                if history:st.dataframe([{'Tanggal':p['paid_at'],'Nominal':rupiah(p['amount']),'Metode':p['method'],'Referensi':p['reference']} for p in history],hide_index=True,use_container_width=True)
                if o['status']==STAGES[0] and o['paid']==0:
                    with st.form(f'cancel:{i}:{v}'):
                        reason=st.text_input('Alasan pembatalan',max_chars=800)
                        submit=st.form_submit_button('Batalkan pesanan belum bayar')
                    if submit:execute(lambda:op.move(i,v,CANCELLED,reason),'Pesanan dibatalkan.')
    with st.expander('Riwayat status produksi'):
        events=op.order_history(i)
        st.dataframe([{'Tanggal':e['created_at'],'Aktivitas':e['action'],'Catatan':e['note']} for e in events],hide_index=True,use_container_width=True)


def dashboard_view(secrets):
    st.subheader('Dashboard internal')
    if not render_hpp_gate(secrets,'operations-dashboard',admin_only=True):return
    month=st.date_input('Pilih bulan (tanggal dalam bulan tersebut)',value=today().replace(day=1),key='op-dashboard-month')
    data=op.dashboard(month);co=data['cohort'];done=data['completed']
    st.caption('Pesanan dibuat pada bulan terpilih (selain batal). Laba adalah estimasi laba kotor cetak menggunakan snapshot HPP penawaran, bukan laba bersih atau biaya aktual.')
    a,b=st.columns(2);a.metric('Omzet cetak dari pesanan',rupiah(co['printing']));b.metric('HPP cetak snapshot',rupiah(co['hpp']))
    a,b=st.columns(2);a.metric('Estimasi laba kotor cetak',rupiah(co['printing']-co['hpp']));b.metric('Total tagihan diketahui',rupiah(co['billed']))
    a,b=st.columns(2);a.metric('Pesanan masuk',co['orders']);b.metric('Sisa tagihan saat ini',rupiah(co['outstanding']))
    if co['unknown_shipping']:st.caption(f'{co["unknown_shipping"]} pesanan belum punya ongkir; tidak dimasukkan ke nilai tagihan.')
    st.markdown('**Kas tercatat dan penyelesaian pada bulan ini**')
    a,b=st.columns(2);a.metric('Pembayaran diterima (semua pesanan)',rupiah(data['cash']));b.metric('Pesanan selesai',done['count'])
    a,b=st.columns(2);a.metric('Omzet cetak selesai',rupiah(done['printing']));b.metric('Estimasi laba cetak selesai',rupiah(done['printing']-done['hpp']))
    if data['stages']:st.bar_chart(data['stages'],x='status',y='count')


def render(secrets):
    if not op.actor(secrets):st.info('Operasional hanya untuk akun Google staf/admin yang diizinkan.');return
    try:
        op.schema()
        if 'operations_flash' in st.session_state:st.success(st.session_state.pop('operations_flash'))
        sections=['Pelanggan','Penawaran','Pesanan']
        if identity(secrets,admin_only=True):sections.append('Dashboard')
        page=st.radio('Menu operasional',sections,horizontal=True,key='operations-section')
        if page=='Pelanggan':customer_view()
        elif page=='Penawaran':quote_view(secrets)
        elif page=='Pesanan':order_view(secrets)
        else:dashboard_view(secrets)
    except (ValueError,PermissionError) as e:st.warning(str(e))
    except Exception:st.error('Operasional belum dapat dibuka. Periksa konfigurasi dan izin database.')
