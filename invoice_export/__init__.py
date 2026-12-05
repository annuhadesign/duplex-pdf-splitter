"""Portable HTML/PNG invoice presentation; financial values come from TXT output."""
import html
import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parent
_component = components.declare_component('litnus_invoice_export', path=str(ROOT))


def _filename_part(value, fallback, length):
    value = re.sub(r'[^\w.-]+', '_', str(value), flags=re.UNICODE).strip('._')
    return value.encode('utf-8')[:length].decode('utf-8', errors='ignore').rstrip('._') or fallback


def _formatted(value):
    escaped = html.escape(value)
    escaped = re.sub(r'\*([^*\n]+)\*', r'<strong>\1</strong>', escaped)
    return re.sub(r'^_([^\n]+)_$', r'<em>\1</em>', escaped)


def build_invoice_model(invoice, pdf_name, customer, *, now=None):
    """No price calculations here: preserve all canonical invoice lines."""
    now = now or datetime.now(ZoneInfo('Asia/Jakarta'))
    if now.tzinfo is None:
        raise ValueError('Waktu ekspor harus memiliki zona waktu.')
    now = now.astimezone(ZoneInfo('Asia/Jakarta'))
    stem = re.sub(r'\.pdf$', '', str(pdf_name), flags=re.IGNORECASE)
    filename = ('Nota_' + _filename_part(stem, 'Naskah', 65) + '_'
                + _filename_part(customer, 'Tanpa_Klien', 45)
                + now.strftime('_%Y-%m-%d_%H-%M-%S_WIB'))
    heading, _, body = invoice.strip().partition('\n')
    blocks = []
    for block in re.split(r'\n\s*\n', body.strip()):
        rows = []
        for line in block.splitlines():
            if re.fullmatch(r'[=-]{3,}', line.strip()):
                rows.append('<hr>')
                continue
            plain = line.strip('*_')
            if plain.startswith(('TOTAL:', 'TOTAL SEMENTARA', 'Kurang Bayar:','Kurang Bayar (')):
                label, _, amount = plain.partition(':')
                rows.append(f'<div class="amount"><span>{html.escape(label)}</span><strong>{html.escape(amount.strip())}</strong></div>')
            elif line.startswith('• '):
                rows.append(f'<div class="bank">{_formatted(line[2:])}</div>')
            elif ':' in line and len(line.partition(':')[0]) < 65 and not line.startswith(('*','_')):
                label, _, value = line.partition(':')
                rows.append(f'<div class="detail"><span>{html.escape(label)}</span><div>{_formatted(value.strip())}</div></div>')
            else:
                rows.append(f'<p>{_formatted(line)}</p>')
        blocks.append('<section>' + ''.join(rows) + '</section>')
    created = now.strftime('%d/%m/%Y · %H:%M:%S WIB')
    markup = (
        '<header><div class="brand">Litnus<span>PrintLab</span></div><div class="eyebrow">TAGIHAN CETAK</div></header>'
        f'<div class="document-title"><h1>{html.escape(heading.strip("*"))}</h1>'
        f'<div class="created">Dibuat {created}</div></div>'
        f'<div class="source"><b>Berkas:</b> {html.escape(str(pdf_name))}</div>'
        + ''.join(blocks)
        + '<footer>PT Literasi Nusantara Abadi Grup · Litnus PrintLab</footer>'
    )
    return {'markup': markup, 'filename': filename, 'created': created}


def standalone_html(model):
    document = (ROOT / 'index.html').read_text(encoding='utf-8')
    payload = json.dumps(model, ensure_ascii=True).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    for name in ('html2canvas.min.js', 'export.js'):
        script = (ROOT / name).read_text(encoding='utf-8').replace('</script', '<\\/script')
        prefix = f'<script>window.LITNUS_INVOICE={payload};</script>' if name == 'export.js' else ''
        document = document.replace(f'<script src="{name}"></script>', prefix + '<script>' + script + '</script>')
    return document


def render_invoice_export(invoice, pdf_name, customer, *, key):
    model = build_invoice_model(invoice, pdf_name, customer)
    _component(model=model, document=standalone_html(model), key=key, default=None)
