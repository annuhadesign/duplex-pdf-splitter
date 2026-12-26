from display_formats import decimal_one
"""Tampilan HPP untuk pengguna kalkulator; pengubahan biaya tetap khusus admin."""
import streamlit as st
from decimal import Decimal
from print_documents import with_special_discount
from engine import format_rupiah as rp
from production_costs import COST_KEY, PAGE_SIZES, get_costs, calculate_production, size_family, COVERAGE_LEVELS
from catalog import (SIZE_LABELS, available, package_options, PACK_LEGACY, PACK_DETAIL,
                     LEGACY_BINDINGS, NONE_LAMINATION, optional_amount)
import pandas as pd


def _number(value):
    return None if value is None or pd.isna(value) else int(value) if float(value).is_integer() else float(value)


def _edit_catalog(entries, group, key):
    """Matrix per size. Rename/add new labels; removed rows are kept inactive."""
    fields = [('rates', 'HPP')]
    if group == 'covers':
        fields.append(('print_rates', 'Cetak cover'))
    if group == 'bindings':
        fields.append(('sale_overrides', 'Jual khusus jilid'))
    names = {f'{label} {size}': (field, size) for field, label in fields for size in PAGE_SIZES}
    rows = [{'Nama': name, 'Aktif': row['active'],
             **{col: row.get(field, {}).get(size) for col, (field, size) in names.items()}}
            for name, row in entries.items()]
    df = pd.DataFrame(rows, columns=['Nama', 'Aktif', *names])
    df['Nama'] = df['Nama'].astype('string')
    df['Aktif'] = df['Aktif'].astype('boolean')
    for col in names:
        df[col] = pd.to_numeric(df[col], errors='coerce').astype('Float64')
    cols = {'Nama': st.column_config.TextColumn('Nama bahan/jilid', required=True, max_chars=100),
            'Aktif': st.column_config.CheckboxColumn('Aktif', default=False)}
    cols.update({col: st.column_config.NumberColumn(col + ' (Rp)', min_value=0, step=1, format='%d')
                 for col in names})
    edited = st.data_editor(df, num_rows='dynamic', hide_index=True, key=key, use_container_width=True,
                            column_config=cols)
    out = {}
    for row in edited.to_dict('records'):
        name = row['Nama']
        if pd.isna(name) or not str(name).strip():
            if (not pd.isna(row['Aktif']) and row['Aktif']) or any(not pd.isna(row[c]) for c in names):
                raise ValueError('Nama bahan wajib diisi.')
            continue
        name = str(name).strip()
        if name.casefold() in {n.casefold() for n in out}:
            raise ValueError('Nama bahan tidak boleh duplikat.')
        item = {'active': bool(row['Aktif']) if not pd.isna(row['Aktif']) else False}
        for col, (field, size) in names.items():
            val = _number(row[col])
            optional_amount(val, col)
            item.setdefault(field, {})[size] = val
        out[name] = item
    # Deletion = archive/inactivate; never lose previously entered rates.
    for name, item in entries.items():
        if name not in out and name.casefold() not in {n.casefold() for n in out}:
            out[name] = dict(item, active=False)
    return out


