"""Local PDF.js reader: the document stays in the user's Streamlit session."""
import base64
import hashlib
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

import streamlit.components.v1 as components

def _static_directory():
    # Unpack the bundled renderer and local controls into a
    # content-addressed temporary directory, never into the Git checkout.
    source = Path(__file__).resolve().parent
    names = ('index.html', 'reader.mjs', 'page_layout.mjs', 'vendor.zip')
    digest = hashlib.sha256()
    for name in names:
        digest.update((source / name).read_bytes())
    parent = Path(tempfile.gettempdir()) / 'litnus-pdf-reader'
    parent.mkdir(parents=True, exist_ok=True)
    target = parent / digest.hexdigest()
    if not (target / 'READY').is_file():
        staging = Path(tempfile.mkdtemp(prefix='extract-', dir=parent))
        try:
            with zipfile.ZipFile(source / 'vendor.zip') as archive:
                for member in archive.infolist():
                    destination = (staging / member.filename).resolve()
                    if not destination.is_relative_to(staging.resolve()):
                        raise ValueError('Lokasi aset PDF tidak valid.')
                archive.extractall(staging)
            for name in ('index.html', 'reader.mjs', 'page_layout.mjs'):
                shutil.copyfile(source / name, staging / name)
            (staging / 'READY').write_text('ok', encoding='utf-8')
            try:
                os.rename(staging, target)
            except OSError:
                # Another worker may have published the same complete assets.
                if not (target / 'READY').is_file():
                    raise
        finally:
            if staging.exists():
                shutil.rmtree(staging)
    return str(target)


_reader = components.declare_component('litnus_pdf_reader', path=_static_directory())


def render_pdf_reader(data, filename, *, key, color_pages=None, bw_pages=None, duplex=True):
    """Retain page/zoom across price edits, reset when the actual PDF changes."""
    _reader(
        pdf_base64=base64.b64encode(data).decode('ascii'),
        document_id=hashlib.sha256(data).hexdigest(),
        filename=Path(filename).name,
        color_pages=sorted(set(color_pages)) if color_pages is not None else None,
        bw_pages=sorted(set(bw_pages)) if bw_pages is not None else None,
        duplex=bool(duplex),
        key=key,
        default=None,
    )

