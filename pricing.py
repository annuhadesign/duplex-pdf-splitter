"""Harga berbasis HPP, target margin kotor, dan batas diskon per pesanan."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from production_costs import calculate_production

PRICING_KEY = 'pricing_policy'
DEFAULT_POLICY = {
    'schema_version': 3,
    'bw_margin_pct': None, 'c70_margin_pct': None, 'mixed_margin_pct': None,
    'minimum_margin_pct': None,
    'volume_discounts_enabled': False,
    'volume_tiers': [{'minimum': 1, 'discount': 0}],
}
ROUTE_LABELS = {'bw': 'Full hitam putih', 'c70': 'Full warna', 'mixed': 'Sebagian warna'}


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


def policy_draft(config):
    source = config.get(PRICING_KEY, {})
    if not isinstance(source, dict):
        raise ValueError('Pengaturan margin tidak valid.')
    policy = deepcopy(DEFAULT_POLICY)
    policy.update(source)
    return policy


def get_policy(config):
    policy = policy_draft(config)
    required = ('bw_margin_pct', 'c70_margin_pct', 'mixed_margin_pct', 'minimum_margin_pct', 'volume_discounts_enabled', 'volume_tiers')
    if not all(key in (config.get(PRICING_KEY) or {}) for key in required):
        raise ValueError('Kebijakan margin atau diskon belum lengkap.')
    minimum = number(policy['minimum_margin_pct'], 'Margin minimum')
    if not 0 <= minimum < 100:
        raise ValueError('Margin minimum harus 0 hingga kurang dari 100%.')
    for route in ROUTE_LABELS:
        target = number(policy[f'{route}_margin_pct'], 'Target margin')
        if not minimum <= target < 100:
            raise ValueError('Target margin setiap metode harus minimal sebesar margin minimum dan kurang dari 100%.')
    if not isinstance(policy['volume_discounts_enabled'], bool):
        raise ValueError('Status diskon otomatis harus aktif atau nonaktif.')
    tiers = policy['volume_tiers']
    if not isinstance(tiers, list) or not tiers:
        raise ValueError('Isi minimal satu jenjang diskon, mulai dari 1 eks.')
    normalized = []
    for tier in tiers:
        if not isinstance(tier, dict) or 'minimum' not in tier or 'discount' not in tier:
            raise ValueError('Setiap jenjang harus memiliki minimum eks dan diskon.')
        qty = number(tier['minimum'], 'Minimum eks')
        discount = number(tier['discount'], 'Diskon oplah')
        if qty != int(qty) or not 1 <= qty <= 1000 or not 0 <= discount <= 100:
            raise ValueError('Minimum eks harus bilangan bulat 1–1.000 dan diskon 0–100%.')
        normalized.append({'minimum': int(qty), 'discount': float(discount)})
    normalized.sort(key=lambda tier: tier['minimum'])
    if normalized[0]['minimum'] != 1 or normalized[0]['discount'] != 0:
        raise ValueError('Jenjang pertama harus 1 eks dengan diskon 0%.')
    if len({tier['minimum'] for tier in normalized}) != len(normalized):
        raise ValueError('Minimum eks tidak boleh duplikat.')
    if any(b['discount'] < a['discount'] for a, b in zip(normalized, normalized[1:])):
        raise ValueError('Diskon tidak boleh menurun ketika jumlah cetak bertambah.')
    policy['volume_tiers'] = normalized
    policy['schema_version'] = 3
    return policy


def validate_pricing(config):
    get_policy(config)
    for key in ('simplex', 'hardcover'):
        if number(config.get(key), f'Pengali {key}') < 1:
            raise ValueError('Pengali harga simplex dan hardcover minimal 1 agar tidak menurunkan target margin.')


def calculate_margin(config, size, paper, mode, binding, qty, color, bw,
                     override=None, full_color_complexity_mode=False,
                     page_toner_pcts=None, color_pages_list=None, print_route=None, cover=None, lamination=None):
    """Return harga sebelum pembulatan; finalisasi selalu via with_special_discount.

    Tarif tetap lama tidak dipakai. Jenjang oplah berlaku saat finalisasi harga.
    Pengali simplex berlaku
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
            raise ValueError('Daftar halaman warna diperlukan untuk menghitung HPP sebagian warna.')
        color_pages_list = []
    hpp = calculate_production(config, size, paper, qty, color, bw, 0,
                               page_coverage=coverage, color_pages=color_pages_list, binding=binding, cover=cover, lamination=lamination)
    if not hpp['complete']:
        raise ValueError('HPP belum lengkap: ' + '; '.join(hpp['missing']))
    policy = get_policy(config)
    target = number(policy[f'{route}_margin_pct'], 'Target margin')
    minimum = number(policy['minimum_margin_pct'], 'Margin minimum')
    cost = number(hpp['unit_cost'], 'HPP per eks')
    finish_cost = number(hpp['finishing_cost'], 'HPP finishing')
    content_cost = cost - finish_cost
    divisor = 1 - target / 100
    content_factor = number(config.get('simplex'), 'Pengali simplex') if mode == 'Simplex (Satu Sisi)' else Decimal(1)
    finish_factor = number(config.get('hardcover'), 'Pengali hardcover') if binding == 'Hard Cover' and cover is None else Decimal(1)
    content_price = content_cost / divisor * content_factor
    sale_parts = []
    finishing_price = Decimal(0)
    for row in hpp['finishing_components']:
        item_cost = number(row['unit'], 'HPP finishing')
        override_sale = row.get('sale_override') if cover is not None else None
        if override_sale is not None:
            sale = number(override_sale, 'Tarif jual jilid')
            if sale < item_cost / (1 - minimum / 100):
                raise ValueError('Tarif jual jilid khusus belum memenuhi aturan harga. Hubungi admin.')
        else:
            sale = item_cost / divisor * finish_factor
        finishing_price += sale
        sale_parts.append({'label': row['label'], 'sale': float(sale)})
    raw = content_price + finishing_price
    floor = int((cost / (1 - minimum / 100)).to_integral_value(rounding=ROUND_CEILING))
    total_pages = color + bw
    average = sum(coverage.values()) / len(coverage) if coverage else 0.0
    return {
        'pricing_model': 'hpp_margin', 'pricing_route': route,
        'target_margin_pct': float(target), 'minimum_margin_pct': float(minimum),
        'hpp_unit': float(cost), 'hpp_total': float(cost * qty),
        'minimum_unit': floor, 'production': hpp,
        'finishing_sale_parts': sale_parts, 'binding': binding, 'cover': cover, 'lamination': lamination,
        'volume_discounts_enabled': policy['volume_discounts_enabled'],
        'volume_tiers': policy['volume_tiers'], 'base_unit_raw': float(raw),
        'content_price': float(content_price),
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

