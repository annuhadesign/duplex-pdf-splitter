"""HPP produksi dan harga jual mode cakupan C70 berdasarkan margin."""
from copy import deepcopy
from math import isfinite
from numbers import Real


COST_KEY = 'production_costs'
PAPERS = ('HVS 70', 'BP 57')
PAPER_COSTS = {
    'Unesco': (28, 37),
    'A5': (24, 30),
    'B5': (42, 47),
    'A4': (44, 60),
}
DEFAULT_COSTS = {
    'schema_version': 2,
    'finishing': 6000,
    'c70_margin_pct': 30.0,
    'rates': {
        size: {
            paper: {'paper': prices[i], 'bw_toner': 25,
                    'color_toner': 500, 'coverage_toner_100': 245.50}
            for i, paper in enumerate(PAPERS)
        }
        for size, prices in PAPER_COSTS.items()
    },
}


def get_costs(config):
    """Isi tarif HVS warna kosong dari paket awal; pertahankan tarif admin.

    Normalisasi berlaku saat dibaca, termasuk konfigurasi lama di Neon.
    Saat admin menyimpan, schema_version ikut tersimpan sehingga pengosongan
    tarif yang disengaja di versi berikutnya tetap dianggap belum lengkap.
    """
    costs = deepcopy(config.get(COST_KEY, DEFAULT_COSTS))
    costs.setdefault('c70_margin_pct', 30.0)
    if costs.get('schema_version', 1) < 2:
        for size in PAPER_COSTS:
            rate = costs.get('rates', {}).get(size, {}).get('HVS 70')
            if isinstance(rate, dict) and rate.get('color_toner') is None:
                rate['color_toner'] = 500
        costs['schema_version'] = 2
    # Acuan mode cakupan terpisah dari tarif tetap pada konfigurasi lama.
    for size_rates in costs.get('rates', {}).values():
        for rate in size_rates.values():
            rate.setdefault('coverage_toner_100', 245.50)
    return costs


def size_family(size):
    token = str(size).split()[0].upper() if str(size).split() else ''
    return {'UNESCO': 'Unesco', 'A5': 'A5', 'B5': 'B5', 'A4': 'A4'}.get(token)


def _amount(value, label, optional=False):
    if value is None and optional:
        return
    if (isinstance(value, bool) or not isinstance(value, Real)
            or not isfinite(value) or value < 0 or int(value) != value):
        raise ValueError(f'{label} harus berupa angka rupiah bulat, minimal 0.')


def validate_costs(costs):
    try:
        margin = costs.get('c70_margin_pct', 30.0)
        if (isinstance(margin, bool) or not isinstance(margin, Real)
                or not isfinite(margin) or not 0 <= margin < 100):
            raise ValueError('Margin jual C70 harus angka minimal 0% dan kurang dari 100%.')
        _amount(costs['finishing'], 'HPP finishing')
        for size in PAPER_COSTS:
            for paper in PAPERS:
                rate = costs['rates'][size][paper]
                for key, label in [('paper', 'Kertas'), ('bw_toner', 'Toner BW'),
                                   ('color_toner', 'Toner warna')]:
                    _amount(rate[key], f'{label} {size} {paper}', optional=key == 'color_toner')
                coverage_rate = rate.get('coverage_toner_100', 245.50)
                if (isinstance(coverage_rate, bool) or not isinstance(coverage_rate, Real)
                        or not isfinite(coverage_rate) or coverage_rate < 0):
                    raise ValueError('Tarif toner cakupan 100% harus angka minimal 0.')
    except (KeyError, TypeError) as exc:
        raise ValueError('Struktur tabel HPP belum lengkap.') from exc


