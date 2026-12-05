"""HPP produksi berdasarkan luas A3 dan cakupan; dipakai sebagai dasar harga berbasis margin."""
from copy import deepcopy
from math import isfinite
from numbers import Real
from decimal import Decimal, ROUND_CEILING


COST_KEY = 'production_costs'
COVERAGE_LEVELS = (20, 40, 60, 80, 100)
PAPERS = ('HVS 70', 'BP 57')
# Ukuran jadi dalam mm; luas A3 standar, bukan A3+.
PAGE_SIZES = {
    'A5': (148, 210), 'Unesco': (155, 230),
    'B5 ISO': (176, 250), 'B5 JIS': (182, 257), 'A4': (210, 297),
}
A3_AREA = 297 * 420
PAPER_COSTS = {
    'A5': (24, 30), 'Unesco': (28, 37),
    'B5 ISO': (42, 47), 'B5 JIS': (42, 47), 'A4': (44, 60),
}


def coverage_level(value):
    """Round a measured page upward in 20-point steps; blank pages stay zero."""
    if (isinstance(value, bool) or not isinstance(value, Real)
            or not isfinite(value) or not 0 <= value <= 100):
        raise ValueError('Cakupan tiap halaman harus angka 0–100%.')
    return int((Decimal(str(value)) / 20).to_integral_value(rounding=ROUND_CEILING)) * 20


def toner_rate_for_size(size, a3_rate=491.0):
    """Biaya toner 100% luas ukuran jadi; level cakupan diterapkan sekali di HPP."""
    from decimal import Decimal
    width, height = PAGE_SIZES[size]
    return float(Decimal(str(a3_rate)) * width * height / A3_AREA)


DEFAULT_COSTS = {
    'schema_version': 3,
    'toner_a3_100': 491.0,
    'bw_toner_per_page': 25.0,
    'finishing': 6000,
    'rates': {
        size: {
            paper: {'paper': prices[i], 'bw_toner': 25.0,
                    'color_toner': toner_rate_for_size(size),
                    'coverage_toner_100': toner_rate_for_size(size)}
            for i, paper in enumerate(PAPERS)
        }
        for size, prices in PAPER_COSTS.items()
    },
}


def get_costs(config):
    """Migrasi biaya toner flat ke luas A3; kertas/finishing admin tetap dipakai.

    B5 lama menjadi sumber biaya kertas B5 ISO dan JIS. Arsip tarif tetap
    di config['prices'] tidak disentuh. Konfigurasi asli tidak dimutasi.
    """
    costs = deepcopy(config.get(COST_KEY, DEFAULT_COSTS))
    costs.pop('c70_margin_pct', None)
    if costs.get('schema_version', 1) < 3:
        costs['toner_a3_100'] = 491.0
        costs['bw_toner_per_page'] = 25.0
    costs.setdefault('toner_a3_100', 491.0)
    costs.setdefault('bw_toner_per_page', 25.0)
    costs.setdefault('finishing', 6000)
    _decimal_amount(costs['toner_a3_100'], 'Toner A3 100%')
    _decimal_amount(costs['bw_toner_per_page'], 'Toner BW per halaman')
    old_rates = costs.get('rates', {})
    normalized = {}
    for size, paper_defaults in PAPER_COSTS.items():
        source = old_rates.get(size, old_rates.get('B5', {}) if size.startswith('B5') else {})
        color_rate = toner_rate_for_size(size, costs['toner_a3_100'])
        normalized[size] = {}
        for index, paper in enumerate(PAPERS):
            old = source.get(paper, {})
            normalized[size][paper] = {
                'paper': old.get('paper', paper_defaults[index]),
                'bw_toner': costs['bw_toner_per_page'],
                'color_toner': color_rate,
                'coverage_toner_100': color_rate,
            }
    costs['rates'] = normalized
    costs['schema_version'] = 3
    return costs


def size_family(size):
    text = str(size).upper()
    if text.startswith('B5'):
        return 'B5 JIS' if 'JIS' in text else 'B5 ISO'
    token = text.split()[0] if text.split() else ''
    return {'UNESCO': 'Unesco', 'A5': 'A5', 'A4': 'A4'}.get(token)


