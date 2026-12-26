"""Operational PDF limits to protect shared Streamlit resources."""
MAX_PDF_BYTES = 200 * 1024 * 1024
MAX_PDF_PAGES = 2000
MAX_RENDER_PIXELS = 24_000_000


def check_size(data):
    if len(data) > MAX_PDF_BYTES:
        raise ValueError('Batas ukuran PDF 200 MB.')


def check_document(doc):
    if doc.needs_pass:
        raise ValueError('PDF terkunci kata sandi. Unggah PDF tanpa kata sandi.')
    if len(doc) < 1:
        raise ValueError('PDF tidak memiliki halaman.')
    if len(doc) > MAX_PDF_PAGES:
        raise ValueError(f'PDF melebihi batas {MAX_PDF_PAGES} halaman. Bagi dokumen untuk analisis.')


def check_render(page, dpi):
    if page.rect.width * page.rect.height * (dpi / 72) ** 2 > MAX_RENDER_PIXELS:
        raise ValueError('Ukuran halaman terlalu besar untuk analisis warna aman.')
