"""Penawaran pelanggan 1–1.000 eks dari rumus yang sama dengan nota."""
import csv
import html
import io

from print_documents import with_special_discount, rupiah, safe_filename


def build_offers(base_result, dp_percent, special_discount=0):
    """HPP per eks tetap; tidak merender atau menganalisis ulang PDF 1.000 kali."""
    rows = []
    for qty in range(1, 1001):
        try:
            quote = with_special_discount(base_result, special_discount, qty, dp_percent)
            row = {'quantity': qty, 'unit': quote['unit'], 'total': quote['total'],
                   'dp': quote['dp'], 'error': ''}
        except ValueError as exc:
            row = {'quantity': qty, 'unit': None, 'total': None, 'dp': None,
                   'error': str(exc)}
        rows.append(row)
    return rows


def offer_text(rows, title, specification, dp_percent):
    lines = ['*PENAWARAN CETAK — LITNUS PRINTLAB*', f'Judul: {title}', specification, '',
             f'Jumlah | Harga/eks | Subtotal cetak | DP {dp_percent:g}%']
    for row in rows:
        if row['error']:
            lines.append(f'{row["quantity"]} eks | Belum dapat ditawarkan: diskon perlu disesuaikan')
        else:
            lines.append(f'{row["quantity"]} eks | {rupiah(row["unit"])} | '
                         f'{rupiah(row["total"])} | {rupiah(row["dp"])}')
    lines.extend(['', 'Harga per eks sudah termasuk cetak isi dan penjilidan sesuai spesifikasi.',
                  'Subtotal dan DP hanya untuk cetak; belum termasuk ongkir, penyesuaian berkas, '
                  'biaya lain-lain, dan pajak tambahan jika berlaku.',
                  'Ongkir dihitung kembali sesuai jumlah buku dan alamat pengiriman.'])
    return '\n'.join(lines)


def offer_csv(rows, dp_percent):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['Jumlah (eks)', 'Harga per eks (Rp)', 'Subtotal cetak (Rp)',
                     f'DP {dp_percent:g}% (Rp)', 'Keterangan'])
    for row in rows:
        writer.writerow([row['quantity'], row['unit'], row['total'], row['dp'],
                         'Diskon perlu disesuaikan' if row['error'] else 'Belum termasuk ongkir dan biaya tambahan'])
    return stream.getvalue().encode('utf-8-sig')


def offer_html(rows, title, specification, dp_percent):
    body = []
    for row in rows:
        cells = (f'<td>{row["quantity"]:,}</td>'.replace(',', '.') +
                 (f'<td colspan="3">Belum dapat ditawarkan — diskon perlu disesuaikan</td>' if row['error'] else
                  ''.join(f'<td>{rupiah(row[key])}</td>' for key in ('unit', 'total', 'dp'))))
        body.append(f'<tr>{cells}</tr>')
    return (
        '<style>.litnus-offer{font-family:Arial,sans-serif;background:white;color:#163b3a;'
        'border:1px solid #c6dfda;border-radius:16px;padding:24px;margin:12px 0;max-width:100%;}'
        '.litnus-offer h3{color:#086e68!important;margin:0 0 12px!important;}'
        '.litnus-offer p{color:#355652!important;font-size:14px;line-height:1.5;white-space:pre-wrap;}'
        '.litnus-offer table{border-collapse:collapse;width:100%;font-size:14px;}'
        '.litnus-offer th{background:#087e77;color:white;text-align:right;padding:9px;}'
        '.litnus-offer td{padding:8px 9px;border-bottom:1px solid #dae8e4;text-align:right;}'
        '.litnus-offer tr:nth-child(even){background:#eff8f5;}'
        '.litnus-offer .offer-scroll{overflow-x:auto;}'
        '@media print{.litnus-offer{border:0;padding:0}tr{break-inside:avoid}thead{display:table-header-group}}'
        '</style><div class="litnus-offer"><h3>LITNUS PRINTLAB · PENAWARAN CETAK</h3>'
        f'<p><b>{html.escape(title)}</b><br>{html.escape(specification)}</p>'
        '<div class="offer-scroll"><table><thead><tr><th>Jumlah (eks)</th><th>Harga / eks</th>'
        f'<th>Subtotal cetak</th><th>DP {dp_percent:g}%</th></tr></thead><tbody>'
        + ''.join(body) + '</tbody></table></div>'
        '<p>Harga per eks sudah termasuk cetak isi dan penjilidan sesuai spesifikasi.<br>'
        'Subtotal dan DP hanya untuk cetak. Belum termasuk ongkir, penyesuaian berkas, biaya lain-lain, '
        'dan pajak tambahan jika berlaku. Ongkir dihitung kembali sesuai jumlah buku dan alamat pengiriman.</p></div>'
    )


