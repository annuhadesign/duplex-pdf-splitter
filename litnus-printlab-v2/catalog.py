"""Geometry and material catalog; intentionally contains no business tariffs."""
from copy import deepcopy
from math import isfinite
from numbers import Real

PAGE_SIZES = {'A5': (148, 210), 'Unesco': (155, 230), 'B5 ISO': (176, 250),
              'B5 JIS': (182, 257), 'A4': (210, 297)}
SIZE_LABELS = ('Unesco (15.5 x 23 cm)', 'A5 (14.8 x 21 cm)', 'B5 ISO (17.6 x 25 cm)',
               'B5 JIS (18.2 x 25.7 cm)', 'A4 (21 x 29.7 cm)')
LEGACY_BINDINGS = ('Soft Cover', 'Hard Cover')
LEGACY_PAPERS = ('HVS 70', 'BP 57')
PACK_LEGACY = 'Paket finishing lama'
PACK_DETAIL = 'Bahan & jilid terpisah'
NONE_LAMINATION = 'Tanpa laminasi'


def size_family(size):
    text = str(size).upper()
    if text.startswith('B5'):
        return 'B5 JIS' if 'JIS' in text else 'B5 ISO'
    token = text.split()[0] if text.split() else ''
    return {'UNESCO': 'Unesco', 'A5': 'A5', 'A4': 'A4'}.get(token)


def optional_amount(value, label):
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value) or value < 0 or int(value) != value:
        raise ValueError(f'{label} harus rupiah bulat minimal 0 atau kosong.')


def blank_rates():
    return {size: None for size in PAGE_SIZES}


def blank_entry(active=False):
    return {'active': active, 'rates': blank_rates()}


def normalize_catalog(costs):
    """Material names are stable keys. None means unconfigured, not zero."""
    source = costs.get('catalog') or {}
    if not isinstance(source, dict):
        raise ValueError('Struktur master bahan tidak valid.')
    paper_source = source.get('papers')
    if paper_source is None:
        paper_source = {}
        rates = costs.get('rates') or {}
        names = list(dict.fromkeys([*LEGACY_PAPERS, *(p for row in rates.values() for p in row)]))
        for name in names:
            paper_source[name] = {'active': True, 'rates': {
                size: rates.get(size, rates.get('B5', {}) if size.startswith('B5') else {}).get(name, {}).get('paper')
                for size in PAGE_SIZES}}
    out = {}
    for group, original in [('papers', paper_source),
                            ('covers', source.get('covers', {'Art Carton 260 gsm': blank_entry()})),
                            ('laminations', source.get('laminations', {'Doff': blank_entry(), 'Glossy': blank_entry()})),
                            ('bindings', source.get('bindings', {x: blank_entry() for x in LEGACY_BINDINGS}))]:
        if not isinstance(original, dict):
            raise ValueError('Struktur master bahan tidak valid.')
        out[group] = {}
        for name, entry in original.items():
            if not isinstance(name, str) or not name.strip() or len(name) > 100 or not isinstance(entry, dict):
                raise ValueError('Nama/struktur bahan tidak valid.')
            if name != name.strip() or any(ord(c) < 32 for c in name):
                raise ValueError('Nama bahan tidak boleh memiliki spasi tepi atau karakter kontrol.')
            if group == 'laminations' and name.casefold() == NONE_LAMINATION.casefold():
                raise ValueError('Tanpa laminasi adalah opsi bawaan tanpa biaya, bukan tarif bahan.')
            active = entry.get('active', False)
            if not isinstance(active, bool):
                raise ValueError('Status aktif bahan harus benar atau salah.')
            rates = entry.get('rates') or {}
            row = {'active': active, 'rates': {s: rates.get(s) for s in PAGE_SIZES}}
            if group == 'covers':
                prints = entry.get('print_rates') or {}
                row['print_rates'] = {s: prints.get(s) for s in PAGE_SIZES}
            if group == 'bindings':
                overrides = entry.get('sale_overrides') or {}
                row['sale_overrides'] = {s: overrides.get(s) for s in PAGE_SIZES}
            for key in ('rates', 'print_rates', 'sale_overrides'):
                for size, value in row.get(key, {}).items():
                    optional_amount(value, f'{name} / {size}')
            if name.casefold() in {k.casefold() for k in out[group]}:
                raise ValueError('Nama bahan tidak boleh duplikat.')
            out[group][name] = row
    return out


def available(costs, group, size):
    family = size_family(size)
    return [name for name, row in costs['catalog'][group].items()
            if row['active'] and row['rates'].get(family) is not None
            and (group != 'covers' or row['print_rates'].get(family) is not None)]


def package_options(costs, size):
    choices = []
    if costs.get('legacy_enabled', True) and costs.get('finishing') is not None:
        choices.append(PACK_LEGACY)
    if available(costs, 'covers', size) and available(costs, 'bindings', size):
        choices.append(PACK_DETAIL)
    return choices


def _rate(costs, group, name, family, field='rates'):
    row = costs['catalog'][group].get(name)
    if not row or not row['active'] or row[field].get(family) is None:
        raise ValueError('Spesifikasi bahan belum tersedia untuk ukuran ini. Hubungi admin.')
    return row[field][family]


def finishing_components(costs, size, binding, cover=None, lamination=None, pages=1):
    """Bundled legacy OR detailed material costs; never both."""
    if cover is None:
        if (lamination not in (None, NONE_LAMINATION) or not costs.get('legacy_enabled', True)
                or costs.get('finishing') is None or binding not in LEGACY_BINDINGS):
            raise ValueError('Paket finishing lama belum tersedia.')
        return [{'label': 'Paket finishing & operasional lama', 'unit': costs['finishing'] if pages else 0,
                 'kind': 'legacy'}]
    family = size_family(size)
    cover_cost = _rate(costs, 'covers', cover, family)
    print_cost = _rate(costs, 'covers', cover, family, 'print_rates')
    binding_cost = _rate(costs, 'bindings', binding, family)
    rows = [{'label': f'Bahan cover — {cover}', 'unit': cover_cost, 'kind': 'cover'},
            {'label': 'Cetak cover', 'unit': print_cost, 'kind': 'cover_print'},
            {'label': f'Penjilidan — {binding}', 'unit': binding_cost, 'kind': 'binding',
             'sale_override': costs['catalog']['bindings'][binding]['sale_overrides'].get(family)}]
    if lamination not in (None, NONE_LAMINATION):
        rows.append({'label': f'Laminasi — {lamination}', 'unit': _rate(costs, 'laminations', lamination, family),
                     'kind': 'lamination'})
    if not pages:
        for row in rows:
            row['unit'] = 0
            row.pop('sale_override', None)
    return rows


def specification(binding, cover, lamination):
    if cover is None:
        return f'{binding} | {PACK_LEGACY}'
    return f'{binding} | Cover: {cover} | {lamination or NONE_LAMINATION}'
