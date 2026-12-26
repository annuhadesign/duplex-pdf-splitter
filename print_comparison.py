from display_formats import decimal_one
"""Three print routes share one PDF measurement and the existing price policy."""
import csv
import html
import io
from decimal import Decimal

from engine import classify_pdf_pages, add_duplex_pairs, parse_page_input, SPLIT_CHOICES
from pricing import calculate_margin, ROUTE_LABELS
from print_documents import with_special_discount, rupiah, safe_filename

ROUTES = ('bw', 'c70', 'mixed')
LABELS = ROUTE_LABELS
PICK_LABELS = {'bw': 'Pilih full hitam putih', 'c70': 'Pilih full warna', 'mixed': 'Pilih sebagian warna'}


def effective_route(route, job):
    """A mixed selection using just one machine must use that machine's tariff."""
    if route == 'mixed' and not job['error']:
        if not job['colors']:
            return 'bw'
        if not job['blacks']:
            return 'c70'
    return route


def selected_route_label(route, job):
    actual = effective_route(route, job)
    return LABELS[route] if actual == route else f'{LABELS[route]} (hasil: {LABELS[actual]})'


def route_assignments(analysis, mode, split_method=SPLIT_CHOICES[0], *,
                      sensitivity=25, min_pct=0.10, selection='', roman=0, pair=True):
    total = analysis['total']
    pages = list(range(1, total + 1))
    detected = classify_pdf_pages(analysis, sensitivity, min_pct)
    common = {'coverage': analysis['coverage'], 'detected_colors': detected}
    jobs = {
        'bw': dict(common, colors=[], blacks=pages, selected_colors=[], added_pairs=[], error=''),
        'c70': dict(common, colors=pages, blacks=[], selected_colors=pages, added_pairs=[], error=''),
    }
    try:
        if split_method == SPLIT_CHOICES[0]:
            selected = detected
            use_pairs = mode.startswith('Duplex')
        elif split_method == SPLIT_CHOICES[1]:
            if isinstance(roman, bool) or int(roman) != roman or not 0 <= roman <= total:
                raise ValueError('Jumlah halaman Romawi harus berada dalam jumlah halaman PDF.')
            selected, _, errors, _ = parse_page_input(selection, total, int(roman))
            if errors:
                raise ValueError(' • '.join(errors))
            use_pairs = pair and mode.startswith('Duplex')
        else:
            raise ValueError('Cara menentukan sebagian halaman warna belum dikenali.')
        assigned = add_duplex_pairs(selected, total) if use_pairs else selected
        selected_set = set(assigned)
        jobs['mixed'] = dict(common, colors=assigned,
                             blacks=[p for p in pages if p not in selected_set],
                             selected_colors=selected,
                             added_pairs=sorted(selected_set - set(selected)), error='')
    except ValueError as exc:
        jobs['mixed'] = dict(common, colors=[], blacks=[], selected_colors=[], added_pairs=[], error=str(exc))
    return jobs


def comparison_quotes(config, jobs, size, paper, mode, binding, qty, special_discount=0, *, cover=None, lamination=None):
    """Keep failures local to their route; never silently choose another route."""
    entries = {}
    for route in ROUTES:
        job = jobs[route]
        base, quote, error = None, None, job['error']
        if not error:
            try:
                base = calculate_margin(config, size, paper, mode, binding, qty,
                                        len(job['colors']), len(job['blacks']),
                                        page_toner_pcts=job['coverage'],
                                        color_pages_list=job['colors'], print_route=effective_route(route, job), cover=cover, lamination=lamination)
                quote = with_special_discount(base, special_discount, qty, config['dp'])
            except (ValueError, KeyError, TypeError) as exc:
                error = str(exc)
        entries[route] = {'job': job, 'base': base, 'quote': quote, 'error': error}
    return entries


def content_page_price(quote, total_pages):
    """Allocate actual discounts to content only; book rounding stays separate."""
    normal = Decimal(str(quote['unit_normal']))
    retained = Decimal(str(quote['unit'])) / normal if normal else Decimal(1)
    return Decimal(str(quote['content_price'])) / total_pages * retained