def edit_costs(config, version):
    costs = get_costs(config)
    st.subheader('3. Master bahan & HPP produksi')
    st.caption('Kosong = tidak tersedia. Nol hanya jika memang tanpa biaya. Geser tabel untuk ukuran lainnya.')
    a, b = st.columns(2)
    def numeric(value):
        return float(value) if value is not None else None
    costs['toner_a3_100'] = a.number_input('HPP toner warna / sisi A3 / cakupan 100% (Rp)', min_value=0.0,
                           value=numeric(costs['toner_a3_100']), step=1.0, key=f'toner-color:{version}')
    costs['bw_toner_per_page'] = b.number_input('HPP toner BW / halaman (Rp)', min_value=0.0,
                           value=numeric(costs['bw_toner_per_page']), step=1.0, key=f'toner-bw:{version}')
    st.caption('Cakupan warna tetap memakai luas A3 dan level per halaman 20%, 40%, 60%, 80%, 100%; 0% tetap nol.')
    tabs = st.tabs(['Kertas isi', 'Kertas cover', 'Laminasi', 'Penjilidan', 'Paket lama'])
    captions = {
        'papers': 'HPP per halaman (bukan per lembar fisik), mengikuti konvensi kalkulator lama.',
        'covers': 'HPP bahan cover dan HPP cetak cover per eksemplar, termasuk kebutuhan bahan sesuai ukuran jadi.',
        'laminations': 'HPP laminasi per eksemplar. Pilihan tanpa laminasi sudah tersedia otomatis.',
        'bindings': 'HPP jilid & operasional per eks (termasuk karton/endpaper hardcover jika diperlukan). '
                    'Jual khusus jilid opsional, bukan harga seluruh buku; kosong = hitung otomatis sesuai margin.',
    }
    catalog = costs['catalog']
    for tab, group in zip(tabs[:4], captions):
        with tab:
            st.caption(captions[group])
            st.caption('Tambah baris dengan +. Nonaktifkan bahan yang tidak dijual; tarif lama tetap tersimpan.')
            catalog[group] = _edit_catalog(catalog[group], group, f'catalog:{group}:{version}')
    with tabs[4]:
        costs['legacy_enabled'] = st.checkbox('Pertahankan pilihan paket finishing lama',
                                             value=costs['legacy_enabled'], key=f'legacy-enabled:{version}')
        costs['finishing'] = st.number_input('HPP paket finishing lama per eks (Rp)', min_value=0,
                        value=int(costs['finishing']) if costs['finishing'] is not None else None,
                        step=500, key=f'legacy-cost:{version}')
        st.info('Paket lama mencakup finishing gabungan sebagaimana perhitungan sebelumnya. '
                'Untuk merinci cover/laminasi/jilid, pilih paket terpisah; biaya lama tidak dijumlahkan lagi.')
    return get_costs({COST_KEY: costs})


def detailed_rupiah(value):
    """Dua desimal untuk tampilan; tidak mengubah nominal perhitungan."""
    return 'Rp ' + f'{value:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def page_cost_breakdown(config, size, paper, total_pages, hpp, result):
    """Alokasi biaya/harga dasar untuk UI, tidak mengubah harga atau dokumen.

    Semua angka per halaman hanya mencakup kertas dan toner dalam SATU buku.
    Finishing tidak dialokasikan ke halaman. Nilai jual komponen isi mengikuti
    proporsi HPP terhadap harga isi yang sudah dihitung mesin pricing, sehingga
    pengali simplex dan target margin tetap konsisten dengan hasil pesanan.
    """
    if total_pages <= 0 or not hpp.get('complete') or result.get('pricing_model') != 'hpp_margin':
        return []
    pages = Decimal(str(total_pages))
    rate = get_costs(config)['rates'][size_family(size)][paper]
    paper_cost = Decimal(str(rate['paper'])) * pages
    finish_cost = Decimal(str(hpp['finishing_cost']))
    book_cost = Decimal(str(hpp['unit_cost']))
    content_cost = book_cost - finish_cost
    toner_cost = content_cost - paper_cost
    content_sale = Decimal(str(result['content_price']))
    paper_sale = content_sale * paper_cost / content_cost if content_cost else Decimal(0)
    toner_sale = content_sale - paper_sale
    parts = [
        ('paper', 'Kertas isi', paper_cost, paper_sale),
        ('toner', 'Toner isi', toner_cost, toner_sale),
        ('content', 'Subtotal isi', content_cost, content_sale),
    ]
    return [{'key': key, 'label': label, 'hpp_page': cost / pages, 'sale_page': sale / pages,
             'hpp_book': cost, 'sale_book': sale} for key, label, cost, sale in parts]