def calculate_c70_price(config, size, paper, mode, binding, qty, color, bw, page_coverage):
    """Harga sebelum pembulatan/diskon khusus; seluruh halaman dicetak C70.

    Duplex soft cover = HPP / (1 - margin). Pengali jual simplex berlaku
    pada komponen isi; pengali hardcover pada finishing. Keduanya tetap
    terpisah dari HPP. Diskon oplah/matriks jual lama tidak diterapkan.
    """
    from decimal import Decimal
    if page_coverage is None:
        raise ValueError('Jalankan analisis PDF atau isi cakupan manual sebelum menghitung harga C70.')
    hpp = calculate_production(config, size, paper, qty, color, bw, 0,
                               page_coverage=page_coverage)
    if not hpp['complete']:
        raise ValueError('HPP C70 belum lengkap: ' + '; '.join(hpp['missing']))
    costs = get_costs(config)
    margin = Decimal(str(costs['c70_margin_pct']))
    divisor = 1 - margin / 100
    content_factor = config['simplex'] if mode == 'Simplex (Satu Sisi)' else 1
    finish_factor = config['hardcover'] if binding == 'Hard Cover' else 1
    for factor in (content_factor, finish_factor):
        if (isinstance(factor, bool) or not isinstance(factor, Real)
                or not isfinite(factor) or factor <= 0):
            raise ValueError('Pengali jual simplex/hardcover harus angka positif.')
    rate = costs['rates'][size_family(size)][paper]
    pages = color + bw
    area = sum((Decimal(str(v)) for v in page_coverage.values()), Decimal(0)) / 100
    content_cost = Decimal(str(rate['paper'])) * pages + Decimal(str(rate['coverage_toner_100'])) * area
    finish_cost = Decimal(str(costs['finishing'])) if pages else Decimal(0)
    content_price = content_cost * Decimal(str(content_factor)) / divisor
    finishing_price = finish_cost * Decimal(str(finish_factor)) / divisor
    unit = content_price + finishing_price
    total = unit * qty
    return dict(
        unit=float(unit), total=float(total), dp=int(total * Decimal(str(config['dp'])) / 100),
        discount=0, finishing_discount=0, finishing=float(finishing_price),
        color_rate=float((Decimal(str(rate['paper'])) + Decimal(str(rate['coverage_toner_100'])))
                         * Decimal(str(content_factor)) / divisor),
        bw_rate=float(Decimal(str(rate['paper'])) * Decimal(str(content_factor)) / divisor),
        full=float(total), avg_toner_pct=round(hpp['coverage_avg'], 2),
        toner_savings_unit=0, toner_savings_total=0,
        avg_page_rate=float(content_price / pages) if pages else 0,
        pricing_method='hpp_margin_c70', target_margin_pct=float(margin),
        hpp_unit=hpp['unit_cost'], content_sales_factor=content_factor,
        finishing_sales_factor=finish_factor,
    )


def calculate_production(config, size, paper, qty, color, bw, sales_total, *, page_coverage=None):
    """sales_total: subtotal cetak SETELAH diskon, tanpa jasa penyesuaian.

    Tanpa page_coverage, tarif tetap dan klasifikasi cetak akhir tetap berlaku.
    Dengan page_coverage, semua halaman memakai C70, termasuk hitam/abu-abu.
    Toner = tarif 100% × jumlah cakupan tiap halaman / 100; tanpa toner BW tambahan.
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
        # Decimal menjaga tarif Rp245,50 tanpa pembulatan per halaman.
        from decimal import Decimal
        coverage_sum = sum((Decimal(str(v)) for v in page_coverage.values()), Decimal(0))
        equivalent = coverage_sum / 100
        toner_rate = rate.get('coverage_toner_100', 245.50) if rate else None
        paper_unit = Decimal(str(rate['paper'])) * total_pages if rate else None
        toner_unit = Decimal(str(toner_rate)) * equivalent if rate else None
        finish = costs['finishing'] if total_pages else 0
        unit_decimal = paper_unit + toner_unit + Decimal(str(finish)) if rate else None
        total_decimal = unit_decimal * qty if rate else None
        unit_cost = float(unit_decimal) if rate else None
        total_cost = float(total_decimal) if rate else None
        profit = sales_total - total_cost if rate else None
        rows = [
            {'label': 'Kertas isi', 'pages': total_pages, 'rate': rate['paper'] if rate else None,
             'unit': float(paper_unit) if rate else None, 'total': float(paper_unit * qty) if rate else None},
            {'label': 'Toner C70 (seluruh area nonputih)', 'pages': None, 'rate': toner_rate,
             'unit': float(toner_unit) if rate else None, 'total': float(toner_unit * qty) if rate else None},
            {'label': 'Finishing + operasional', 'pages': None, 'rate': finish,
             'unit': finish, 'total': finish * qty},
        ]
        return {
            'complete': not missing, 'missing': missing, 'rows': rows,
            'unit_cost': unit_cost, 'total_cost': total_cost,
            'sales_total': sales_total, 'sales_unit': sales_total / qty,
            'profit_total': profit, 'profit_unit': profit / qty if rate else None,
            'margin_pct': profit / sales_total * 100 if rate and sales_total else None,
            'coverage_sum': float(coverage_sum), 'coverage_equivalent': float(equivalent),
            'coverage_avg': float(coverage_sum / total_pages) if total_pages else 0,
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


