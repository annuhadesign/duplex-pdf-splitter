"""Internal business workspace and calculator-to-quote integration."""
import uuid
from datetime import timedelta
import streamlit as st
import operations as op
from operations_core import STAGES,CANCELLED,today,number,rupiah,expired
from official_quote import quote_pdf
from hpp_access import identity, hpp_unlocked, render_hpp_gate
from operations_roles import roles,can
import operations_reports as reports
from operations_v4_ui import order_view as order_view_v4,stock_view,marketing_view,alerts_view,reports_view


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
    if not can("marketing",secrets):return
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


def _customer_form(c,adding=False):
    cid=c.get('id')
    with st.form(f'crm-form:{cid}:{c.get("version",0)}'):
        a,b=st.columns(2)
        name=a.text_input('Nama pelanggan *',c.get('name',''),max_chars=150,placeholder='Nama lengkap')
        company=b.text_input('Instansi / penerbit',c.get('company',''),max_chars=150)
        phone=a.text_input('Telepon / WhatsApp',c.get('phone',''),max_chars=50)
        email=b.text_input('Email',c.get('email',''),max_chars=160)
        address=st.text_area('Alamat',c.get('address',''),max_chars=700)
        notes=st.text_area('Catatan internal pelanggan',c.get('notes',''),max_chars=1000)
        submit=st.form_submit_button('Simpan pelanggan' if adding else 'Simpan perubahan pelanggan',type='primary',width='stretch')
    if submit:
        saved=execute(lambda:op.save_customer(dict(name=name,company=company,phone=phone,email=email,address=address,notes=notes),cid,c.get('version')),'Pelanggan tersimpan.',rerun=False)
        if saved is not None:
            if adding:
                st.session_state['crm-add-mode']=False
                st.session_state.pop('crm-search',None)
                st.session_state.pop('crm-archived',None)
                st.session_state['crm-select']=saved
            st.session_state['operations_flash']='Pelanggan tersimpan.'
            st.rerun()