def render_page_cost_details(config, size, paper, total_pages, hpp, result):
    parts = page_cost_breakdown(config, size, paper, total_pages, hpp, result)
    if not parts:
        return
    st.markdown('**Rincian HPP & Harga Jual Isi per Halaman**')
    st.caption(f'Rata-rata dari {total_pages} halaman dalam satu buku. Harga jual dasar '
               f'memakai target margin {result["target_margin_pct"]:g}% dan pengali harga yang berlaku, '
               'sebelum pembulatan dan diskon.')
    st.dataframe([
        {'Komponen': part['label'], 'HPP / hlm': detailed_rupiah(part['hpp_page']),
         'Jual / hlm': detailed_rupiah(part['sale_page'])}
        for part in parts
    ], hide_index=True, use_container_width=True)
    content = next(part for part in parts if part['key'] == 'content')
    st.markdown(f'**Harga jual isi rata-rata: {detailed_rupiah(content["sale_page"])}/hlm**, '
                'hanya kertas + toner, sebelum pembulatan dan diskon.')
    st.caption('Harga per halaman = harga kertas isi + harga toner isi. '
               'Finishing ditampilkan terpisah per buku pada Rincian Harga Jual Cetak di bawah.')
    st.caption('Kertas dan toner pada kolom harga jual menunjukkan pembagian harga isi, '
               'bukan tarif yang ditagihkan terpisah. Pada cetak campuran, rata-rata mencakup '
               'seluruh halaman kedua mesin. Tampilan dibulatkan dua desimal; perhitungan tetap memakai nilai presisi.')


def render_sale_details(result, qty):
    """Rincian harga jual untuk UI; tidak diteruskan ke teks nota/penawaran."""
    if result.get('pricing_model') != 'hpp_margin':
        return
    st.markdown('**Rincian Harga Jual Cetak**')
    components = [
        ('Cetak isi sebelum diskon', result['content_price']),
        *[(row['label'] + ' (jual)', row['sale']) for row in result.get('finishing_sale_parts', [])],
        ('Pembulatan harga normal', result['rounding_unit']),
        ('Harga normal', result['unit_normal']),
        ('Potongan diskon oplah', -result['volume_discount_unit']),
        ('Potongan diskon khusus', -result['special_discount_unit']),
        ('Harga cetak akhir (termasuk finishing)', result['unit']),
    ]
    st.dataframe([{'Komponen harga jual': label, 'Per eks': detailed_rupiah(value),
                   'Total pesanan': detailed_rupiah(value * qty)} for label, value in components],
                 hide_index=True, use_container_width=True)
    st.caption('Harga finishing di atas sudah termasuk dalam harga per eks. Diskon oplah dan diskon khusus '
               'memotong harga cetak lengkap; rincian finishing tidak dicantumkan terpisah di nota pelanggan.')


def content_volume_prices(result, total_pages, dp_percent):
    """Alokasi diskon oplah aktual ke isi, tanpa finishing/pembulatan buku.

    Retensi diambil dari nominal diskon yang benar-benar berlaku, termasuk
    pembatasan harga minimum, bukan persentase jenjang yang mungkin dibatasi.
    Tidak mengubah tagihan atau menghitung ulang PDF.
    """
    if total_pages <= 0 or result.get('pricing_model') != 'hpp_margin':
        return []
    base = Decimal(str(result['content_price'])) / Decimal(str(total_pages))
    rows = []
    for qty in (1, 100, 500, 1000):
        quote = with_special_discount(result, 0, qty, dp_percent)
        normal = Decimal(str(quote['unit_normal']))
        retained = Decimal(str(quote['unit_after_volume'])) / normal if normal else Decimal(1)
        after = base * retained
        rows.append({'qty': qty, 'before': base, 'after': after,
                     'saving': base - after, 'discount_pct': (1 - retained) * 100,
                     'capped': quote['volume_discount_capped']})
    return rows