def render_quantity_offers(config, result, *, title, specification, qty, special_discount, key):
    import streamlit as st
    st.subheader('Penawaran Berbagai Jumlah Cetak')
    st.caption('Tabel pelanggan siap disalin atau di-screenshot. Harga mengikuti spesifikasi yang sedang dipilih.')
    discount = special_discount
    if special_discount:
        include = st.checkbox(f'Ikutkan diskon khusus {special_discount:g}% dalam penawaran',
                              value=True, key=f'offers-special:{key}')
        if not include:
            discount = 0
    rows = build_offers(result, config['dp'], discount)
    options = ['Ringkas — jenjang penawaran', 'Semua jumlah — 1 sampai 1.000 eks']
    view = st.radio('Tampilan penawaran', options, horizontal=True, key=f'offers-view:{key}')
    if view == options[0]:
        quantities = {1, 1000, *[tier['minimum'] for tier in result.get('volume_tiers', [])]}
        if 1 <= qty <= 1000:
            quantities.add(qty)
        selected = [row for row in rows if row['quantity'] in quantities]
    else:
        selected = rows
    scope = 'Ringkas' if view == options[0] else 'Semua'
    public_spec = specification + (f' · Termasuk diskon khusus {discount:g}%' if discount else '')
    markup = offer_html(selected, title, public_spec, config['dp'])
    if view == options[0]:
        st.markdown(markup, unsafe_allow_html=True)
    else:
        st.markdown(f'**{title}**')
        st.caption(public_spec)
        st.dataframe([
            {'Jumlah (eks)': row['quantity'],
             'Harga / eks': rupiah(row['unit']) if not row['error'] else 'Diskon perlu disesuaikan',
             'Subtotal cetak': rupiah(row['total']) if not row['error'] else '—',
             f'DP {config["dp"]:g}%': rupiah(row['dp']) if not row['error'] else '—'}
            for row in selected
        ], hide_index=True, use_container_width=True, height=600)
        st.caption('Harga sudah termasuk cetak isi dan penjilidan. Subtotal dan DP belum termasuk ongkir, '
                   'penyesuaian berkas, biaya lain-lain, dan pajak tambahan jika berlaku.')
    if any(row['error'] for row in rows):
        st.warning('Sebagian jumlah tidak dapat ditawarkan dengan diskon khusus ini. '
                   'Kurangi diskon khusus atau nonaktifkan penyertaannya pada tabel penawaran.')
    text = offer_text(selected, title, public_spec, config['dp'])
    with st.expander('Salin teks penawaran'):
        st.caption('Klik ikon salin di pojok kanan kotak, lalu tempel ke WhatsApp atau dokumen.')
        st.code(text, language=None)
    a, b, c = st.columns(3)
    name = safe_filename(title)
    a.download_button('Unduh CSV semua 1–1.000 eks', offer_csv(rows, config['dp']),
                      f'Penawaran_{name}.csv', 'text/csv; charset=utf-8', key=f'offers-csv:{key}')
    b.download_button('Unduh teks penawaran', text, f'Penawaran_{scope}_{name}.txt',
                      'text/plain; charset=utf-8', key=f'offers-txt:{key}')
    document = ('<!doctype html><html lang="id"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1">'
                '<title>Penawaran Cetak</title></head><body>' + markup + '</body></html>')
    c.download_button('Unduh tabel untuk screenshot', document, f'Penawaran_{scope}_{name}.html',
                      'text/html; charset=utf-8', key=f'offers-html:{key}')
    st.caption('Tabel HTML dapat dibuka di browser untuk screenshot atau cetak. '
               'CSV selalu berisi seluruh 1.000 pilihan, termasuk saat tampilan ringkas dipilih.')