def customer_view():
    a,b=st.columns([2,1],vertical_alignment='center')
    a.subheader('Pelanggan',anchor=False)
    if not st.session_state.get('crm-add-mode'):
        with b.container(horizontal=True,horizontal_alignment='right'):
            st.button('Tambah pelanggan',icon=':material/add:',type='primary',width='content',key='crm-add',on_click=lambda:st.session_state.update({'crm-add-mode':True}))
    if st.session_state.get('crm-add-mode'):
        with st.container(key='ops_panel_crm_add'):
            st.markdown('**Tambah pelanggan baru**')
            _customer_form({},adding=True)
            st.button('Batal / kembali ke daftar',key='crm-add-cancel',width='stretch',on_click=lambda:st.session_state.update({'crm-add-mode':False}))
        return
    with st.container(key='ops_panel_customers'):
        search=st.session_state.get('crm-search','')
        archived=st.session_state.get('crm-archived',False)
        records=op.customers(search,archived)
        if not records and not search and not archived and not op.customers('',True,limit=1):
            st.markdown('''<div class="ops-empty"><strong>Belum ada pelanggan</strong>
                <span>Pilih <b>Tambah pelanggan</b> untuk menyimpan kontak pertama. Nama pelanggan cukup untuk memulai.</span></div>''',unsafe_allow_html=True)
            return
        st.text_input('Cari pelanggan',key='crm-search',max_chars=200,placeholder='Nama, instansi, telepon, atau email',icon=':material/search:')
        st.checkbox('Sertakan pelanggan diarsipkan',key='crm-archived')
        if not records:
            st.info('Tidak ada hasil. Coba kata kunci lain atau hapus pencarian.' if search else 'Semua pelanggan diarsipkan. Centang pilihan di atas untuk melihatnya.')
            return
        st.caption(f'{len(records)} pelanggan ditampilkan'+(' · batas 200; gunakan pencarian' if len(records)==200 else ''))
        lookup={c['id']:c for c in records}
        st.dataframe([{'Nama':c['name'],'Instansi':c['company'],'Telepon':c['phone'],'Email':c['email'],'Status':'Aktif' if c['active'] else 'Arsip'} for c in records],hide_index=True,width='stretch',height=min(350,38+35*len(records)))
        if st.session_state.get('crm-select') not in lookup:st.session_state.pop('crm-select',None)
        cid=st.selectbox('Kelola pelanggan',list(lookup),index=None,placeholder='Pilih pelanggan untuk melihat detail',format_func=lambda i:customer_label(lookup[i])+(' · arsip' if not lookup[i]['active'] else ''),key='crm-select')
    if cid is None:return
    c=lookup[cid]
    with st.container(key='ops_panel_crm_detail'):
        st.subheader(c['name'],anchor=False)
        st.caption(customer_label(c)+(' · Aktif' if c['active'] else ' · Diarsipkan'))
        if c['active']:
            st.button('Gunakan pelanggan di kalkulator manual',key=f'crm-draft:{cid}',type='primary',width='stretch',on_click=_customer_to_calculator,args=(c,))
            with st.expander('Edit informasi pelanggan'):_customer_form(c)
        with st.expander('Riwayat penawaran & pesanan pelanggan'):
            records=op.customer_history(cid)
            if not records:st.caption('Belum ada riwayat penawaran resmi.')
            else:st.dataframe([{'Penawaran':number(r['quote_id'],'PLQ'),'Judul':r['title'],'Status penawaran':r['quote_status'],'Harga':rupiah(r['total']) if r['total'] is not None else 'Menunggu','Pesanan':number(r['order_id'],'PLO') if r['order_id'] else '—','Status produksi':r['order_status'] or '—'} for r in records],hide_index=True,width='stretch')
        with st.expander('Pengaturan arsip'):
            st.caption('Arsip tidak menghapus riwayat penawaran dan pesanan.')
            with st.form(f'crm-archive:{cid}:{c["version"]}',border=False):
                confirmed=st.checkbox('Saya mengonfirmasi perubahan status pelanggan.')
                submit=st.form_submit_button('Arsipkan pelanggan' if c['active'] else 'Aktifkan kembali pelanggan',width='stretch')
            if submit:
                if confirmed:execute(lambda:op.set_customer_active(cid,c['version'],not c['active']),'Status pelanggan diperbarui.')
                else:st.warning('Centang konfirmasi terlebih dahulu.')


def _customer_to_calculator(c):
    for field,value in [('customer',c['name']),('shipping_address',c['address'])]:
        k=f'draft:Jumlah halaman saja:{field}';st.session_state[k]=value;st.session_state.pop(f'widget:{k}',None)
    st.session_state['workspace']='Kalkulator Cepat'