def render_content_volume_prices(result, total_pages, dp_percent):
    rows = content_volume_prices(result, total_pages, dp_percent)
    if not rows:
        return
    st.subheader('Harga Isi per Halaman Setelah Diskon Oplah')
    st.caption(f'Harga isi dasar {detailed_rupiah(rows[0]["before"])}/hlm = kertas + toner. '
               f'Rata-rata dari {total_pages} halaman; finishing tetap dihitung terpisah per buku.')
    st.dataframe([
        {'Jumlah (eks)': row['qty'], 'Diskon oplah aktual': f'{row["discount_pct"]:.2f}%',
         'Harga isi / hlm': detailed_rupiah(row['after']),
         'Hemat / hlm': detailed_rupiah(row['saving'])}
        for row in rows
    ], hide_index=True, use_container_width=True)
    st.caption('Harga isi setelah diskon = harga isi dasar × (1 − diskon oplah aktual). '
               'Rincian ini belum memasukkan pembulatan harga buku atau diskon khusus. '
               'Nilai ditampilkan dua desimal; harga per buku tetap mengikuti perhitungan lengkap pada penawaran.')
    if any(row['capped'] for row in rows):
        st.info('Sebagian diskon oplah dibatasi harga minimum aman; tabel memakai potongan aktual yang diizinkan.')


