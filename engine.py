import re
import time
import fitz
import numpy as np
import streamlit as st

PRICING_MATRIX = {
    'Unesco (15.5 x 23 cm)': {'base_finishing_soft': 27000, 'HVS 70': {'warna': 600, 'bw': 160}, 'BP 57': {'warna': 650, 'bw': 200}},
    'A5 (14.8 x 21 cm)': {'base_finishing_soft': 25000, 'HVS 70': {'warna': 500, 'bw': 150}, 'BP 57': {'warna': 550, 'bw': 180}},
    'B5 ISO (17.6 x 25 cm)': {'base_finishing_soft': 30000, 'HVS 70': {'warna': 800, 'bw': 180}, 'BP 57': {'warna': 850, 'bw': 210}},
    'B5 JIS (18.2 x 25.7 cm)': {'base_finishing_soft': 31000, 'HVS 70': {'warna': 900, 'bw': 190}, 'BP 57': {'warna': 950, 'bw': 220}},
    'A4 (21 x 29.7 cm)': {'base_finishing_soft': 31000, 'HVS 70': {'warna': 1000, 'bw': 200}, 'BP 57': {'warna': 1100, 'bw': 250}},
}

PRINT_CHOICES = ('Semua hitam-putih', 'Semua berwarna — Xerox C70', 'Campuran warna & hitam-putih')
SPLIT_CHOICES = ('Deteksi otomatis', 'Pilih halaman sendiri')


def print_job_signature(data, choice, split_method, mode, sensitivity=25, min_pct=0.10,
                        selection='', roman=0, pair=True):
    """Hanya parameter yang relevan memengaruhi hasil; harga/kuantitas dihitung terpisah."""
    import hashlib
    if choice not in PRINT_CHOICES or split_method not in SPLIT_CHOICES:
        raise ValueError('Pilihan cetak tidak dikenali.')
    common = ('print-workflow-v1', hashlib.sha256(data).hexdigest(), choice)
    if choice != PRINT_CHOICES[2]:
        return common
    if split_method == SPLIT_CHOICES[0]:
        return common + (split_method, mode, sensitivity, min_pct)
    return common + (split_method, mode, selection.strip(), roman, bool(pair))


@st.cache_data(show_spinner=False)
def analyze_print_job(data, signature):
    """Penugasan mesin, PDF unduhan, dan cakupan HPP dari satu berkas."""
    total = get_pdf_page_count(data)
    choice = signature[2]
    all_pages = list(range(1, total + 1))
    if choice == PRINT_CHOICES[0]:
        return dict(colors=[], blacks=all_pages, color_pdf=None, bw_pdf=data,
                    coverage={}, selected_colors=[], detected_colors=[], added_pairs=[])
    if choice == PRINT_CHOICES[1]:
        detected, coverage = measure_printed_area(data, 25, 0.10)
        return dict(colors=all_pages, blacks=[], color_pdf=data, bw_pdf=None,
                    coverage=coverage, selected_colors=all_pages, detected_colors=detected, added_pairs=[])
    split_method, mode = signature[3:5]
    if split_method == SPLIT_CHOICES[0]:
        sensitivity, min_pct = signature[5:7]
        selected, coverage = measure_printed_area(data, sensitivity, min_pct)
        detected = selected
        pair = mode.startswith('Duplex')
    else:
        selection, roman, pair = signature[5:8]
        if roman < 0 or roman > total:
            raise ValueError('Jumlah halaman Romawi harus berada dalam jumlah halaman PDF.')
        selected, _, errors, _ = parse_page_input(selection, total, roman)
        if errors:
            raise ValueError(' • '.join(errors))
        detected, coverage = measure_printed_area(data, 25, 0.10)
        pair = pair and mode.startswith('Duplex')
    assigned = add_duplex_pairs(selected, total) if pair else selected
    colors, blacks, cb, bb = split_pdf_by_pages(data, tuple(assigned), total)
    return dict(colors=colors, blacks=blacks, color_pdf=cb, bw_pdf=bb, coverage=coverage,
                selected_colors=selected, detected_colors=detected,
                added_pairs=sorted(set(colors) - set(selected)))

def format_rupiah(value):
    return f'Rp {int(round(value)):,}'.replace(',', '.')

@st.cache_data(show_spinner=False)
def get_pdf_page_count(file_bytes):
    with fitz.open(stream=file_bytes, filetype='pdf') as doc:
        if doc.needs_pass:
            raise ValueError('PDF terkunci kata sandi. Unggah PDF tanpa kata sandi.')
        total = len(doc)
    if total < 1:
        raise ValueError('PDF tidak memiliki halaman.')
    return total

ROMAN_VALUES = {'I': 1, 'V': 5, 'X': 10, 'L': 50, 'C': 100, 'D': 500, 'M': 1000}