def detailed_money(value):
    return 'Rp ' + f'{value:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def render_choices(entries, qty, selected, on_select):
    import streamlit as st
    from preflight_ui import help_heading
    help_heading('Bandingkan & pilih jenis cetak isi',
                 'Subtotal untuk cetak saja, sebelum penyesuaian berkas, ongkir, dan biaya tambahan. '
                 'Harga isi/hlm memakai alokasi diskon aktual tanpa finishing dan pembulatan harga buku.\n\n'
                 'Cakupan halaman warna dibulatkan ke atas per halaman: 20%, 40%, 60%, 80%, atau 100%. '
                 'Halaman kosong 0% tetap 0%. Level rata-rata dihitung setelah pembulatan tiap halaman.',
                 'route-info')
    st.caption(f'Untuk {qty:,} eksemplar · spesifikasi dan diskon yang sama. Harga per eks sudah termasuk finishing.'.replace(',', '.'))
    columns = st.columns(3, gap='small')
    for route, column in zip(ROUTES, columns):
        entry = entries[route]
        quote, job = entry['quote'], entry['job']
        active = selected == route
        with column, st.container(key=f'route_card_{route}', border=True):
            badge = 'Digunakan untuk pesanan' if active and not entry['error'] else 'Pilihan belum valid' if active else 'Pilihan cetak'
            st.markdown(f'<div class="route-badge {"active" if active else ""}">{badge}</div>'
                        f'<h3 class="route-title">{LABELS[route]}</h3>', unsafe_allow_html=True)
            st.caption(f'{len(job["colors"])} hlm warna · {len(job["blacks"])} hlm hitam putih' if not job['error'] else 'Periksa pilihan halaman warna')
            if quote:
                st.markdown(f'<div class="route-price">{rupiah(quote["unit"])}<small>/eks</small></div>', unsafe_allow_html=True)
                st.markdown(f'**Subtotal: {rupiah(quote["total"])}**')
                rate = content_page_price(quote, len(job['colors']) + len(job['blacks']))
                st.caption(f'Isi {detailed_money(rate)}/hlm · tanpa finishing')
                production = quote['production']
                if production.get('c70_pages', 0):
                    coverage_text = (f'Cakupan asli: {decimal_one(production["coverage_avg"])}%<br>'
                                     f'Level rata-rata: {decimal_one(production["coverage_pricing_avg"])}%')
                else:
                    coverage_text = 'Toner hitam putih<br>Tarif tetap per halaman'
                st.markdown(f'<div class="route-coverage">{coverage_text}</div>', unsafe_allow_html=True)
            else:
                st.warning('Harga belum tersedia')
            st.button(PICK_LABELS[route], key=f'choose-route-{route}',
                      type='primary' if active else 'secondary', use_container_width=True,
                      disabled=bool(entry['error']), on_click=on_select, args=(route,))
    mixed = entries['mixed']['job']
    if not mixed['error'] and effective_route('mixed', mixed) != 'mixed':
        st.caption(f'Hasil pemilahan sebagian warna: {LABELS[effective_route("mixed", mixed)]}. '
                   'Seluruh halaman memakai satu mesin, sehingga harga dan margin mengikuti opsi mesin tersebut.')
    for route in ROUTES:
        if entries[route]['error']:
            st.warning(f'{LABELS[route]}: {entries[route]["error"]}')
    if not selected:
        st.info('Pilih salah satu jenis cetak isi untuk menyiapkan nota dan PDF unduhan.')
    elif not entries[selected]['error']:
        st.success(f'Digunakan untuk pesanan: {LABELS[selected]}. Nota dan PDF unduhan mengikuti pilihan ini.')


def build_route_offers(entries, dp_percent, special_discount=0):
    rows = []
    for qty in range(1, 1001):
        row = {'quantity': qty, 'quotes': {}, 'errors': {}}
        for route in ROUTES:
            try:
                if entries[route]['base'] is None:
                    raise ValueError(entries[route]['error'] or 'Analisis belum tersedia.')
                row['quotes'][route] = with_special_discount(entries[route]['base'], special_discount, qty, dp_percent)
            except ValueError as exc:
                row['quotes'][route] = None
                row['errors'][route] = str(exc)
        rows.append(row)
    return rows


def comparison_offer_text(rows, title, specification):
    lines = ['*PERBANDINGAN CARA CETAK — LITNUS PRINTLAB*', f'Judul: {title}', specification, '',
             'Jumlah | ' + ' | '.join(f'{LABELS[route]}/eks' for route in ROUTES)]
    for row in rows:
        values = [rupiah(row['quotes'][route]['unit']) if row['quotes'][route] else 'Belum tersedia' for route in ROUTES]
        lines.append(f'{row["quantity"]} eks | ' + ' | '.join(values))
    lines += ['', 'Harga per eks sudah termasuk isi dan finishing sesuai spesifikasi.',
              'Belum termasuk ongkir, penyesuaian berkas, biaya tambahan, dan pajak jika berlaku.']
    return '\n'.join(lines)