def quote_view(secrets):
    st.subheader('Penawaran resmi')
    with st.container(key='ops_panel_quotes'):
        a,b=st.columns([1.4,1]);search=a.text_input('Cari penawaran',max_chars=200,key='quote-search',placeholder='Judul, pelanggan atau nomor PLQ')
        status=b.selectbox('Status',['Semua','Menunggu persetujuan','Disetujui','Ditolak','Dipesan'],key='quote-status')
        records=op.quotes(status,search)
        if not records:
            st.info('Tidak ada penawaran yang sesuai filter.' if search or status!='Semua' else 'Belum ada penawaran. Buat penawaran resmi dari kalkulator.')
            return
        lookup={q['id']:q for q in records}
        st.caption(f'{len(records)} penawaran ditampilkan'+(' · batas 150; gunakan filter' if len(records)==150 else ''))
        st.dataframe([{'Nomor':number(q['id'],'PLQ'),'Judul':q['spec']['title'],'Pelanggan':q['customer']['name'],'Status':q['status'],'Total':rupiah(q['total']) if q['total'] is not None else 'Menunggu','Berlaku sampai':q['valid_until']} for q in records],
                     hide_index=True,width='stretch',height=min(310,38+35*len(records)))
        if st.session_state.get('quote-select') not in lookup:st.session_state.pop('quote-select',None)
        i=st.selectbox('Detail penawaran',list(lookup),index=None,placeholder='Pilih penawaran untuk melihat detail',format_func=lambda i:f'{number(i,"PLQ")} · {lookup[i]["spec"]["title"]} · {lookup[i]["status"]}',key='quote-select')
    if i is None:return
    q=lookup[i];spec=q['spec'];is_expired=expired(q['valid_until'])
    st.subheader(f'{number(i,"PLQ")}',anchor=False)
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
                pay_due=st.date_input('Jatuh tempo pelunasan (opsional)',value=None,min_value=today())
                ok=st.checkbox('Pelanggan sudah menyetujui penawaran ini.')
                submit=st.form_submit_button('Buat pesanan produksi',type='primary')
            if submit:
                if not ok:st.warning('Centang konfirmasi persetujuan pelanggan.')
                else:execute(lambda:op.convert(i,due,pay_due),'Pesanan dibuat. Buka menu Pesanan.')
        if q.get('order_id'):st.caption('Nomor pesanan: '+number(q['order_id'],'PLO'))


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
    cash=reports.cash_breakdown(month)
    a,b=st.columns(2);a.metric('Penerimaan tercatat',rupiah(cash['received']));b.metric('Refund tercatat',rupiah(cash['refunded']))
    a,b=st.columns(2);a.metric('Koreksi pembukuan',rupiah(cash['corrected']));b.metric('Pembayaran neto ledger',rupiah(cash['net']))
    st.caption(f'Pesanan selesai pada bulan ini: {done["count"]}. Koreksi bukan arus kas keluar; refund dicatat setelah dana dikembalikan.')
    a,b=st.columns(2);a.metric('Omzet cetak selesai',rupiah(done['printing']));b.metric('Estimasi laba cetak selesai',rupiah(done['printing']-done['hpp']))
    if data['stages']:st.bar_chart(data['stages'],x='status',y='count')


NAV_ICONS = {
    'Pelanggan':'group', 'Penawaran':'request_quote', 'Pesanan':'assignment',
    'Stok':'inventory_2', 'Marketing':'trending_up', 'Pengingat':'notifications',
    'Dashboard':'dashboard', 'Laporan':'description',
}


def _navigate(section):
    st.session_state['operations-section']=section


def render(secrets):
    rs=roles(secrets)
    if not rs:st.info('Operasional hanya untuk akun Google staf/admin yang diizinkan.');return
    try:
        op.schema()
        if 'operations_flash' in st.session_state:st.success(st.session_state.pop('operations_flash'))
        sections=[]
        if 'marketing' in rs:sections.extend(('Pelanggan','Penawaran'))
        sections.append('Pesanan')
        if 'production' in rs:sections.append('Stok')
        if 'marketing' in rs:sections.append('Marketing')
        sections.append('Pengingat')
        if 'admin' in rs:sections.extend(('Dashboard','Laporan'))
        # Native, keyboard-focusable navigation; only the selected page is executed.
        if st.session_state.get('operations-section') not in sections:
            st.session_state['operations-section']=sections[0]
        page=st.session_state['operations-section']
        with st.container(key='operations_hub'):
            with st.container(key=f'ops_nav_{len(sections)}'):
                for col,section in zip(st.columns(len(sections),gap='small'),sections):
                    col.button(section,icon=f':material/{NAV_ICONS[section]}:',key=f'ops-nav:{section}',type='primary' if page==section else 'secondary',
                               width='stretch',on_click=_navigate,args=(section,))
            if page=='Pelanggan':customer_view()
            elif page=='Penawaran':quote_view(secrets)
            elif page=='Pesanan':order_view_v4(secrets,execute,nonce)
            elif page=='Stok':stock_view(secrets,execute,nonce)
            elif page=='Marketing':marketing_view(secrets,execute)
            elif page=='Pengingat':alerts_view()
            elif page=='Dashboard':dashboard_view(secrets)
            elif page=='Laporan':reports_view(secrets)
    except (ValueError,PermissionError) as e:st.warning(str(e))
    except Exception:st.error('Operasional belum dapat dibuka. Periksa konfigurasi dan izin database.')
