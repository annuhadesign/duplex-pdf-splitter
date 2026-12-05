from display_formats import decimal_one
"""Tampilan HPP untuk pengguna kalkulator; pengubahan biaya tetap khusus admin."""
import streamlit as st
from decimal import Decimal
from print_documents import with_special_discount
from engine import format_rupiah as rp
from production_costs import (COST_KEY, PAPERS, PAPER_COSTS, PAGE_SIZES, A3_AREA, get_costs,
                              calculate_production, size_family, COVERAGE_LEVELS)


def edit_costs(config, version):
    costs = get_costs(config)
    st.subheader('3. Biaya Produksi — Toner, Kertas & Finishing')
    st.caption('HPP untuk menghitung biaya produksi. Harga jual dihitung dari HPP ini dan target margin sesuai metode cetak.')
    st.markdown('**A. HPP toner — tidak termasuk kertas**')
    a, b = st.columns(2)
    costs['toner_a3_100'] = a.number_input(
        'Toner warna / sisi A3 / cakupan 100% (Rp)', min_value=0.0,
        value=float(costs['toner_a3_100']), step=1.0, key=f'hpp-a3-toner:{version}',
        help='Acuan Rp491 untuk satu sisi A3 297 × 420 mm. Ini biaya toner, bukan harga jual dan bukan A3+.',
    )
    costs['bw_toner_per_page'] = b.number_input(
        'Toner BW / halaman semua ukuran (Rp)', min_value=0.0,
        value=float(costs['bw_toner_per_page']), step=1.0, key=f'hpp-bw-toner:{version}',
        help='Acuan lama Rp25 per halaman; tidak dikalikan persentase cakupan.',
    )
    costs = get_costs({COST_KEY: costs})
    toner_rows = []
    for size, (width, height) in PAGE_SIZES.items():
        rate = costs['rates'][size][PAPERS[0]]
        toner_rows.append({'Ukuran': size, 'Dimensi (mm)': f'{width} × {height}',
                           'Luas dibanding A3 (%)': round(width * height / A3_AREA * 100, 4),
                           'HPP toner BW / hlm (Rp)': rate['bw_toner'],
                           'HPP toner warna 100% / hlm (Rp)': rate['coverage_toner_100']})
    st.dataframe(toner_rows, hide_index=True, use_container_width=True,
                 column_config={
                     'HPP toner BW / hlm (Rp)': st.column_config.NumberColumn(format='%.2f'),
                     'HPP toner warna 100% / hlm (Rp)': st.column_config.NumberColumn(format='%.2f'),
                 })
    st.caption('Toner warna 100% per halaman = acuan toner A3 × luas ukuran jadi ÷ luas A3. '
               'Toner perhitungan = tarif tersebut × level cakupan nonputih per halaman. '
               'Level dibulatkan ke atas: 20%, 40%, 60%, 80%, 100%; 0% tetap 0%. Contoh 4% memakai level 20% (faktor 0,20). '
               'Pembagian ini memakai luas, bukan jumlah halaman dalam susunan 2-up/4-up. Acuan ukuran jadi belum menambah luas bleed.')
    st.markdown('**B. HPP kertas — terpisah dari toner**')
    paper_rows = [{'Ukuran': size, 'Kertas': paper, 'HPP kertas / hlm (Rp)': costs['rates'][size][paper]['paper']}
                  for size in PAPER_COSTS for paper in PAPERS]
    edited = st.data_editor(
        paper_rows, key=f'hpp-paper-v3:{version}', hide_index=True, use_container_width=True,
        disabled=['Ukuran', 'Kertas'], num_rows='fixed',
        column_config={'HPP kertas / hlm (Rp)': st.column_config.NumberColumn(
            min_value=0, step=1, format='%d', required=True)},
    )
    for row in edited:
        costs['rates'][row['Ukuran']][row['Kertas']]['paper'] = row['HPP kertas / hlm (Rp)']
    st.caption('Biaya kertas per halaman mengikuti acuan produksi yang sudah disimpan. '
               'Biaya ini tidak dikalikan cakupan toner. Kertas dan toner dijumlahkan sebelum target margin diterapkan.')
    st.markdown('**C. HPP finishing & operasional**')
    costs['finishing'] = st.number_input(
        'HPP finishing + operasional / eks (Rp)', min_value=0,
        value=int(costs['finishing']), step=500, key=f'hpp-finishing:{version}',
    )
    st.caption('HPP isi = kertas + toner. Finishing ditambahkan sekali per eksemplar. '
               'Laba = pendapatan cetak setelah diskon − HPP; margin = laba ÷ pendapatan cetak × 100%.')
    return costs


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
    finish_cost = sum((Decimal(str(row['unit'])) for row in hpp['rows']
                       if row['label'] == 'Finishing + operasional'), Decimal(0))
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
        ('Finishing / penjilidan sebelum diskon', result['finishing']),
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


def render_production(config, size, paper, qty, color, bw, result, *, show_title=True, page_coverage=None, color_pages=None):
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
                                   result.get('subtotal', result['total']), page_coverage=page_coverage, color_pages=color_pages)
    except ValueError as exc:
        st.error(f'HPP belum dapat dihitung: {exc}')
        return

    render_page_cost_details(config, size, paper, color + bw, hpp, result)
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
    sizes = list(draft['prices'])
    size = a.selectbox('Ukuran simulasi', sizes, key='hpp-sim-size')
    paper = b.selectbox('Kertas simulasi', list(PAPERS), key='hpp-sim-paper')
    bw = a.number_input('Halaman BW simulasi', min_value=0, value=100, key='hpp-sim-bw')
    color = b.number_input('Halaman warna simulasi', min_value=0, value=0, key='hpp-sim-color')
    mode = a.selectbox('Mode simulasi', ['Duplex (Bolak-balik)', 'Simplex (Satu Sisi)'], key='hpp-sim-mode')
    binding = b.selectbox('Jilid simulasi', ['Soft Cover', 'Hard Cover'], key='hpp-sim-binding')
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
                           full_color_complexity_mode=use_c70, page_toner_pcts=coverage)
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