def render_production(config, size, paper, qty, color, bw, result, *, show_title=True, show_sale_details=True, page_coverage=None, color_pages=None):
    if show_title:
        st.subheader('HPP & Laba Cetak')
    st.caption(f'Rincian biaya produksi · {size} · {paper} · {qty:,} eks'.replace(',', '.'))
    if page_coverage is not None:
        st.caption('Cakupan asli menghitung area nonputih, termasuk warna, hitam, dan abu-abu; setiap area dihitung sekali. '
                   'Untuk halaman yang dicetak berwarna, cakupan dibulatkan ke atas ke level 20%, 40%, 60%, 80%, atau 100% per halaman. '
                   'Halaman kosong 0% tetap 0%; toner hitam putih memakai tarif tetap. Harga jual mengikuti HPP perhitungan dan target margin.')
    else:
        st.caption('Pendapatan memakai subtotal cetak setelah diskon. Toner BW memakai tarif tetap; toner warna tanpa data cakupan diasumsikan 100% luas halaman.')
    try:
        hpp = calculate_production(config, size, paper, qty, color, bw,
                                   result.get('subtotal', result['total']), page_coverage=page_coverage, color_pages=color_pages,
                                   binding=result.get('binding', 'Soft Cover'), cover=result.get('cover'), lamination=result.get('lamination'))
    except ValueError as exc:
        st.error(f'HPP belum dapat dihitung: {exc}')
        return

    render_page_cost_details(config, size, paper, color + bw, hpp, result)
    if show_sale_details:
        render_sale_details(result, qty)

    if page_coverage is not None and hpp['coverage_rate'] is not None and hpp['c70_pages']:
        rate_text = f"{hpp['coverage_rate']:,.2f}".replace(',', '_').replace('.', ',').replace('_', '.')
        st.caption(f"Cakupan asli {hpp['c70_pages']} halaman warna: {decimal_one(hpp['coverage_sum'])}% "
                   f"(rata-rata {decimal_one(hpp['coverage_avg'])}%). "
                   f"Setelah pembulatan per halaman: {hpp['coverage_pricing_sum']}% "
                   f"(rata-rata {decimal_one(hpp['coverage_pricing_avg'])}%) = {decimal_one(hpp['coverage_pricing_equivalent'])} halaman penuh. "
                   f"Toner/eks = Rp {rate_text} × {decimal_one(hpp['coverage_pricing_equivalent'])}. "
                   'Acuan toner mengikuti luas ukuran jadi terhadap A3; perhitungan memakai nilai presisi.')
        with st.expander('Sebaran level cakupan halaman warna', expanded=False):
            levels = (0, *COVERAGE_LEVELS) if hpp['coverage_level_counts'][0] else COVERAGE_LEVELS
            st.dataframe([
                {'Level cakupan': f'{level}%', 'Jumlah halaman': hpp['coverage_level_counts'][level],
                 'HPP toner / eks': detailed_rupiah(hpp['coverage_level_counts'][level] * hpp['coverage_rate'] * level / 100)}
                for level in levels
            ], hide_index=True, use_container_width=True)
            st.caption('Jumlah halaman hanya untuk halaman yang dicetak berwarna, termasuk pasangan bolak-baliknya. '
                       'Nilai asli tersimpan; halaman hitam putih memakai tarif toner tetap.')
        st.caption(f'Estimasi HPP dari cakupan asli {detailed_rupiah(hpp["unit_cost_raw_coverage"])}/eks; '
                   f'HPP perhitungan setelah level {detailed_rupiah(hpp["unit_cost"])}/eks. '
                   f'Selisih cadangan pembulatan {detailed_rupiah(hpp["coverage_reserve_unit"])}/eks. '
                   'Batas diskon dan margin di bawah memakai HPP perhitungan setelah level.')

    def money(value):
        return 'Belum lengkap' if value is None else rp(value)

    rows = []
    for item in hpp['rows']:
        label = item['label']
        if item['pages'] is not None:
            rate_label = money(item['rate'])
            label += f" ({item['pages']} hlm × {rate_label})"
        rows.append({'Komponen': label, 'Per eks': money(item['unit']), 'Total pesanan': money(item['total'])})
    if result.get('pricing_model') == 'hpp_margin':
        rows.extend([
            {'Komponen': 'Harga normal sebelum diskon', 'Per eks': money(result['unit_normal']),
             'Total pesanan': money(result['unit_normal'] * qty)},
            {'Komponen': 'Harga minimum aman', 'Per eks': money(result['minimum_unit']),
             'Total pesanan': money(result['minimum_unit'] * qty)},
        ])
    rows.extend([
        {'Komponen': 'HPP perhitungan produksi', 'Per eks': money(hpp['unit_cost']), 'Total pesanan': money(hpp['total_cost'])},
        {'Komponen': 'Pendapatan cetak', 'Per eks': money(hpp['sales_unit']), 'Total pesanan': money(hpp['sales_total'])},
        {'Komponen': 'Laba cetak', 'Per eks': money(hpp['profit_unit']), 'Total pesanan': money(hpp['profit_total'])},
    ])
    st.dataframe(rows, hide_index=True, use_container_width=True)
    if not hpp['complete']:
        st.warning('HPP belum lengkap: ' + '; '.join(hpp['missing']) + '. Lengkapi di Admin Tarif.')
    else:
        margin = f"{hpp['margin_pct']:.2f}%" if hpp['margin_pct'] is not None else 'Tidak terdefinisi (pendapatan Rp0)'
        st.markdown(f'**Margin laba cetak (HPP perhitungan): {margin}**')
        if hpp['profit_total'] < 0:
            st.error(f'Harga jual di bawah HPP. Rugi cetak {rp(-hpp["profit_total"])} untuk pesanan ini.')
        elif hpp['profit_total'] == 0:
            st.info('Pendapatan cetak sama dengan HPP (impas).')
    if result.get('pricing_model') == 'hpp_margin':
        st.caption(f'Target margin dasar {result["target_margin_pct"]:g}% · minimum setelah diskon '
                   f'{result["minimum_margin_pct"]:g}% · sisa diskon khusus aman {result["max_discount_pct"]:.2f}% setelah diskon oplah. '
                   'Margin aktual dapat lebih tinggi akibat pembulatan atau pengali harga.')
        if result['content_price_factor'] != 1 or result['finishing_price_factor'] != 1:
            st.caption(f'Pengali harga isi {result["content_price_factor"]:g}×; '
                       f'pengali harga finishing {result["finishing_price_factor"]:g}×. '
                       'HPP tetap memakai biaya yang tercatat; periksa biaya produksi simplex/hardcover sebelum menawarkan harga.')
    if result.get('adjustment', 0):
        st.caption(f'Biaya penyesuaian berkas {rp(result["adjustment"])} tidak masuk laba cetak '
                   'karena biaya pengerjaannya belum ditentukan.')
    st.caption('Margin = laba cetak ÷ pendapatan cetak × 100%. Ini laba berdasarkan komponen HPP di atas, '
               'bukan laporan laba bersih perusahaan. Angka internal tidak disertakan dalam nota atau estimasi pelanggan.')


