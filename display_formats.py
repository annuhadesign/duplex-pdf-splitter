"""Display-only rounding; never used by cost calculations."""

def decimal_one(value):
    return f'{float(value):.1f}'.replace('.', ',')


def coverage_item(page, coverage, level=None):
    high = float(coverage) > 50
    css = 'coverage-item coverage-high' if high else 'coverage-item'
    detail = f' → <b>{level}%</b>' if level is not None else ' · toner hitam putih tetap'
    return (f'<span class="{css}"><b>Hlm {int(page)}:</b> {decimal_one(coverage)}%'
            + detail + (' <strong>· &gt;50%</strong>' if high else '') + '</span>')
