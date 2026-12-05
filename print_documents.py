"""One source of text for preview, clipboard, and TXT exports."""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, ROUND_CEILING, ROUND_FLOOR


def round_unit_up(value):
    """Harga jual/eks dibulatkan naik ke kelipatan Rp1.000; nol tetap nol."""
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError('Harga per eks harus angka minimal 0.') from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError('Harga per eks harus angka minimal 0.')
    return int((amount / 1000).to_integral_value(rounding=ROUND_CEILING)) * 1000


def with_special_discount(result, percent, qty, dp_percent):
    """Bulatkan harga normal, terapkan diskon oplah aman, lalu diskon khusus.

    Pembulatan harga berbasis HPP dan margin, sebelum diskon khusus dan jasa/order.
    Potongan dibulatkan ke rupiah terdekat (setengah dibulatkan naik) per eks.
    Batas margin diperiksa terhadap harga cetak akhir; ongkir tidak masuk perhitungan.
    """
    try:
        pct = Decimal(str(percent))
    except InvalidOperation as exc:
        raise ValueError('Diskon khusus harus angka 0–100%.') from exc
    if not pct.is_finite() or not 0 <= pct <= 100:
        raise ValueError('Diskon khusus harus angka 0–100%.')
    if isinstance(qty, bool) or qty < 1 or int(qty) != qty:
        raise ValueError('Jumlah cetak harus bilangan bulat minimal 1.')
    value = dict(result)
    raw_unit = result.get('base_unit_raw', result['unit'])
    normal = round_unit_up(raw_unit)
    before = normal
    requested = Decimal(0)
    auto_cut = 0
    capped = False
    if result.get('pricing_model') == 'hpp_margin':
        floor = int(result['minimum_unit'])
        if result.get('volume_discounts_enabled', False):
            requested = max((Decimal(str(t['discount'])) for t in result.get('volume_tiers', [])
                             if qty >= t['minimum']), default=Decimal(0))
        desired_cut = int((Decimal(normal) * requested / 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        before = max(floor, normal - desired_cut)
        auto_cut = normal - before
        capped = auto_cut < desired_cut
    cut = int((Decimal(before) * pct / 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    if result.get('pricing_model') == 'hpp_margin':
        floor = int(result['minimum_unit'])
        # Batas ditampilkan konservatif dua desimal. Validasi nominal akhir
        # tetap wajib karena potongan dibulatkan ke rupiah per eksemplar.
        limit = (max(Decimal(0), Decimal(before - floor) / before * 100)
                 if before else Decimal(0))
        limit = limit.quantize(Decimal('0.01'), rounding=ROUND_FLOOR)
        value['max_discount_pct'] = float(limit)
        if before - cut < floor:
            raise ValueError(
                f'Diskon khusus {pct}% ditolak. Harga setelah diskon oplah {rupiah(before)}/eks; '
                f'harga minimum {rupiah(floor)}/eks untuk margin minimum '
                f'{result["minimum_margin_pct"]:g}%. Batas diskon khusus tambahan {limit}%.'
            )
    value.update(unit_before_rounding=raw_unit, rounding_unit=normal - raw_unit,
                 unit_normal=normal, unit_after_volume=before,
                 volume_discount_requested_pct=float(requested),
                 volume_discount_pct=float(Decimal(auto_cut) / normal * 100) if normal else 0.0,
                 volume_discount_unit=auto_cut, volume_discount_total=auto_cut * qty,
                 volume_discount_capped=capped,
                 unit_before_special=before, special_discount_pct=float(pct),
                 special_discount_unit=cut, special_discount_total=cut * qty,
                 unit=before - cut, total=(before - cut) * qty)
    value['dp'] = int((Decimal(value['total']) * Decimal(str(dp_percent)) / 100).to_integral_value(rounding=ROUND_CEILING))
    if result.get('pricing_model') == 'hpp_margin':
        profit = Decimal(str(value['unit'])) - Decimal(str(result['hpp_unit']))
        value['hpp_total'] = float(Decimal(str(result['hpp_unit'])) * qty)
        value['total_discount_pct'] = float(Decimal(normal - value['unit']) / normal * 100) if normal else 0.0
        value['discount'] = value['volume_discount_pct']
        value['profit_unit'] = float(profit)
        value['profit_total'] = float(profit * qty)
        value['actual_margin_pct'] = float(profit / value['unit'] * 100) if value['unit'] else None
    return value


def rupiah(value):
    return 'Rp ' + f'{round(value):,}'.replace(',', '.')


def with_adjustment(result, fee, dp_percent):
    value = dict(result)
    value['subtotal'] = result['total']
    value['adjustment'] = int(fee)
    value['total'] = result['total'] + int(fee)
    value['dp'] = int(value['total'] * dp_percent / 100)
    return value


def safe_filename(title):
    return re.sub(r'[^\w .-]', '_', title, flags=re.UNICODE).strip(' .')[:100] or 'Cetak'


SHIPPING_VENDORS = [
    'Belum dipilih', 'LION Parcel', 'J&T Express', 'Baraka', 'J&T Cargo',
    'JNE', 'Pos Indonesia', 'Wahana', 'SiCepat', 'Anteraja',
    'Travel', 'Ambil sendiri', 'Lainnya',
]
PAYMENT_SCHEMES = ['DP lalu pelunasan', 'Bayar penuh di awal']


def _amount(value, label):
    """Nominal rupiah utuh; menolak angka negatif, pecahan, NaN dan infinity."""
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f'{label} harus berupa nominal rupiah minimal 0.') from exc
    if not number.is_finite() or number < 0 or number != number.to_integral_value():
        raise ValueError(f'{label} harus berupa nominal rupiah utuh minimal 0.')
    return int(number)


def invoice_totals(result, dp_percent, *, shipping_fee=None, extra_fee=0, paid=0):
    """Hitung tagihan tanpa mengubah hasil cetak yang dipakai panel HPP.

    None berarti ongkir belum diketahui; 0 berarti ongkir sudah diketahui Rp0.
    Penyesuaian berkas sudah termasuk result['total'], sehingga tidak ditambah lagi.
    DP dihitung dari layanan dan biaya lain-lain, tanpa ongkir.
    """
    extra = _amount(extra_fee, 'Biaya lain-lain')
    received = _amount(paid, 'Pembayaran diterima')
    known = shipping_fee is not None
    shipping = _amount(shipping_fee, 'Ongkir') if known else 0
    service_total = _amount(result['total'], 'Total cetak') + extra
    try:
        percent = Decimal(str(dp_percent))
    except InvalidOperation as exc:
        raise ValueError('Persentase DP harus 0–100%.') from exc
    if not percent.is_finite() or not 0 <= percent <= 100:
        raise ValueError('Persentase DP harus 0–100%.')
    minimum_dp = int((Decimal(service_total) * percent / 100).to_integral_value(rounding=ROUND_CEILING))
    total = service_total + shipping
    return {
        'service_total': service_total, 'shipping_known': known, 'shipping': shipping,
        'extra': extra, 'total': total, 'minimum_dp': minimum_dp, 'paid': received,
        'balance': max(0, total - received), 'excess': max(0, received - total),
        'dp_due': max(0, minimum_dp - received),
        'settled': known and received >= total,
    }


def build_documents(*, title, customer, version, size, paper, mode, binding,
                    qty, color, bw, result, dp_percent, paid=0, notes='',
                    preflight_status=None, full_color=False, service='',
                    address='', shipping_vendor='', shipping_fee=None,
                    extra_fee=0, extra_note='', payment_scheme='DP lalu pelunasan',
                    print_method=''):
    """Teks identik untuk pratinjau, salin WhatsApp, dan unduhan TXT."""
    if payment_scheme not in PAYMENT_SCHEMES:
        raise ValueError('Skema pembayaran tidak dikenali.')
    r = result
    bill = invoice_totals(r, dp_percent, shipping_fee=shipping_fee,
                          extra_fee=extra_fee, paid=paid)
    dp_label = f'{dp_percent:g}'
    adjustment = _amount(r.get('adjustment', 0), 'Penyesuaian berkas')
    other_total = adjustment + bill['extra']
    other_details = []
    if adjustment:
        other_details.append(f'penyesuaian berkas {rupiah(adjustment)}')
    if bill['extra']:
        other_details.append(f'{extra_note.strip() or "biaya tambahan"} {rupiah(bill["extra"])}')
    other_suffix = f' ({"; ".join(other_details)})' if other_details else ''
    vendor = shipping_vendor.strip()
    if vendor in ('Belum dipilih', 'Lainnya', ''):
        vendor = 'Belum ditentukan'
    shared = [
        f'Pemesan: {customer.strip() or "Belum diisi"}',
        f'Layanan: {service.strip() or f"Cetak buku {qty} eksemplar"}', '',
        f'Judul: {title}', '',
        f'Spesifikasi: {size} | {paper} | {mode} | {binding}',
        *([f'Jenis cetak isi: {print_method}'] if print_method else []),
        f'Isi: {color} halaman warna + {bw} halaman hitam putih',
        f'Harga cetak/eks: {rupiah(r["unit"])}',
        f'Jumlah cetak: {qty} eksemplar',
        f'Subtotal cetak ({qty} × {rupiah(r["unit"])}): {rupiah(r["subtotal"])}', '',
        'Alamat Pengiriman:', address.strip() or 'Belum diisi', '',
        f'Kurir: {vendor}',
        f'Estimasi Ongkir & Pack: {rupiah(bill["shipping"]) if bill["shipping_known"] else "Belum dihitung"}',
        f'Biaya Lain-Lain: {rupiah(other_total)}{other_suffix}', '',
        '=====================',
        f'{"TOTAL" if bill["shipping_known"] else "TOTAL SEMENTARA (belum termasuk ongkir)"}: {rupiah(bill["total"])}',
    ]
    if bill['shipping_known']:
        shipping_note = (
            f'_Total sudah termasuk estimasi ongkir & packing {rupiah(bill["shipping"])}. '
            'Jika tarif pengiriman berubah, selisihnya akan dikonfirmasikan terlebih dahulu._'
        )
    else:
        shipping_note = '_Harga belum termasuk ongkos kirim. Ongkir akan dikonfirmasikan setelah alamat dan kurir ditentukan._'
    context = [
        f'Pemeriksaan berkas: {preflight_status or "Belum diperiksa (estimasi manual)"}',
        'Biaya berlaku untuk spesifikasi di atas; ukuran/layout akhir perlu persetujuan produksi.',
    ]
    if notes.strip():
        context.append(f'Catatan: {notes.strip()}')
    context += [shipping_note, '_Pajak tambahan di luar perhitungan ini, jika berlaku._']
    estimate_payment = (
        [f'DP minimal {dp_label}%: {rupiah(bill["minimum_dp"])} (di luar ongkir)',
         'Ongkir dibayar saat pelunasan.']
        if payment_scheme == PAYMENT_SCHEMES[0]
        else [f'Pembayaran penuh di awal: {rupiah(bill["total"])}'
              + (' (belum termasuk ongkir)' if not bill['shipping_known'] else '')]
    )
    estimate = '\n'.join(['*Estimasi Pemesanan*', '', *shared, *estimate_payment, '', *context])

    dp_scheme = payment_scheme == PAYMENT_SCHEMES[0]
    service_paid = not bill['shipping_known'] and bill['balance'] == 0
    if bill['settled']:
        heading = '*Invoice Pemesanan — Lunas*'
    elif service_paid:
        heading = '*Invoice Pemesanan — Menunggu Ongkir*'
    elif dp_scheme:
        heading = '*Invoice Pemesanan — Pelunasan*' if bill['paid'] > 0 and not bill['dp_due'] else '*Invoice Pemesanan — Pembayaran DP*'
    else:
        heading = '*Invoice Pemesanan — Pembayaran Penuh*'

    payments = []
    if dp_scheme:
        payments += [f'DP minimal {dp_label}%: {rupiah(bill["minimum_dp"])} (di luar ongkir)']
        received_label = 'DP/pembayaran diterima'
    else:
        received_label = 'Pembayaran diterima'
    payments += [f'{received_label}: {rupiah(bill["paid"])}', '-----------------------------']
    balance_label = 'Kurang Bayar' if bill['shipping_known'] else 'Kurang Bayar (di luar ongkir)'
    payments.append(f'*{balance_label}: {rupiah(bill["balance"])}*')
    if bill['excess']:
        excess_label = 'Kelebihan pembayaran' if bill['shipping_known'] else 'Saldo pembayaran untuk ongkir/konfirmasi'
        payments.append(f'{excess_label}: {rupiah(bill["excess"])}')

    bank = [
        '• 144-00-2306065-7 Mandiri a/n PT Literasi Nusantara Abadi Grup',
        '• 117-737-3737 BCA a/n PT Literasi Nusantara Abadi Grup',
    ]
    if bill['settled']:
        message = ['*Status: LUNAS*', 'Terima kasih, pembayaran telah diterima.',
                   'Pesanan diproses sesuai kesiapan berkas dan jadwal produksi.']
    elif service_paid:
        message = ['*Biaya layanan sudah lunas; ongkir belum dihitung.*',
                   'Biaya pengiriman akan dikonfirmasikan sebelum pesanan dikirim.']
    elif dp_scheme and bill['dp_due'] > 0:
        request = (
            f'Mohon membayar *DP minimal {dp_label}% sebesar {rupiah(bill["dp_due"])}* sebelum pesanan kami proses, ke rekening berikut:'
            if not bill['paid'] else
            f'Mohon melengkapi DP sebesar *{rupiah(bill["dp_due"])}* agar mencapai minimal {dp_label}%, ke rekening berikut:'
        )
        message = [request, '', *bank, '',
                   'Pesanan masuk ke proses produksi setelah berkas siap cetak disetujui dan bukti transfer diterima.',
                   'Sisa pembayaran dan ongkir dilunasi sebelum pesanan dikirim.']
    else:
        request = (
            f'Mohon melunasi sisa tagihan sebesar *{rupiah(bill["balance"])}* ke rekening berikut:'
            if dp_scheme else
            f'Mohon melakukan pembayaran {"sisa tagihan" if bill["paid"] else "penuh"} sebesar *{rupiah(bill["balance"])}* sebelum pesanan kami proses, ke rekening berikut:'
        )
        message = [request, '', *bank, '', 'Mohon kirimkan bukti transfer setelah pembayaran.']
        if dp_scheme:
            message += ['Pelunasan diperlukan sebelum pesanan dikirim.']
        else:
            message += ['Pesanan masuk ke proses produksi setelah berkas siap cetak disetujui dan bukti transfer diterima.']
    invoice = '\n'.join([heading, '', *shared, *payments, '', *message, '', 'Terima kasih 🙏😊', '', *context])
    return estimate, invoice



