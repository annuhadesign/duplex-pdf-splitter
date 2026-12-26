"""Pure V3 validation, frozen quote calculations, production progression."""
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
from zoneinfo import ZoneInfo

JAKARTA = ZoneInfo('Asia/Jakarta')
STAGES = ('Menunggu pembayaran', 'Pra-cetak', 'Cetak', 'Finishing', 'QC', 'Siap dikirim', 'Selesai')
CANCELLED = 'Dibatalkan'
PUBLIC_SPEC = ('title','size','orientation','paper','mode','binding','cover','lamination','package','qty','color','bw','print_method','notes','extra_note','shipping_address','shipping_vendor','service')
MAX_RUPIAH = 10**15


def today():
    return datetime.now(JAKARTA).date()


def text(value, label, limit=200, required=False):
    if not isinstance(value, str):
        raise ValueError(f'{label} tidak valid.')
    value = value.strip()
    if len(value) > limit or required and not value:
        raise ValueError(f'{label} wajib sesuai batas {limit} karakter.')
    return value


def decimal(value, label):
    try:
        n = Decimal(str(value))
    except (ValueError, TypeError, InvalidOperation):
        raise ValueError(f'{label} tidak valid.') from None
    if not n.is_finite():
        raise ValueError(f'{label} tidak valid.')
    return n


def amount(value, label='Nominal'):
    n = decimal(value, label)
    if n != n.to_integral_value() or not 0 <= n <= MAX_RUPIAH:
        raise ValueError(f'{label} harus rupiah utuh dan tidak negatif.')
    return int(n)


def percentage(value):
    n = decimal(value, 'Persentase')
    if not 0 <= n <= 100 or n != n.quantize(Decimal('0.01')):
        raise ValueError('Persentase harus 0–100% (maks. dua desimal).')
    return n


def number(value, prefix):
    return f'{prefix}-{int(value):07d}'


def quote_spec(spec):
    safe = {}
    for key in PUBLIC_SPEC:
        if key not in spec or spec[key] is None:
            continue
        if key in ('qty','color','bw'):
            safe[key] = amount(spec[key], key)
        else:
            safe[key] = text(spec[key], key, 1000 if key in ('notes','extra_note','shipping_address') else 200)
    if not safe.get('title') or not safe.get('qty') or not safe.get('size') or not safe.get('paper') or safe.get('color',0)+safe.get('bw',0) < 1:
        raise ValueError('Spesifikasi cetak belum lengkap.')
    return safe


def freeze(spec, result, dp_percent, shipping_fee, extra_fee, payment_scheme):
    """Only called on server with calculator result, not arbitrary user price fields."""
    spec = quote_spec(spec)
    qty = spec['qty']
    if result.get('pricing_model') != 'hpp_margin':
        raise ValueError('Hasil kalkulasi belum lengkap.')
    cost = decimal(result['hpp_unit'], 'Biaya produksi')
    floor = amount(result['minimum_unit'], 'Batas harga')
    unit = amount(result['unit_before_special'], 'Harga dasar')
    adjustment = amount(result.get('adjustment',0), 'Penyesuaian berkas')
    extra = amount(extra_fee, 'Biaya tambahan')
    shipping = None if shipping_fee is None else amount(shipping_fee, 'Ongkir')
    dp = percentage(dp_percent)
    if not 0 <= cost <= MAX_RUPIAH or floor > unit or cost > floor or payment_scheme not in ('DP lalu pelunasan','Bayar penuh di awal'):
        raise ValueError('Kalkulasi belum memenuhi kebijakan harga.')
    # Keep exact decimal HPP from the calculator snapshot; never expose via public row projections.
    amount(unit*qty+adjustment+extra+(shipping or 0), 'Total')
    return spec, dict(base_unit=unit, floor=floor, hpp_total=cost*qty,
                      qty=qty, adjustment=adjustment, extra=extra, shipping=shipping,
                      dp_percent=dp, payment_scheme=payment_scheme)


def final_price(basis, percent):
    pct = percentage(percent)
    base = amount(basis['base_unit'])
    unit = base - int((Decimal(base)*pct/100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    if unit < basis['floor']:
        raise ValueError('Diskon tidak dapat disetujui dengan kebijakan tarif yang berlaku.')
    printing = unit*basis['qty']
    service = printing+basis['adjustment']+basis['extra']
    total = amount(service+(basis['shipping'] or 0), 'Total')
    dp = total if basis['payment_scheme'] == 'Bayar penuh di awal' else int((Decimal(service)*basis['dp_percent']/100).to_integral_value(rounding=ROUND_CEILING))
    return dict(unit=unit, printing=printing, service=service, total=total, dp=dp, percent=pct)


def validate_expiry(valid_until):
    if not isinstance(valid_until,date) or not today() <= valid_until <= today()+timedelta(days=365):
        raise ValueError('Masa berlaku harus antara hari ini dan satu tahun ke depan.')
    return valid_until


def expired(valid_until):
    return valid_until < today()


def next_status(status, desired, *, paid, minimum_dp, service, shipping, payment_scheme):
    if status not in STAGES or STAGES.index(status) == len(STAGES)-1 or desired != STAGES[STAGES.index(status)+1]:
        raise ValueError('Perpindahan status tidak valid. Muat ulang pesanan.')
    if desired == STAGES[1]:
        needed = minimum_dp
        if payment_scheme == 'Bayar penuh di awal':
            if shipping is None:
                raise ValueError('Tetapkan ongkir/ambil sendiri sebelum produksi bayar penuh.')
            needed = service+shipping
        if paid < needed:
            raise ValueError('Pembayaran awal belum memenuhi syarat produksi.')
    if desired == STAGES[-1] and (shipping is None or paid < service+shipping):
        raise ValueError('Konfirmasi ongkir dan pelunasan sebelum menyelesaikan pesanan.')
    return desired


def rupiah(value):
    return 'Rp ' + format(int(Decimal(str(value)).quantize(Decimal('1'),rounding=ROUND_HALF_UP)),',').replace(',','.')