def comparison_offer_html(rows, title, specification, *, scroll=False):
    body = []
    for row in rows:
        cells = ''.join(f'<td>{rupiah(row["quotes"][route]["unit"]) if row["quotes"][route] else "Belum tersedia"}</td>' for route in ROUTES)
        body.append(f'<tr><td>{row["quantity"]:,}</td>{cells}</tr>'.replace(',', '.'))
    return (
        '<style>.route-offer{font-family:Arial,sans-serif;background:white;color:#163b3a;'
        'border:1px solid #c6dfda;border-radius:16px;padding:22px;margin:12px 0;max-width:100%;}'
        '.route-offer h3{color:#086e68!important;margin:0 0 12px!important;}'
        '.route-offer p{font-size:14px;line-height:1.5;white-space:pre-wrap;color:#355652;}'
        '.route-offer table{border-collapse:collapse;width:100%;font-size:14px;min-width:470px;}'
        '.route-offer th,.route-offer td{text-align:center!important;vertical-align:middle;padding:9px;border-bottom:1px solid #dae8e4;}'
        '.route-offer th{background:#087e77;color:white}.route-offer tr:nth-child(even){background:#eff8f5}'
        '.route-offer .table-scroll{overflow:auto}.route-offer.all .table-scroll{max-height:600px}'
        '.route-offer.all th{position:sticky;top:0}@media print{.route-offer .table-scroll{max-height:none!important;overflow:visible}thead{display:table-header-group}}'
        f'</style><div class="route-offer {"all" if scroll else ""}"><h3>LITNUS PRINTLAB · PERBANDINGAN CARA CETAK</h3>'
        f'<p><b>{html.escape(title)}</b><br>{html.escape(specification)}</p>'
        '<div class="table-scroll"><table><thead><tr><th>Jumlah (eks)</th>'
        + ''.join(f'<th>{html.escape(LABELS[route])} / eks</th>' for route in ROUTES)
        + '</tr></thead><tbody>'
        + ''.join(body) + '</tbody></table></div>'
        '<p>Harga per eks termasuk isi dan finishing sesuai spesifikasi.<br>'
        'Belum termasuk ongkir, penyesuaian berkas, biaya tambahan, dan pajak jika berlaku.</p></div>'
    )


def comparison_offer_csv(rows):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['Jumlah (eks)'] + [f'{LABELS[r]} / eks (Rp)' for r in ROUTES]
                    + [f'Keterangan {LABELS[r]}' for r in ROUTES])
    for row in rows:
        writer.writerow([row['quantity']] + [row['quotes'][r]['unit'] if row['quotes'][r] else '' for r in ROUTES]
                        + ['Harga belum tersedia; periksa halaman atau diskon.' if r in row['errors'] else '' for r in ROUTES])
    return stream.getvalue().encode('utf-8-sig')


def render_route_offers(entries, config, title, specification, qty, special_discount):
    import streamlit as st
    st.subheader('Penawaran jumlah cetak · 3 cara')
    discount = special_discount
    if discount and not st.checkbox(f'Ikutkan diskon khusus {discount:g}% pada tabel perbandingan',
                                   value=True, key='compare-offers-special'):
        discount = 0
    rows = build_route_offers(entries, config['dp'], discount)
    all_rows = st.radio('Tampilan perbandingan jumlah', ['Ringkas — jenjang penawaran', 'Semua jumlah — 1 sampai 1.000 eks'],
                        horizontal=True, key='compare-offers-view').startswith('Semua')
    quantities = {1, 1000, qty}
    for entry in entries.values():
        if entry['base']:
            quantities.update(t['minimum'] for t in entry['base'].get('volume_tiers', []))
    selected = rows if all_rows else [row for row in rows if row['quantity'] in quantities]
    spec = specification + (f' · Diskon khusus {discount:g}%' if discount else '')
    st.markdown(comparison_offer_html(selected, title, spec, scroll=all_rows), unsafe_allow_html=True)
    if any(row['errors'] for row in rows):
        st.caption('Belum tersedia: periksa pilihan halaman warna atau kurangi diskon yang melewati batas margin aman.')
    text = comparison_offer_text(selected, title, spec)
    with st.expander('Salin teks perbandingan'):
        st.code(text, language=None)
    a, b, c = st.columns(3)
    name = safe_filename(title)
    a.download_button('Unduh perbandingan CSV', comparison_offer_csv(rows), f'Perbandingan_{name}.csv',
                      'text/csv; charset=utf-8', key='compare-csv', use_container_width=True)
    b.download_button('Unduh perbandingan TXT', text, f'Perbandingan_{name}.txt',
                      'text/plain; charset=utf-8', key='compare-txt', use_container_width=True)
    document = ('<!doctype html><html lang="id"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>Perbandingan jenis cetak isi</title><body>' + comparison_offer_html(selected, title, spec) + '</body></html>')
    c.download_button('Unduh tabel HTML', document, f'Perbandingan_{name}.html',
                      'text/html; charset=utf-8', key='compare-html', use_container_width=True)
    st.caption('CSV memuat 1–1.000 eks. Teks dan HTML mengikuti tampilan tabel; HTML dapat dibuka untuk screenshot.')


def render_route_costs(entries):
    import streamlit as st
    rows = []
    for route in ROUTES:
        quote = entries[route]['quote']
        if quote:
            rows.append({'Jenis cetak isi': LABELS[route], 'HPP perhitungan / eks': detailed_money(quote['hpp_unit']),
                         'Finishing jual / eks (sebelum diskon)': detailed_money(quote['finishing']),
                         'Harga akhir / eks': rupiah(quote['unit']),
                         'Laba / eks': detailed_money(quote['profit_unit']),
                         'Margin setelah diskon (HPP perhitungan)': f'{quote["actual_margin_pct"]:.2f}%' if quote['actual_margin_pct'] is not None else '—'})
    st.dataframe(rows, hide_index=True, use_container_width=True)
    st.caption('HPP perhitungan memakai level cakupan untuk halaman yang dicetak berwarna. '
               'HPP dan margin hanya untuk rincian internal. Harga cetak/eks pada penawaran sudah termasuk finishing.')