def int_to_roman(number):
    if number <= 0:
        return ''
    pairs = [(1000, 'M'), (900, 'CM'), (500, 'D'), (400, 'CD'), (100, 'C'), (90, 'XC'), (50, 'L'), (40, 'XL'), (10, 'X'), (9, 'IX'), (5, 'V'), (4, 'IV'), (1, 'I')]
    result = []
    for value, symbol in pairs:
        while number >= value:
            result.append(symbol)
            number -= value
    return ''.join(result)

def roman_to_int(value):
    value = value.upper()
    if not value or not re.fullmatch('[IVXLCDM]+', value):
        return None
    total = 0
    prev = 0
    for char in reversed(value):
        current = ROMAN_VALUES[char]
        if current < prev:
            total -= current
        else:
            total += current
            prev = current
    if int_to_roman(total) != value:
        return None
    return total

def is_roman_token(token):
    return bool(re.fullmatch('[ivxlcdmIVXLCDM]+', token))

def expand_page_token(token):
    token = token.strip()
    if not token:
        return ('error', 'Token kosong')
    if '-' in token:
        parts = token.split('-')
        if len(parts) != 2:
            return ('error', f'Format tidak dikenali: {token}')
        left, right = (parts[0], parts[1])
        if is_roman_token(left) and is_roman_token(right):
            a = roman_to_int(left)
            b = roman_to_int(right)
            if a is None or b is None:
                return ('error', f'Romawi tidak valid: {token}')
            if a > b:
                a, b = (b, a)
            return ('roman', list(range(a, b + 1)))
        if left.isdigit() and right.isdigit():
            a, b = (int(left), int(right))
            if a > b:
                a, b = (b, a)
            return ('arabic', list(range(a, b + 1)))
        return ('error', f'Format range tidak dikenali: {token}')
    if is_roman_token(token):
        value = roman_to_int(token)
        if value is None:
            return ('error', f'Romawi tidak valid: {token}')
        return ('roman', [value])
    if token.isdigit():
        return ('arabic', [int(token)])
    return ('error', f'Format tidak dikenali: {token}')

def parse_page_input(text, total_pages, roman_count):
    if not text or not text.strip():
        return ([], [], [], [])
    if roman_count < 0:
        return ([], [], [], ['Jumlah halaman Romawi tidak valid.'])
    normalized_text = text.replace('–', '-').replace('—', '-')
    normalized_text = re.sub(r'\s*-\s*', '-', normalized_text)
    tokens = [x.strip() for x in re.split(r'[,;\s]+', normalized_text) if x.strip()]
    pdf_pages = set()
    mapping_rows = []
    errors = []
    for token in tokens:
        kind, values = expand_page_token(token)
        if kind == 'error':
            errors.append(values)
            continue
        for value in values:
            if kind == 'roman':
                if value > roman_count:
                    errors.append(f'{token}: halaman Romawi {int_to_roman(value).lower()} melebihi jumlah Romawi ({roman_count}).')
                    continue
                pdf_page = value
                label = int_to_roman(value).lower()
            else:
                pdf_page = roman_count + value
                label = str(value)
                max_arabic = max(0, total_pages - roman_count)
                if value < 1 or value > max_arabic:
                    errors.append(f'{token}: halaman Arab {value} berada di luar rentang 1-{max_arabic}.')
                    continue
            if pdf_page < 1 or pdf_page > total_pages:
                errors.append(f'{token}: menghasilkan PDF halaman {pdf_page}, di luar rentang 1-{total_pages}.')
                continue
            pdf_pages.add(pdf_page)
            mapping_rows.append({'input': label, 'jenis': 'Romawi' if kind == 'roman' else 'Arab', 'nomor': value, 'pdf_page': pdf_page})
    sorted_pages = sorted(pdf_pages)
    unique_mapping = {}
    for row in mapping_rows:
        key = (row['jenis'], row['nomor'], row['pdf_page'])
        unique_mapping[key] = row
    mapping_rows = sorted(unique_mapping.values(), key=lambda x: x['pdf_page'])
    return (sorted_pages, mapping_rows, errors, tokens)

def add_duplex_pairs(selected_pages, total_pages):
    result = set(selected_pages)
    for page in selected_pages:
        if page % 2 == 1:
            pair = page + 1
        else:
            pair = page - 1
        if 1 <= pair <= total_pages:
            result.add(pair)
    return sorted(result)