def _decimal_amount(value, label):
    if (isinstance(value, bool) or not isinstance(value, Real)
            or not isfinite(value) or value < 0):
        raise ValueError(f'{label} harus angka minimal 0.')


def _amount(value, label, optional=False):
    if value is None and optional:
        return
    if (isinstance(value, bool) or not isinstance(value, Real)
            or not isfinite(value) or value < 0 or int(value) != value):
        raise ValueError(f'{label} harus berupa angka rupiah bulat, minimal 0.')


def validate_costs(costs):
    try:
        normalized = get_costs({COST_KEY: costs})
        _amount(normalized['finishing'], 'HPP finishing')
        for size in PAPER_COSTS:
            for paper in PAPERS:
                rate = normalized['rates'][size][paper]
                _amount(rate['paper'], f'Kertas {size} {paper}')
                _decimal_amount(rate['bw_toner'], f'Toner BW {size}')
                _decimal_amount(rate['coverage_toner_100'], f'Toner warna {size}')
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('Struktur tabel HPP belum lengkap.') from exc


def calculate_production(config, size, paper, qty, color, bw, sales_total, *, page_coverage=None, color_pages=None):
    """sales_total: subtotal cetak SETELAH diskon, tanpa jasa penyesuaian.

    Tanpa page_coverage, tarif tetap dan klasifikasi cetak akhir tetap berlaku.
    Dengan page_coverage, color_pages=None berarti semua halaman di C70.
    Jika color_pages disediakan, hanya halaman itu di C70; sisanya memakai toner BW tetap.
    Toner = tarif 100% × jumlah LEVEL tiap halaman / 100; tanpa toner BW tambahan.
    Nilai ukur asli tetap disimpan. Pembulatan terjadi per halaman sebelum dijumlah.
    """
    for value, label in [(qty, 'Jumlah cetak'), (color, 'Halaman warna'), (bw, 'Halaman BW')]:
        _amount(value, label)
    if qty < 1:
        raise ValueError('Jumlah cetak minimal 1 eksemplar.')
    _amount(sales_total, 'Pendapatan cetak')
    costs = get_costs(config)
    validate_costs(costs)
    family = size_family(size)
    missing = []
    rate = costs['rates'].get(family, {}).get(paper)
    if rate is None:
        missing.append(f'Tarif HPP {size} / {paper}')
    if page_coverage is not None:
        total_pages = color + bw
        if set(page_coverage) != set(range(1, total_pages + 1)):
            raise ValueError('Data cakupan harus lengkap untuk setiap halaman cetak.')
        for value in page_coverage.values():
            if (isinstance(value, bool) or not isinstance(value, Real)
                    or not isfinite(value) or not 0 <= value <= 100):
                raise ValueError('Cakupan tiap halaman harus angka 0–100%.')
        c70_pages = set(range(1, total_pages + 1)) if color_pages is None else set(color_pages)
        if (not c70_pages.issubset(set(range(1, total_pages + 1)))
                or (color_pages is not None and len(c70_pages) != color)):
            raise ValueError('Daftar halaman mesin warna harus sesuai jumlah halaman warna.')
        bw_pages = total_pages - len(c70_pages)
        # Preserve measurements, round each color-machine page, then sum levels.
        levels = {p: coverage_level(page_coverage[p]) for p in sorted(c70_pages)}
        coverage_sum = sum((Decimal(str(v)) for p, v in page_coverage.items() if p in c70_pages), Decimal(0))
        equivalent = coverage_sum / 100
        pricing_sum = sum(levels.values())
        pricing_equivalent = Decimal(pricing_sum) / 100
        toner_rate = rate['coverage_toner_100'] if rate else None
        paper_unit = Decimal(str(rate['paper'])) * total_pages if rate else None
        toner_unit = Decimal(str(toner_rate)) * pricing_equivalent if rate else None
        toner_raw_unit = Decimal(str(toner_rate)) * equivalent if rate else None
        finish = costs['finishing'] if total_pages else 0
        bw_toner_unit = Decimal(str(rate['bw_toner'])) * bw_pages if rate else None
        unit_decimal = paper_unit + toner_unit + bw_toner_unit + Decimal(str(finish)) if rate else None
        raw_unit_decimal = paper_unit + toner_raw_unit + bw_toner_unit + Decimal(str(finish)) if rate else None
        total_decimal = unit_decimal * qty if rate else None
        unit_cost = float(unit_decimal) if rate else None
        total_cost = float(total_decimal) if rate else None
        profit = sales_total - total_cost if rate else None
        rows = [
            {'label': 'Kertas isi', 'pages': total_pages, 'rate': rate['paper'] if rate else None,
             'unit': float(paper_unit) if rate else None, 'total': float(paper_unit * qty) if rate else None},
            {'label': 'Toner warna (luas ukuran × level cakupan)', 'pages': None, 'rate': toner_rate,
             'unit': float(toner_unit) if rate else None, 'total': float(toner_unit * qty) if rate else None},
            {'label': 'Finishing + operasional', 'pages': None, 'rate': finish,
             'unit': finish, 'total': finish * qty},
        ]
        if bw_pages:
            rows.insert(2, {'label': 'Toner mesin BW', 'pages': bw_pages,
                            'rate': rate['bw_toner'] if rate else None,
                            'unit': float(bw_toner_unit) if rate else None,
                            'total': float(bw_toner_unit * qty) if rate else None})
        return {
            'complete': not missing, 'missing': missing, 'rows': rows,
            'unit_cost': unit_cost, 'total_cost': total_cost,
            'sales_total': sales_total, 'sales_unit': sales_total / qty,
            'profit_total': profit, 'profit_unit': profit / qty if rate else None,
            'margin_pct': profit / sales_total * 100 if rate and sales_total else None,
            'coverage_sum': float(coverage_sum), 'coverage_equivalent': float(equivalent),
            'coverage_avg': float(coverage_sum / len(c70_pages)) if c70_pages else 0,
            'coverage_pricing_sum': pricing_sum,
            'coverage_pricing_equivalent': float(pricing_equivalent),
            'coverage_pricing_avg': pricing_sum / len(c70_pages) if c70_pages else 0,
            'coverage_pricing_by_page': levels,
            'coverage_level_counts': {level: sum(v == level for v in levels.values())
                                      for level in (0, *COVERAGE_LEVELS)},
            'unit_cost_raw_coverage': float(raw_unit_decimal) if rate else None,
            'coverage_reserve_unit': float(toner_unit - toner_raw_unit) if rate else None,
            'c70_pages': len(c70_pages), 'bw_machine_pages': bw_pages,
            'coverage_rate': toner_rate,
        }
    bw_rate = rate['paper'] + rate['bw_toner'] if rate else None
    color_rate = (rate['paper'] + rate['color_toner']
                  if rate and rate['color_toner'] is not None else None)
    if color and rate and color_rate is None:
        missing.append(f'Toner warna {paper} / {family}')

    def line(label, pages, unit_rate):
        unit = 0 if pages == 0 else (pages * unit_rate if unit_rate is not None else None)
        return {'label': label, 'pages': pages, 'rate': unit_rate,
                'unit': unit, 'total': None if unit is None else unit * qty}

    rows = [line('Isi BW', bw, bw_rate), line('Isi warna', color, color_rate)]
    # Tidak ada biaya produksi sebelum halaman dihitung.
    finish = costs['finishing'] if color + bw else 0
    rows.append({'label': 'Finishing + operasional', 'pages': None,
                 'rate': finish, 'unit': finish, 'total': finish * qty})
    complete = not missing
    unit_cost = sum(row['unit'] for row in rows) if complete else None
    total_cost = unit_cost * qty if complete else None
    profit = sales_total - total_cost if complete else None
    return {
        'complete': complete, 'missing': missing, 'rows': rows,
        'unit_cost': unit_cost, 'total_cost': total_cost,
        'sales_total': sales_total, 'sales_unit': sales_total / qty,
        'profit_total': profit, 'profit_unit': profit / qty if complete else None,
        'margin_pct': profit / sales_total * 100 if complete and sales_total else None,
    }