def render_simulation(draft, calculate):
    st.markdown('**Simulasi HPP & laba sebelum disimpan**')
    a, b = st.columns(2)
    costs = get_costs(draft)
    sizes = [size for size in SIZE_LABELS if available(costs, 'papers', size) and package_options(costs, size)]
    if not sizes:
        st.info('Lengkapi tarif bahan sebelum simulasi.')
        return
    size = a.selectbox('Ukuran simulasi', sizes, key='hpp-sim-size')
    paper = b.selectbox('Kertas simulasi', available(costs, 'papers', size), key='hpp-sim-paper')
    pack = st.selectbox('Paket finishing simulasi', package_options(costs, size), key='hpp-sim-package')
    cover = lamination = None
    if pack == PACK_DETAIL:
        cover = a.selectbox('Cover simulasi', available(costs, 'covers', size), key='hpp-sim-cover')
        lamination = b.selectbox('Laminasi simulasi', [NONE_LAMINATION, *available(costs, 'laminations', size)], key='hpp-sim-lam')
    bindings = LEGACY_BINDINGS if pack == PACK_LEGACY else available(costs, 'bindings', size)
    bw = a.number_input('Halaman BW simulasi', min_value=0, value=100, key='hpp-sim-bw')
    color = b.number_input('Halaman warna simulasi', min_value=0, value=0, key='hpp-sim-color')
    mode = a.selectbox('Mode simulasi', ['Duplex (Bolak-balik)', 'Simplex (Satu Sisi)'], key='hpp-sim-mode')
    binding = b.selectbox('Jilid simulasi', bindings, key='hpp-sim-binding')
    qty = st.number_input('Jumlah eks simulasi', min_value=1, value=10, key='hpp-sim-qty')
    use_c70 = st.checkbox('Seluruh halaman simulasi dicetak di C70', value=True, key='hpp-sim-c70')
    coverage = None
    if use_c70:
        average = st.number_input('Cakupan asli tiap halaman simulasi (%)', min_value=0.0, max_value=100.0,
                                  value=10.85, step=0.1, key='hpp-sim-coverage')
        st.caption('Simulasi menganggap semua halaman memiliki cakupan yang sama, lalu membulatkan tiap halaman ke level atasnya. '
                   'Unggah PDF untuk memakai cakupan berbeda per halaman.')
        coverage = {p: average for p in range(1, color + bw + 1)}
    if not color + bw:
        st.info('Isi jumlah halaman untuk melihat simulasi HPP dan laba.')
        return
    discount = st.number_input('Diskon khusus simulasi (%)', min_value=0.0, max_value=100.0,
                               value=0.0, step=1.0, key='hpp-sim-special-discount')
    try:
        result = calculate(draft, size, paper, mode, binding, qty, color, bw,
                           full_color_complexity_mode=use_c70, page_toner_pcts=coverage, cover=cover, lamination=lamination)
        result = with_special_discount(result, discount, qty, draft['dp'])
    except ValueError as exc:
        st.error(f'Simulasi belum dapat ditagihkan: {exc}')
        return
    st.caption(f'Harga kalkulasi {rp(result["unit_before_rounding"])}/eks → '
               f'harga normal {rp(result["unit_normal"])}/eks · '
               f'harga setelah diskon khusus {rp(result["unit"])}/eks.')
    st.caption(f'Target margin {result["target_margin_pct"]:g}% · '
               f'margin minimum {result["minimum_margin_pct"]:g}% · diskon oplah aktual '
               f'{result["volume_discount_pct"]:.2f}% (jenjang {result["volume_discount_requested_pct"]:g}%).')
    if result['volume_discount_capped']:
        st.info('Diskon oplah simulasi dibatasi pada harga minimum aman.')
    if result['coverage_assumed_full']:
        st.caption('Tanpa data cakupan: toner halaman warna diasumsikan 100%.')
    render_production(draft, size, paper, qty, color + bw if use_c70 else color, 0 if use_c70 else bw,
                      result, show_title=False, page_coverage=coverage)