@st.cache_data(show_spinner='Memisahkan halaman PDF...')
def split_pdf_by_pages(file_bytes, selected_pages, total_pages):
    doc = fitz.open(stream=file_bytes, filetype='pdf')
    selected_set = set(selected_pages)
    doc_selected = fitz.open()
    doc_remaining = fitz.open()
    for page_num in range(total_pages):
        actual_page = page_num + 1
        if actual_page in selected_set:
            doc_selected.insert_pdf(doc, from_page=page_num, to_page=page_num)
        else:
            doc_remaining.insert_pdf(doc, from_page=page_num, to_page=page_num)
    pdf_selected = doc_selected.write() if len(doc_selected) else None
    pdf_remaining = doc_remaining.write() if len(doc_remaining) else None
    doc_selected.close()
    doc_remaining.close()
    doc.close()
    remaining_pages = [p for p in range(1, total_pages + 1) if p not in selected_set]
    return (list(selected_pages), remaining_pages, pdf_selected, pdf_remaining)

def _color_histogram(pix):
    """Exact RGB contrast counts, with bounded temporary arrays per chunk."""
    rgb = np.frombuffer(pix.samples_mv, dtype=np.uint8).reshape(-1, 3)
    histogram = np.zeros(256, dtype=np.int64)
    for start in range(0, len(rgb), 262144):
        block = rgb[start:start + 262144]
        low = np.minimum(np.minimum(block[:, 0], block[:, 1]), block[:, 2])
        high = np.maximum(np.maximum(block[:, 0], block[:, 1]), block[:, 2])
        histogram += np.bincount((high - low)[low < 242], minlength=256)
    return histogram.tolist()


@st.cache_data(show_spinner=False, max_entries=8)
def analyze_pdf_pages(file_bytes, dpi=150, _show_progress=False):
    """Render each page once; retain coverage and color contrast histograms.

    A histogram makes mixed-page thresholds adjustable without rendering again.
    White tolerance, resolution and measurement area stay unchanged.
    Optional progress is owned here so Streamlit can safely replay cached UI.
    """
    if dpi < 1:
        raise ValueError('Parameter analisis area tidak valid.')
    with fitz.open(stream=file_bytes, filetype='pdf') as doc:
        if doc.needs_pass or not len(doc):
            raise ValueError('PDF harus memiliki halaman dan tidak terkunci.')
        coverage, histograms, pixels = {}, {}, {}
        progress = st.progress(0.0, text=f'Menganalisis PDF · 0/{len(doc)} halaman') if _show_progress else None
        started = last_update = time.monotonic()
        try:
            for pno, page in enumerate(doc, start=1):
                pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False)
                histogram = _color_histogram(pix)
                count = pix.width * pix.height
                coverage[pno] = sum(histogram) * 100.0 / count
                histograms[pno] = histogram
                pixels[pno] = count
                del pix
                now = time.monotonic()
                if progress is not None and (pno == len(doc) or now - last_update >= 0.25):
                    progress.progress(pno / len(doc), text=(
                        f'Menganalisis PDF · {pno}/{len(doc)} halaman · {int(now - started)} detik'))
                    last_update = now
        finally:
            if progress is not None:
                progress.empty()
        return {'total': len(doc), 'coverage': coverage,
                'histograms': histograms, 'pixels': pixels}


def classify_pdf_pages(analysis, sens=25, min_pct=0.10):
    if not 0 <= sens <= 255 or not 0 <= min_pct <= 100:
        raise ValueError('Parameter analisis area tidak valid.')
    pages = []
    for pno, histogram in analysis['histograms'].items():
        # Contrast is an integer; strictly greater than the threshold.
        chromatic = sum(histogram[int(sens) + 1:])
        if chromatic > 0 and chromatic * 100.0 / analysis['pixels'][pno] >= min_pct:
            pages.append(pno)
    return sorted(pages)


@st.cache_data(show_spinner='Mengukur area tercetak dan mendeteksi halaman warna...', max_entries=8)
def measure_printed_area(file_bytes, sens=25, min_pct=0.10, dpi=150):
    """Nonwhite area / rendered PDF page; each pixel counted only once."""
    analysis = analyze_pdf_pages(file_bytes) if dpi == 150 else analyze_pdf_pages(file_bytes, dpi)
    return classify_pdf_pages(analysis, sens, min_pct), analysis['coverage']


@st.cache_data(show_spinner='Mendeteksi warna dan memisahkan PDF...')
def process_and_split_pdf(file_bytes, force_bw, sens, min_pct, mode, total_p):
    pure_color_pages, page_toner_pcts = measure_printed_area(file_bytes, sens, min_pct)
    if len(page_toner_pcts) != total_p:
        raise ValueError('Jumlah halaman analisis tidak cocok dengan PDF.')
    if force_bw:
        pure_color_pages = []
    colors = pure_color_pages
    if mode == 'Duplex (Bolak-balik)' and not force_bw:
        colors = add_duplex_pairs(colors, total_p)
    colors, blacks, cb, bb = split_pdf_by_pages(file_bytes, tuple(colors), total_p)
    return colors, blacks, cb, bb, pure_color_pages, page_toner_pcts



