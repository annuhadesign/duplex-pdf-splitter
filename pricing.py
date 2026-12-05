"""Harga berbasis HPP, target margin kotor, dan batas diskon per pesanan."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from production_costs import calculate_production

PRICING_KEY = 'pricing_policy'
DEFAULT_POLICY = {
    'schema_version': 1,
    'bw_margin_pct': 40.0,
    'c70_margin_pct': 50.0,
    'mixed_margin_pct': 45.0,
    'minimum_margin_pct': 25.0,
}
ROUTE_LABELS = {'bw': 'Semua BW', 'c70': 'Semua C70', 'mixed': 'Campuran mesin'}


def number(value, label):
    try:
        if isinstance(value, bool):
            raise ValueError()
        result = Decimal(str(value))
        if not result.is_finite():
            raise ValueError()
        return result
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f'{label} harus angka yang valid.') from exc


def get_policy(config):
    source = config.get(PRICING_KEY, {})
    if not isinstance(source, dict):
        raise ValueError('Pengaturan margin tidak valid.')
    policy = deepcopy(DEFAULT_POLICY)
    policy.update(source)
    minimum = number(policy['minimum_margin_pct'], 'Margin minimum')
    if not 0 <= minimum < 100:
        raise ValueError('Margin minimum harus 0 hingga kurang dari 100%.')
    for route in ROUTE_LABELS:
        target = number(policy[f'{route}_margin_pct'], 'Target margin')
        if not minimum <= target < 100:
            raise ValueError('Target margin setiap metode harus minimal sebesar margin minimum dan kurang dari 100%.')
    return policy


def validate_pricing(config):
    get_policy(config)
    for key in ('simplex', 'hardcover'):
        if number(config.get(key, 1), f'Pengali {key}') < 1:
            raise ValueError('Pengali harga simplex dan hardcover minimal 1 agar tidak menurunkan target margin.')


def calculate_margin(config, size, paper, mode, binding, qty, color, bw,
                     override=None, full_color_complexity_mode=False,
                     page_toner_pcts=None, color_pages_list=None, print_route=None):
    """Return harga sebelum pembulatan; finalisasi selalu via with_special_discount.

    Tarif tetap dan diskon otomatis lama tidak dipakai. Pengali simplex berlaku
    pada harga isi, hardcover pada harga finishing; keduanya penyesuaian HARGA,
    bukan klaim tambahan biaya mesin. HPP tetap memakai biaya admin yang tercatat.
    """
    validate_pricing(config)
    if override not in (None, 0):
        raise ValueError('Diskon harus melalui diskon khusus agar batas margin diperiksa.')
    if full_color_complexity_mode:
        color, bw = color + bw, 0
        color_pages_list = None
        print_route = 'c70'
    route = print_route or ('mixed' if color and bw else 'c70' if color else 'bw')
    if route not in ROUTE_LABELS:
        raise ValueError('Metode cetak belum dikenali.')
    if route == 'bw' and color or route == 'c70' and bw:
        raise ValueError('Pembagian halaman tidak sesuai metode cetak.')
    coverage = page_toner_pcts or None
    if coverage is not None and route != 'c70' and color_pages_list is None:
        if color:
            raise ValueError('Daftar halaman C70 diperlukan untuk menghitung HPP campuran.')
        color_pages_list = []
    hpp = calculate_production(config, size, paper, qty, color, bw, 0,
                               page_coverage=coverage, color_pages=color_pages_list)
    if not hpp['complete']:
        raise ValueError('HPP belum lengkap: ' + '; '.join(hpp['missing']))
    policy = get_policy(config)
    target = number(policy[f'{route}_margin_pct'], 'Target margin')
    minimum = number(policy['minimum_margin_pct'], 'Margin minimum')
    cost = number(hpp['unit_cost'], 'HPP per eks')
    finish_cost = sum((number(row['unit'], 'HPP finishing') for row in hpp['rows']
                       if row['label'] == 'Finishing + operasional'), Decimal(0))
    content_cost = cost - finish_cost
    divisor = 1 - target / 100
    content_factor = number(config.get('simplex', 1), 'Pengali simplex') if mode == 'Simplex (Satu Sisi)' else Decimal(1)
    finish_factor = number(config.get('hardcover', 1), 'Pengali hardcover') if binding == 'Hard Cover' else Decimal(1)
    content_price = content_cost / divisor * content_factor
    finishing_price = finish_cost / divisor * finish_factor
    raw = content_price + finishing_price
    floor = int((cost / (1 - minimum / 100)).to_integral_value(rounding=ROUND_CEILING))
    total_pages = color + bw
    average = sum(coverage.values()) / len(coverage) if coverage else 0.0
    return {
        'pricing_model': 'hpp_margin', 'pricing_route': route,
        'target_margin_pct': float(target), 'minimum_margin_pct': float(minimum),
        'hpp_unit': float(cost), 'hpp_total': float(cost * qty),
        'minimum_unit': floor, 'production': hpp,
        'unit': float(raw), 'total': float(raw * qty),
        'dp': int(raw * qty * number(config['dp'], 'DP') / 100),
        'discount': 0, 'finishing_discount': 0, 'finishing': float(finishing_price),
        'color_rate': float(content_price / total_pages) if total_pages else 0,
        'bw_rate': float(content_price / total_pages) if total_pages else 0,
        'avg_page_rate': float(content_price / total_pages) if total_pages else 0,
        'full': float(raw * qty), 'avg_toner_pct': round(average, 2),
        'toner_savings_unit': 0, 'toner_savings_total': 0,
        'content_price_factor': float(content_factor), 'finishing_price_factor': float(finish_factor),
        'coverage_assumed_full': bool(color and coverage is None),
    }
