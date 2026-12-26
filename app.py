from display_formats import decimal_one, coverage_item
import copy
import json
import html
import os
import hashlib
import base64
from pathlib import Path
from urllib.parse import quote
import fitz
import streamlit as st
from engine import (
    measure_printed_area, analyze_pdf_pages,
    PRINT_CHOICES, SPLIT_CHOICES, print_job_signature, analyze_print_job,
    parse_page_input,
    add_duplex_pairs,
    split_pdf_by_pages,
    process_and_split_pdf,
    get_pdf_page_count,
    format_rupiah as rp,
)
from settings import DEFAULT, setup, read, save, calculate, validate, connect, ready
from quote_card import render_quote_card
from preflight import compare_pdf, target_dimensions, infer_default_size
from preflight_ui import (
    CSS as PREFLIGHT_CSS, MENU_LABELS, MENU_HELP, info_html,
    inspect_cached, render_report, render_comparison,
)
from print_documents import (build_documents, safe_filename, with_adjustment, with_special_discount,
                             invoice_totals, SHIPPING_VENDORS, PAYMENT_SCHEMES)
from text_export import render_text_export
from quantity_offers import render_quantity_offers
from print_comparison import (LABELS as ROUTE_NAMES, route_assignments, comparison_quotes,
                              render_choices, render_route_offers, render_route_costs, selected_route_label)
from pricing import PRICING_KEY, policy_draft, validate_pricing, calculate_margin, ROUTE_LABELS
from production_costs import COST_KEY, get_costs
from catalog import (SIZE_LABELS, available, package_options, PACK_LEGACY, PACK_DETAIL,
                     LEGACY_BINDINGS, NONE_LAMINATION, specification)
from hpp_access import identity, hpp_unlocked, lock_hpp, render_hpp_gate, monitor_hpp_access
from config_migration import merge_seed
from quote_history import account, save_quote, list_quotes
from operations import actor as operations_actor
from operations_roles import finance_unlocked,monitor_finance,lock_finance,can as operations_can
from operations_ui import render as render_operations, create_from_calculator
from production_costs_ui import (edit_costs, render_production, render_simulation,
                                 render_content_volume_prices, render_sale_details)

BRAND_ASSETS = Path(__file__).resolve().parent / 'assets'

st.set_page_config(
    page_title='Litnus PrintLab',
    page_icon=str(BRAND_ASSETS / 'icon-192.png'),
    layout='wide',
    initial_sidebar_state='collapsed',
)

# ==========================================
# KOLEKSI IKON SVG PROPORSIONAL (2X FONT)
# ==========================================
MENU = {
    'Kalkulator Cepat': (
        'Jumlah halaman saja',
        '<rect x="3" y="3" width="7" height="7" rx="1.8"/><rect x="14" y="3" width="7" height="7" rx="1.8"/><rect x="3" y="14" width="7" height="7" rx="1.8"/><rect x="14" y="14" width="7" height="7" rx="1.8"/>',
    ),
    'Deteksi Warna PDF': (
        'Analisis warna otomatis',
        '<path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/>',
    ),
    'Admin Tarif': (
        None,
        '<rect x="3" y="11" width="18" height="10" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    ),
}

# Keep internal page keys compatible with existing saved drafts.
MENU = {key: MENU[key] for key in ('Deteksi Warna PDF', 'Kalkulator Cepat', 'Admin Tarif')}
MENU_LABELS.update({'Deteksi Warna PDF': 'Hitung Harga Cetak', 'Kalkulator Cepat': 'Estimasi Tanpa PDF', 'Riwayat Penawaran': 'Riwayat penawaran', 'Operasional': 'Operasional'})
MENU_HELP.update({
    'Deteksi Warna PDF': 'Unggah PDF dan bandingkan tiga harga sekaligus. Pilih jenis cetak isi di Harga & penawaran; pemilahan otomatis dan manual tersedia di sana.',
    'Kalkulator Cepat': 'Perkirakan harga dari jumlah halaman tanpa mengunggah PDF.',
    'Riwayat Penawaran': 'Penawaran yang disimpan oleh akun Google ini.',
    'Operasional': 'Pelanggan, penawaran resmi, pesanan dan produksi. Dashboard internal memerlukan PIN.',
})


@st.cache_data(show_spinner=False)
def icon_svg(path, color='#0d8480', size=30):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="{size}" height="{size}" '
        f'fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{path}</svg>'
    )


@st.cache_data(show_spinner=False)
def icon_data_uri(path, color='#0d8480', size=30):
    return quote(icon_svg(path, color, size), safe='')


# ==========================================
# ENGINE INTERNAL: AUTO-DETECT KOMPLEKSITAS TONER FULL COLOUR
# ==========================================
@st.cache_data(show_spinner='Mengukur area nonputih seluruh halaman...', scope='session', ttl=600, max_entries=2)
def analyze_full_color_toner_pdf(file_bytes, total_p, sensitivity=25, min_pct=0.10):
    colors, coverage = measure_printed_area(file_bytes, sensitivity, min_pct)
    if len(coverage) != total_p:
        raise ValueError('Jumlah halaman analisis tidak cocok dengan PDF.')
    color_set = set(colors)
    blacks = [p for p in range(1, total_p + 1) if p not in color_set]
    # Semua halaman tetap dicetak di C70; PDF lengkap menjaga urutan duplex.
    return colors, blacks, file_bytes, None, coverage


def calculate_with_toner_complexity(
    d, size, paper, mode, binding, qty, color, bw, override=None,
    full_color_complexity_mode=False, page_toner_pcts=None,
    color_pages_list=None, print_route=None, cover=None, lamination=None,
):
    return calculate_margin(
        d, size, paper, mode, binding, qty, color, bw, override,
        full_color_complexity_mode=full_color_complexity_mode,
        page_toner_pcts=page_toner_pcts,
        color_pages_list=color_pages_list, print_route=print_route, cover=cover, lamination=lamination,
    )


# ==========================================
# CSS TEMA FLOATING CANVAS (RESPONSIF, SCROLLBAR AMAN, TOMBOL SESI MENTOK BAWAH)
# ==========================================
st.markdown('''<style>
@import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700;800&display=swap');

:root {
    --canvas-height: 92vh;
    --canvas-margin: 4vh;
    --canvas-inset: 20px;
    --litnus-green-start: #0b6e6d;
    --litnus-green-end: #178d89;
    --litnus-green-gradient: linear-gradient(95deg, var(--litnus-green-start), var(--litnus-green-end));
}
@supports (height: 100dvh) {
    :root {
        --canvas-height: 92dvh;
        --canvas-margin: 4dvh;
    }
}

html, body, [class*="css"] {
    font-family: 'Poppins', sans-serif !important;
    color: #142829;
}

html, body, [data-testid="stAppViewContainer"] {
    overflow: hidden !important;
    height: 100vh !important;
    height: 100dvh !important;
}
[data-testid="stMain"], .main {
    height: 100% !important;
    min-height: 0 !important;
    overflow: hidden !important;
}

header[data-testid="stHeader"] {
    display: none !important;
}
[data-testid="stSidebar"], [data-testid="collapsedControl"] {
    display: none !important;
}

.stApp {
    background:
        radial-gradient(circle at 92% 45%, rgba(208, 198, 240, 0.65) 0%, transparent 45%),
        radial-gradient(circle at 15% 85%, rgba(164, 206, 202, 0.7) 0%, transparent 55%),
        linear-gradient(135deg, #b7d4d0 0%, #c8e0dc 50%, #bfd6d8 100%) !important;
    background-attachment: fixed !important;
}

.block-container {
    max-width: 1360px !important;
    width: 95vw !important;
    height: var(--canvas-height) !important;
    margin: var(--canvas-margin) auto !important;
    padding: 0 !important;
    display: block !important;
    background: linear-gradient(125deg, rgba(232, 244, 242, 0.96) 0%, rgba(220, 238, 236, 0.93) 65%, rgba(232, 230, 245, 0.93) 100%) !important;
    border: 2.5px solid rgba(255, 255, 255, 0.88) !important;
    border-radius: 34px !important;
    box-shadow:
        0 28px 60px rgba(18, 52, 56, 0.14),
        0 10px 22px rgba(18, 52, 56, 0.06),
        inset 0 1px 2px rgba(255, 255, 255, 0.95) !important;
    overflow: hidden !important;
    box-sizing: border-box !important;
}

/* The frame owns the height; only its inset workspace scrolls on desktop. */
.block-container > [data-testid="stVerticalBlock"],
.block-container > [data-testid="stVerticalBlockBorderWrapper"],
.block-container > [data-testid="stVerticalBlockBorderWrapper"] > div,
.block-container > [data-testid="stVerticalBlockBorderWrapper"] > div > [data-testid="stVerticalBlock"],
.st-key-canvas_shell,
.st-key-canvas_shell > div,
.st-key-canvas_shell > div > [data-testid="stVerticalBlock"],
.st-key-canvas_shell [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-canvas_sidebar) {
    height: 100% !important;
    min-height: 0 !important;
    gap: 0 !important;
}
.st-key-canvas_shell [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-canvas_sidebar) {
    flex-wrap: nowrap !important;
    align-items: stretch !important;
}
.block-container [data-testid="stLayoutWrapper"]:has(.st-key-canvas_shell),
.st-key-canvas_shell [data-testid="stLayoutWrapper"]:has(.st-key-canvas_sidebar),
.st-key-canvas_shell [data-testid="stLayoutWrapper"]:has(.st-key-canvas_main) {
    height: 100% !important;
    min-height: 0 !important;
    flex: 1 1 0% !important;
}
.st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_sidebar) {
    flex: 0 0 300px !important;
    width: 300px !important;
}
.st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_main) {
    flex: 1 1 0% !important;
    padding: var(--canvas-inset) 16px var(--canvas-inset) 0 !important;
    box-sizing: border-box !important;
}
.st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_sidebar),
.st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_main),
.st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_sidebar) > div,
.st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_main) > div {
    height: 100% !important;
    min-height: 0 !important;
}
.st-key-canvas_shell [data-testid="stColumn"],
.st-key-canvas_shell [data-testid="stVerticalBlock"],
.st-key-canvas_shell [data-testid="stLayoutWrapper"],
.st-key-canvas_shell [data-testid="stElementContainer"],
.st-key-canvas_shell [data-testid="stMarkdownContainer"] {
    min-width: 0 !important;
    box-sizing: border-box !important;
}
.st-key-canvas_main [data-testid="stElementContainer"] {
    max-width: 100%;
}

.st-key-canvas_sidebar {
    padding: 2.1rem 1.4rem 1.6rem 1.85rem !important;
    border-right: 1.5px solid rgba(255, 255, 255, 0.65);
    height: 100% !important;
    min-height: 0 !important;
    overflow-y: auto !important;
    overflow-x: hidden !important;
    box-sizing: border-box !important;
    display: flex !important;
    flex-direction: column !important;
    justify-content: space-between !important;
}
.st-key-canvas_sidebar[data-testid="stVerticalBlockBorderWrapper"] > div,
.st-key-canvas_sidebar[data-testid="stVerticalBlockBorderWrapper"] > div > [data-testid="stVerticalBlock"] {
    height: 100% !important;
    display: flex !important;
    flex-direction: column !important;
    justify-content: space-between !important;
}

.st-key-canvas_main {
    padding: 1.2rem 1.4rem 2rem 1.6rem !important;
    margin: 0 !important;
    width: 100% !important;
    height: 100% !important;
    min-height: 0 !important;
    max-height: 100% !important;
    overflow-y: auto !important;
    overflow-x: hidden !important;
    scrollbar-gutter: stable;
    overscroll-behavior-y: contain;
    box-sizing: border-box !important;
}
.st-key-canvas_main > *, .st-key-canvas_sidebar > * {
    flex-shrink: 0;
}

/* Standard colors are the fallback for browsers without WebKit scrollbars. */
:is(.st-key-canvas_main, .st-key-canvas_sidebar, .toner-scroll-box, [data-testid="stMain"], .main) {
    scrollbar-color: var(--litnus-green-start) rgba(13, 122, 118, 0.08) !important;
    scrollbar-width: thin !important;
}
@supports selector(::-webkit-scrollbar) {
    /* Non-auto standard properties override gradient thumbs in Chrome/Edge. */
    :is(.st-key-canvas_main, .st-key-canvas_sidebar, .toner-scroll-box, [data-testid="stMain"], .main) {
        scrollbar-color: auto !important;
        scrollbar-width: auto !important;
    }
}
:is(.st-key-canvas_main, .st-key-canvas_sidebar, .toner-scroll-box, [data-testid="stMain"], .main)::-webkit-scrollbar {
    width: 10px !important;
    height: 10px !important;
}
:is(.st-key-canvas_main, .st-key-canvas_sidebar, .toner-scroll-box, [data-testid="stMain"], .main)::-webkit-scrollbar-track {
    background: rgba(13, 122, 118, 0.08) !important;
    border-radius: 99px !important;
    margin-block: 4px !important;
}
:is(.st-key-canvas_main, .st-key-canvas_sidebar, .toner-scroll-box, [data-testid="stMain"], .main)::-webkit-scrollbar-thumb {
    background: linear-gradient(180deg, var(--litnus-green-start), var(--litnus-green-end)) !important;
    border-radius: 99px !important;
    border: 2px solid transparent !important;
    background-clip: padding-box !important;
    min-height: 44px !important;
}
:is(.st-key-canvas_main, .st-key-canvas_sidebar, .toner-scroll-box, [data-testid="stMain"], .main)::-webkit-scrollbar-thumb:hover {
    background: linear-gradient(180deg, #085554 0%, #0d7a76 100%) !important;
    background-clip: padding-box !important;
}
:is(.st-key-canvas_main, .st-key-canvas_sidebar, .toner-scroll-box, [data-testid="stMain"], .main)::-webkit-scrollbar-button {
    display: none !important;
    width: 0 !important;
    height: 0 !important;
}
:is(.st-key-canvas_main, .st-key-canvas_sidebar, .toner-scroll-box, [data-testid="stMain"], .main)::-webkit-scrollbar-corner {
    background: transparent !important;
}

.brand-logo {
    padding: 0.1rem 0.5rem 1.5rem 0.5rem;
    line-height: 0;
    width: 100%;
    box-sizing: border-box;
}
.brand-logo img {
    display: block;
    width: 100%;
    max-width: 320px;
    height: auto;
}

.st-key-nav_menu button, .st-key-nav_admin button, .st-key-nav_session button {
    min-height: 52px !important;
    width: 100% !important;
    display: flex !important;
    justify-content: flex-start !important;
    align-items: center !important;
    text-align: left !important;
    padding: 0.55rem 1.05rem !important;
    border-radius: 16px !important;
    border: none !important;
    background: transparent !important;
    color: #0d7a76 !important;
    font-size: 0.94rem !important;
    font-weight: 600 !important;
    box-shadow: none !important;
    transition: background 0.15s ease, color 0.15s ease !important;
    margin-bottom: 0.35rem !important;
    box-sizing: border-box !important;
}

.st-key-nav_menu button > div, .st-key-nav_admin button > div, .st-key-nav_session button > div {
    display: flex !important;
    align-items: center !important;
    justify-content: flex-start !important;
    width: 100% !important;
    gap: 10px !important;
}

.st-key-nav_menu button p, .st-key-nav_admin button p, .st-key-nav_session button p {
    font-size: 0.93rem !important;
    font-weight: 600 !important;
    margin: 0 !important;
    text-align: left !important;
    display: flex !important;
    align-items: center !important;
    line-height: 1.2 !important;
    white-space: nowrap !important;
}

.st-key-nav_menu button img, .st-key-nav_admin button img, .st-key-nav_session button img {
    width: 28px !important;
    height: 28px !important;
    margin-right: 10px !important;
    vertical-align: middle !important;
    flex-shrink: 0 !important;
}

.st-key-nav_menu button:hover, .st-key-nav_admin button:hover, .st-key-nav_session button:hover {
    background: rgba(255, 255, 255, 0.55) !important;
    color: #065a57 !important;
}

.st-key-nav_menu button[kind="primary"], .st-key-nav_admin button[kind="primary"], .st-key-nav_session button[kind="primary"] {
    background: var(--litnus-green-gradient) !important;
    color: #ffffff !important;
    font-weight: 600 !important;
    box-shadow: 0 10px 22px -6px rgba(11, 110, 109, 0.42) !important;
}

.st-key-nav_menu button[kind="primary"] p, .st-key-nav_admin button[kind="primary"] p, .st-key-nav_session button[kind="primary"] p {
    color: #ffffff !important;
    font-weight: 600 !important;
}

.st-key-nav_admin {
    margin-top: 0.5rem;
    padding-top: 0.5rem;
    border-top: 1px solid rgba(13, 122, 118, 0.15);
}

/* Tombol Keluar / Ganti Sesi: Diikat dalam Flex Flow Sidebar agar Mentok Bawah & Tidak Terpotong Kanan */
.st-key-nav_session {
    margin-top: auto !important;
    padding-top: 0.85rem !important;
    border-top: 1px solid rgba(13, 122, 118, 0.16);
    width: 100% !important;
    box-sizing: border-box !important;
}
.st-key-nav_session button {
    background: rgba(255, 255, 255, 0.68) !important;
    border: 1.5px solid rgba(13, 122, 118, 0.24) !important;
    margin-bottom: 0 !important;
    width: 100% !important;
}

/* Topbar Responsif (Satu Baris Horizontal) */
.topbar-wrap {
    display: flex !important;
    flex-direction: row !important;
    justify-content: space-between !important;
    align-items: center !important;
    margin-bottom: 1.25rem !important;
    gap: 16px !important;
    width: 100% !important;
    flex-wrap: wrap;
}
.topbar-wrap > div {
    min-width: 0;
    max-width: 100%;
}
.welcome-text {
    font-size: 0.94rem;
    font-weight: 500;
    color: #0e7c77;
    margin-bottom: 0.1rem;
    overflow-wrap: anywhere;
}
.page-main-title {
    font-size: 2.1rem;
    font-weight: 700;
    color: #152223;
    letter-spacing: -0.03em;
    line-height: 1.15;
    margin: 0;
    overflow-wrap: anywhere;
}
.user-profile-bar {
    display: flex;
    align-items: center;
    gap: 14px;
    flex-wrap: wrap;
    min-width: 0;
}
.top-icon-btn {
    display: flex;
    align-items: center;
    justify-content: center;
    color: #0c7470;
    opacity: 0.9;
}
.user-chip {
    display: flex;
    align-items: center;
    gap: 10px;
    background: rgba(255, 255, 255, 0.55);
    padding: 4px 12px 4px 5px;
    border-radius: 99px;
    border: 1px solid rgba(255, 255, 255, 0.85);
    min-width: 0;
    max-width: 100%;
    box-sizing: border-box;
}
.user-avatar {
    width: 34px;
    height: 34px;
    flex-shrink: 0;
    border-radius: 50%;
    background: linear-gradient(135deg, #0b6e6d, #199c96);
    color: #ffffff;
    font-weight: 600;
    font-size: 0.85rem;
    display: flex;
    align-items: center;
    justify-content: center;
    border: 2px solid #ffffff;
    box-shadow: 0 3px 8px rgba(0, 0, 0, 0.08);
}
.user-name {
    font-size: 0.85rem;
    font-weight: 600;
    color: #162a2b;
    min-width: 0;
    overflow-wrap: anywhere;
}

/* Glass Containers & Input Styles */
.st-key-card_naskah,
.st-key-card_spek,
.st-key-card_total,
.st-key-card_admin_login,
.st-key-card_admin_info,
.st-key-card_admin_panel,
.st-key-card_admin_tiers,
.st-key-card_admin_hpp,
.st-key-card_hpp,
.st-key-card_admin_save,
.st-key-card_session_google,
.st-key-card_session_guest {
    background: rgba(238, 247, 245, 0.72) !important;
    border: 1.5px solid rgba(255, 255, 255, 0.82) !important;
    border-radius: 24px !important;
    padding: 1.35rem 1.6rem !important;
    box-shadow: 0 12px 26px -8px rgba(17, 60, 58, 0.06) !important;
    margin-bottom: 1.15rem !important;
    min-width: 0 !important;
    max-width: 100% !important;
    box-sizing: border-box !important;
    container-type: inline-size;
}

.card-header-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 0.85rem;
    flex-wrap: wrap;
    gap: 0.4rem 0.75rem;
}
.card-header-row > * {
    min-width: 0;
    overflow-wrap: anywhere;
}
.card-title {
    font-size: 1.05rem;
    font-weight: 600;
    color: #182b2c;
    margin: 0;
}
.card-action-link {
    font-size: 0.8rem;
    font-weight: 600;
    color: #0e7c77;
}

div[data-baseweb="input"], div[data-baseweb="select"] > div, div[data-baseweb="textarea"] {
    background-color: rgba(255, 255, 255, 0.84) !important;
    border: 1px solid rgba(255, 255, 255, 0.95) !important;
    border-radius: 14px !important;
}
div[data-baseweb="input"]:focus-within, div[data-baseweb="select"] > div:focus-within {
    border-color: #0e7c77 !important;
    background-color: #ffffff !important;
}
[data-testid="stFileUploaderDropzone"] {
    background-color: rgba(255, 255, 255, 0.68) !important;
    border: 1.5px dashed rgba(14, 124, 119, 0.38) !important;
    border-radius: 16px !important;
}

.st-key-accent_title div[data-baseweb="input"] {
    background: linear-gradient(95deg, rgba(13, 122, 118, 0.12) 0%, rgba(23, 141, 137, 0.08) 100%) !important;
    border: 2px solid #0d7a76 !important;
    border-radius: 14px !important;
    box-shadow: 0 4px 12px rgba(13, 122, 118, 0.10) !important;
}
.st-key-accent_title input {
    color: #084c49 !important;
    font-weight: 700 !important;
}
.st-key-accent_title label p {
    color: #0d7a76 !important;
    font-weight: 700 !important;
}

/* Kolom Jumlah Cetak (Eksemplar): Hijau Gradasi Persis Side Menu */
.st-key-accent_qty label p {
    color: #0b6e6d !important;
    font-weight: 700 !important;
}
.st-key-accent_qty [data-testid="stNumberInputContainer"],
.st-key-accent_qty div[data-baseweb="input"],
.st-key-accent_qty div[data-baseweb="base-input"] {
    background: linear-gradient(95deg, #0b6e6d 0%, #178d89 100%) !important;
    border: none !important;
    border-radius: 14px !important;
    box-shadow: 0 8px 18px -5px rgba(11, 110, 109, 0.42) !important;
}
.st-key-accent_qty input {
    background: transparent !important;
    color: #ffffff !important;
    font-weight: 700 !important;
    font-size: 1rem !important;
    -webkit-text-fill-color: #ffffff !important;
    caret-color: #ffffff !important;
}
.st-key-accent_qty button {
    background: rgba(255, 255, 255, 0.16) !important;
    color: #ffffff !important;
    border: none !important;
}
.st-key-accent_qty button:hover {
    background: rgba(255, 255, 255, 0.28) !important;
    color: #ffffff !important;
}
.st-key-accent_qty button svg {
    fill: #ffffff !important;
    stroke: #ffffff !important;
}

.coverage-item {line-height:2;}
.coverage-high {background:#fff0c2;color:#713d00;border:1px solid #d2952a;border-radius:6px;padding:3px 6px;font-weight:600;box-decoration-break:clone;-webkit-box-decoration-break:clone;}
.toner-scroll-box {
    max-height: 220px;
    overflow-y: auto;
    background: rgba(255, 255, 255, 0.78);
    border: 1px solid rgba(13, 122, 118, 0.22);
    border-radius: 12px;
    padding: 0.7rem 0.9rem;
    font-size: 0.78rem;
    line-height: 1.7;
    color: #1c3d3b;
    margin-top: 0.4rem;
}
.stat-grid-4 {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 190px), 1fr));
    gap: 14px;
    margin-bottom: 1.15rem;
    width: 100%;
    min-width: 0;
    max-width: 100%;
    box-sizing: border-box;
}
.stat-glass-box {
    background: rgba(238, 247, 245, 0.72);
    border: 1.5px solid rgba(255, 255, 255, 0.82);
    border-radius: 22px;
    padding: 1.05rem 1.15rem;
    display: flex;
    align-items: center;
    gap: 14px;
    box-shadow: 0 10px 22px -6px rgba(17, 60, 58, 0.06);
    min-width: 0;
    max-width: 100%;
    box-sizing: border-box;
}
.stat-badge {
    width: 46px;
    height: 46px;
    border-radius: 14px;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
}
.stat-badge.purple { background: linear-gradient(135deg, #b597f6, #9b7af0); box-shadow: 0 6px 14px rgba(155, 122, 240, 0.28); }
.stat-badge.pink   { background: linear-gradient(135deg, #f982b6, #ec5f9b); box-shadow: 0 6px 14px rgba(236, 95, 155, 0.28); }
.stat-badge.orange { background: linear-gradient(135deg, #fcc176, #f5a34c); box-shadow: 0 6px 14px rgba(245, 163, 76, 0.28); }
.stat-badge.teal   { background: linear-gradient(135deg, #62a5a9, #3b8286); box-shadow: 0 6px 14px rgba(59, 130, 134, 0.28); }

.stat-meta {
    display: flex;
    flex-direction: column;
    min-width: 0;
    flex: 1 1 0;
}
.stat-meta-label {
    font-size: 0.68rem;
    font-weight: 600;
    color: #526c6d;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    margin-bottom: 2px;
    overflow-wrap: anywhere;
}
.stat-meta-val {
    font-size: 1.35rem;
    font-weight: 700;
    color: #162627;
    line-height: 1.15;
    white-space: normal;
    overflow-wrap: anywhere;
    font-variant-numeric: tabular-nums;
}

.page-stats-grid {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    text-align: center;
    gap: 8px 4px;
}
.page-stats-grid > div {
    min-width: 0;
    overflow-wrap: anywhere;
}
@container (max-width: 320px) {
    .page-stats-grid {
        grid-template-columns: repeat(3, minmax(0, 1fr));
    }
}

.stat-bar-track {
    width: 100%;
    height: 8px;
    background: rgba(255, 255, 255, 0.88);
    border-radius: 99px;
    overflow: hidden;
    display: flex;
    margin: 0.45rem 0 0.9rem 0;
}
.stat-bar-fill-teal {
    background: #0d7a76;
    height: 100%;
}
.stat-bar-fill-pink {
    background: #f2748c;
    height: 100%;
}


.stDownloadButton button, .stButton button {
    border-radius: 14px !important;
    font-weight: 600 !important;
    min-height: 44px !important;
}
.stDownloadButton button {
    background: rgba(255, 255, 255, 0.85) !important;
    border: 1px solid rgba(13, 122, 118, 0.22) !important;
    color: #0b625f !important;
}
.stDownloadButton button:hover {
    background: #ffffff !important;
    border-color: #0b625f !important;
}

.st-key-dl_pdf_color .stDownloadButton button {
    background: linear-gradient(135deg, #ff5e62 0%, #ff9966 32%, #f953c6 68%, #00d2ff 100%) !important;
    color: #ffffff !important;
    border: none !important;
    box-shadow: 0 8px 18px -4px rgba(249, 83, 198, 0.38) !important;
}
.st-key-dl_pdf_color .stDownloadButton button p {
    color: #ffffff !important;
    font-weight: 700 !important;
}
.st-key-dl_pdf_color .stDownloadButton button:hover {
    filter: brightness(1.06) !important;
    color: #ffffff !important;
}

.st-key-dl_pdf_bw .stDownloadButton button {
    background: linear-gradient(135deg, #1f2424 0%, #3d4647 52%, #687375 100%) !important;
    color: #ffffff !important;
    border: none !important;
    box-shadow: 0 8px 18px -4px rgba(31, 36, 36, 0.34) !important;
}
.st-key-dl_pdf_bw .stDownloadButton button p {
    color: #ffffff !important;
    font-weight: 700 !important;
}
.st-key-dl_pdf_bw .stDownloadButton button:hover {
    filter: brightness(1.08) !important;
    color: #ffffff !important;
}

@media (min-width: 901px) and (max-width: 1200px) {
    .st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_sidebar) {
        flex-basis: 250px !important;
        width: 250px !important;
    }
    .st-key-canvas_sidebar {
        padding: 1.5rem 1rem !important;
    }
    .st-key-canvas_main {
        padding-inline: 1.1rem !important;
    }
    .st-key-canvas_main > [data-testid="stHorizontalBlock"],
    .st-key-canvas_main > div > [data-testid="stHorizontalBlock"],
    .st-key-canvas_main > div > [data-testid="stVerticalBlock"] > [data-testid="stHorizontalBlock"] {
        flex-wrap: wrap !important;
    }
    .st-key-canvas_main > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
    .st-key-canvas_main > div > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
    .st-key-canvas_main > div > [data-testid="stVerticalBlock"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        flex: 1 1 100% !important;
        width: 100% !important;
    }
    .stat-grid-4 {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }
}

@media (max-width: 900px) {
    /* Mobile uses document scrolling; release every desktop viewport lock. */
    html {
        height: auto !important;
        overflow-x: clip !important;
        overflow-y: auto !important;
    }
    body, #root {
        height: auto !important;
        min-height: 100% !important;
        overflow: visible !important;
    }
    .stApp, [data-testid="stAppViewContainer"] {
        position: relative !important;
        inset: auto !important;
        height: auto !important;
        min-height: 100vh !important;
        min-height: 100dvh !important;
        max-height: none !important;
        overflow: visible !important;
    }
    [data-testid="stMain"], .main {
        height: auto !important;
        max-height: none !important;
        overflow: visible !important;
        flex: none !important;
    }
    .block-container {
        height: auto !important;
        max-height: none !important;
        flex-shrink: 0 !important;
        width: 96vw !important;
        margin: 0.5rem auto !important;
        border-radius: 22px !important;
        overflow: hidden !important;
    }
    .block-container > [data-testid="stVerticalBlock"],
    .block-container > [data-testid="stVerticalBlockBorderWrapper"],
    .block-container > [data-testid="stVerticalBlockBorderWrapper"] > div,
    .block-container > [data-testid="stVerticalBlockBorderWrapper"] > div > [data-testid="stVerticalBlock"],
    .block-container [data-testid="stLayoutWrapper"]:has(.st-key-canvas_shell),
    .st-key-canvas_shell [data-testid="stLayoutWrapper"]:has(.st-key-canvas_sidebar),
    .st-key-canvas_shell [data-testid="stLayoutWrapper"]:has(.st-key-canvas_main),
    .st-key-canvas_shell,
    .st-key-canvas_shell > div,
    .st-key-canvas_shell > div > [data-testid="stVerticalBlock"],
    .st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_sidebar),
    .st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_main),
    .st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_sidebar) > div,
    .st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_main) > div,
    .st-key-canvas_shell [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-canvas_sidebar) {
        height: auto !important;
    }
    .block-container [data-testid="stLayoutWrapper"]:has(.st-key-canvas_shell),
    .st-key-canvas_shell [data-testid="stLayoutWrapper"]:has(.st-key-canvas_sidebar),
    .st-key-canvas_shell [data-testid="stLayoutWrapper"]:has(.st-key-canvas_main) {
        flex: 1 1 auto !important;
    }
    .st-key-canvas_shell [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-canvas_sidebar) {
        flex-direction: column !important;
    }
    .st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_sidebar),
    .st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_main) {
        flex: 1 1 auto !important;
        width: 100% !important;
        padding: 0 !important;
    }
    .st-key-canvas_main [data-testid="stHorizontalBlock"] {
        flex-wrap: wrap !important;
    }
    .st-key-canvas_main [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        flex: 1 1 100% !important;
        width: 100% !important;
    }
    .st-key-canvas_sidebar {
        height: auto !important;
        border-right: none;
        border-bottom: 1px solid rgba(255, 255, 255, 0.5);
        padding: 1.2rem !important;
        overflow: visible !important;
    }
    .st-key-canvas_sidebar[data-testid="stVerticalBlockBorderWrapper"] > div,
    .st-key-canvas_sidebar[data-testid="stVerticalBlockBorderWrapper"] > div > [data-testid="stVerticalBlock"] {
        height: auto !important;
        gap: 1rem !important;
    }
    .st-key-canvas_main {
        height: auto !important;
        max-height: none !important;
        margin: 0 !important;
        padding: 1.2rem !important;
        overflow: visible !important;
        scrollbar-gutter: auto;
        overscroll-behavior-y: auto;
    }
    .stat-grid-4 {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .page-main-title {
        font-size: clamp(1.5rem, 5vw, 2.1rem) !important;
    }
}

@media (max-width: 540px) {
    .st-key-canvas_sidebar, .st-key-canvas_main {
        padding: 1rem !important;
    }
    .st-key-canvas_main [class*="st-key-card_"] {
        padding: 1rem !important;
    }
    .stat-grid-4 {
        grid-template-columns: minmax(0, 1fr);
        gap: 10px;
    }
    .stat-glass-box {
        padding: 1rem;
        gap: 12px;
    }
    .page-stats-grid {
        grid-template-columns: repeat(3, minmax(0, 1fr));
    }
    .topbar-wrap {
        align-items: flex-start !important;
    }
    .st-key-canvas_main [data-testid="stNumberInputContainer"] {
        min-height: 44px;
    }
}

@media (prefers-reduced-motion: reduce) {
    .st-key-canvas_shell * {
        scroll-behavior: auto !important;
        transition: none !important;
    }
}

/* Quote and session action form a single footer in the fixed desktop sidebar. */
iframe[title="pdf_reader.litnus_pdf_reader"] {border:0!important;border-radius:16px!important;clip-path:inset(0 round 16px);background:#f4faf8!important;color-scheme:light;display:block;}
.st-key-nav_quote { width: 100%; margin-bottom: 0.65rem; }
.st-key-nav_quote iframe { display: block; width: 100% !important; border: 0; }
.st-key-nav_session { gap: 0.6rem !important; }
.st-key-calculation_results { width: 100%; min-width: 0; }
.st-key-calculation_results .stat-grid-4 {
    grid-template-columns: repeat(4, minmax(0, 1fr));
}
.st-key-card_documents { background: rgba(248, 253, 251, 0.94) !important; }
@media (max-width: 1200px) {
    .st-key-calculation_results .stat-grid-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 900px) {
    .st-key-card_documents [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; }
    .st-key-card_documents [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        flex: 1 1 100% !important; width: 100% !important;
    }
    .st-key-nav_quote { max-width: 420px; margin: 0 auto 0.65rem; }
}
@media (max-width: 540px) {
    .st-key-calculation_results .stat-grid-4 { grid-template-columns: minmax(0, 1fr); }
}
/* Result tabs: large primary navigation, smaller document sub-tabs. */
.results-title{font-size:1.14rem!important;font-weight:700!important;color:#164b47!important;margin:1rem 0 .15rem!important;padding:0!important;}
[data-testid="stTabs"] [role="tablist"]{
 display:flex!important;gap:6px!important;width:100%!important;padding:6px!important;
 background:#e2efec!important;border:1px solid #b5d4ce!important;border-radius:16px!important;
 box-shadow:inset 0 1px 0 #ffffffb3;overflow:visible!important;
}
[data-testid="stTabs"] [role="tab"]{
 flex:1 1 0!important;min-width:0!important;min-height:50px!important;height:auto!important;
 justify-content:center!important;align-items:center!important;gap:8px!important;padding:10px 12px!important;
 border:1px solid transparent!important;border-radius:11px!important;
 background:transparent!important;color:#315e58!important;white-space:normal!important;
 transition:background .15s ease,box-shadow .15s ease;
}
[data-testid="stTabs"] [role="tab"] p{
 font-size:.85rem!important;font-weight:600!important;line-height:1.4!important;text-align:center!important;
 color:inherit!important;white-space:normal!important;margin:0!important;
}
[data-testid="stTabs"] [role="tab"]:hover:not([aria-selected="true"]){background:#f7fcfa!important;border-color:#a5c9c1!important;}
[data-testid="stTabs"] [role="tab"][aria-selected="true"]{
 background:var(--litnus-green-gradient)!important;color:#fff!important;border-color:#0b7671!important;
 box-shadow:0 4px 10px #0b6e6d26,inset 0 1px 0 #ffffff24!important;
}
[data-testid="stTabs"] [role="tab"]:focus-visible{outline:3px solid #368e83!important;outline-offset:3px!important;}
[data-testid="stTabs"] .react-aria-SelectionIndicator,
[data-testid="stTabs"] [role="tablist"]::after,
[data-testid="stTabs"] [data-baseweb="tab-highlight"],
[data-testid="stTabs"] [data-baseweb="tab-border"]{display:none!important;}
.st-key-result_navigation [role="tablist"]:not([role="tabpanel"] [role="tablist"]){gap:8px!important;padding:8px!important;border-radius:19px!important;}
.st-key-result_navigation [role="tab"]:not([role="tabpanel"] [role="tab"]){min-height:64px!important;border-radius:13px!important;background:#f5faf8!important;border-color:#c6ddd7!important;}
.st-key-result_navigation [role="tab"]:not([role="tabpanel"] [role="tab"])[aria-selected="true"]{background:var(--litnus-green-gradient)!important;border-color:#0b7671!important;}
.st-key-result_navigation [role="tab"]:not([role="tabpanel"] [role="tab"]) p{font-size:.95rem!important;font-weight:700!important;}
.st-key-result_navigation [role="tab"]:not([role="tabpanel"] [role="tab"])::before{
 content:"";width:22px;height:22px;flex:0 0 22px;background:currentColor;
 mask:var(--tab-icon) center/contain no-repeat;-webkit-mask:var(--tab-icon) center/contain no-repeat;
}
.st-key-result_navigation [role="tab"]:nth-of-type(1){--tab-icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M4 4v16h16M8 15v-4m5 4V7m5 8v-6'/%3E%3C/svg%3E");}
.st-key-result_navigation [role="tab"]:nth-of-type(2){--tab-icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M12 5v15M3 4h5a4 4 0 014 2 4 4 0 014-2h5v15h-5a4 4 0 00-4 2 4 4 0 00-4-2H3z'/%3E%3C/svg%3E");}
.st-key-result_navigation [role="tab"]:nth-of-type(3){--tab-icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M5 3h14v18l-3-2-4 2-4-2-3 2zM9 8h6M9 12h6'/%3E%3C/svg%3E");}
/* Streamlit selectbox/multiselect: both current React Aria and older Base Web. */
:is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) [role="group"],
:is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) [data-baseweb="select"]>div{
 background:#f5fbf9!important;border:1px solid #a9cbc3!important;border-radius:12px!important;
 min-height:44px!important;box-shadow:inset 0 1px 0 #fff!important;color:#174d46!important;
}
:is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) [role="group"]:hover,
:is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) [data-baseweb="select"]>div:hover{border-color:#438e80!important;}
:is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) [role="group"]:focus-within,
:is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) [data-baseweb="select"]>div:focus-within{border-color:#0b7b73!important;box-shadow:0 0 0 3px #0b7b731c!important;background:#fff!important;}
:is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) input{color:#174d46!important;background:transparent!important;caret-color:#087e77!important;}
:is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) button{background:transparent!important;color:#08776d!important;border:0!important;border-radius:10px!important;}
:is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) button svg{color:#08776d!important;}
:is([data-testid="stSelectbox"],[data-testid="stMultiSelect"]) [role="group"]:has(input:disabled){background:#e6eeeb!important;opacity:.65;}
/* Options are rendered in a portal outside the app's scrolling canvas. */
:is([data-testid="stSelectboxVirtualDropdown"],[data-testid="stSelectboxDropdown"],[data-testid="stMultiSelectDropdown"],[data-testid="stMultiSelectVirtualDropdown"]),
[data-baseweb="popover"]:has([role="listbox"]){
 background:#f8fcfa!important;color:#174d46!important;border:1px solid #a8cdc3!important;
 border-radius:14px!important;box-shadow:0 12px 32px #164c4230!important;overflow:hidden!important;color-scheme:light;
}
[role="listbox"]{background:#f8fcfa!important;color:#174d46!important;border-radius:12px!important;scrollbar-color:#579b8d #e7f1ed;}
[role="listbox"] [role="option"]{color:#174d46!important;background:transparent!important;border-radius:7px!important;}
[role="listbox"] [role="option"]:is(:hover,[data-focused="true"],[data-highlighted="true"]){background:#dcefe8!important;color:#0b584f!important;}
[role="listbox"] [role="option"][aria-selected="true"]{background:#087e77!important;color:#fff!important;}
[role="listbox"] [role="option"] :is([data-item-hl],span,p){color:inherit!important;}
@media(max-width:640px){
 [data-testid="stTabs"] [role="tablist"]{gap:4px!important;padding:5px!important;}
 [data-testid="stTabs"] [role="tab"]{padding:9px 5px!important;min-height:58px!important;}
 [data-testid="stTabs"] [role="tab"] p{font-size:.74rem!important;}
 .st-key-result_navigation [role="tablist"]:not([role="tabpanel"] [role="tablist"]){gap:4px!important;padding:5px!important;}
 .st-key-result_navigation [role="tab"]:not([role="tabpanel"] [role="tab"]){flex-direction:column!important;gap:6px!important;min-height:88px!important;padding:10px 5px!important;}
 .st-key-result_navigation [role="tab"]:not([role="tabpanel"] [role="tab"]) p{font-size:.78rem!important;}
}
@media(prefers-reduced-motion:reduce){[data-testid="stTabs"] [role="tab"]{transition:none!important;}}
@media(max-width:360px){
 .st-key-result_navigation [role="tab"]:not([role="tabpanel"] [role="tab"]) p{font-size:.7rem!important;overflow-wrap:normal!important;word-break:normal!important;}
}

/* Route comparison cards. */
[class*="st-key-route_card_"]{padding:18px!important;border:1px solid #b8d4ce!important;border-radius:17px!important;background:#f7fcfa!important;}
[class*="st-key-route_card_"]:has(.route-badge.active){border:2px solid #0b8076!important;background:#eef9f5!important;}
.route-badge{font-size:.73rem;font-weight:600;color:#58726c;min-height:22px;}
.route-badge.active{color:#08796f;}
.route-title{font-size:1.15rem!important;color:#184f47!important;margin:0!important;padding:.1rem 0!important;}
.route-price{font-size:1.8rem;font-weight:750;color:#087e75;white-space:nowrap;}
.route-price small{font-size:.8rem;font-weight:500;margin-left:4px;}
.route-coverage{font-size:.82rem;line-height:1.65;color:#647b77;min-height:2.75rem;}
[class*="st-key-route_card_"] [data-testid="stButton"] button{min-height:46px!important;}
@media(max-width:1200px){.route-price{font-size:1.5rem;}.route-title{font-size:1rem!important;}}

/* Reserve one visible reading area while iframe panels negotiate their height. */
.st-key-result_navigation [role="tabpanel"]{
 min-height:calc(var(--canvas-height) - 2 * var(--canvas-inset) - 4rem)!important;
}
.st-key-canvas_main{overflow-anchor:none!important;}
@media(max-width:900px){
 .st-key-result_navigation [role="tabpanel"]{min-height:calc(100dvh - 5rem)!important;}
 [data-testid="stMain"],.main{overflow-anchor:none!important;}
}

</style>''', unsafe_allow_html=True)


# ==========================================
# STATE & HELPER FUNCTIONS
# ==========================================
st.markdown(PREFLIGHT_CSS, unsafe_allow_html=True)
def go_to(page):
    st.session_state['workspace'] = page


def draft_widget(widget, field, label, *args, **kwargs):
    stored = f'draft:{method}:{field}'
    key = f'widget:{stored}'
    options = kwargs.get('options')
    if options is not None and (key in st.session_state and st.session_state[key] not in options):
        st.session_state.pop(key, None)
    if options is not None and (stored in st.session_state and st.session_state[stored] not in options):
        st.session_state.pop(stored, None)
    if key not in st.session_state and stored in st.session_state:
        st.session_state[key] = st.session_state[stored]
        kwargs.pop('value', None)
        kwargs.pop('index', None)
    value = widget(label, *args, key=key, **kwargs)
    st.session_state[stored] = value
    return value


def choose_pdf_route(route):
    st.session_state['pdf_selected_route'] = route


def reset_prelim_and_selection(method_name):
    for m in {method_name, 'Pilih halaman manual', 'Analisis warna otomatis'}:
        st.session_state[f'draft:{m}:roman'] = 0
        st.session_state[f'widget:draft:{m}:roman'] = 0
        st.session_state[f'draft:{m}:selection'] = ''
        st.session_state[f'widget:draft:{m}:selection'] = ''
    st.session_state.pop('pdf_comparison_analysis', None)
    st.session_state.pop('pdf_selected_route', None)
    st.session_state.pop('print_job', None)
    st.session_state.pop('analysis', None)
    st.session_state.pop('fc_toner_analysis', None)


def remember_pdf(upload_key, pdf_key, method_name):
    upload = st.session_state.get(upload_key)
    reset_prelim_and_selection(method_name)
    st.session_state.pop(f'pdf-size-default:{method_name}', None)
    st.session_state[f'draft:{method_name}:paid'] = 0
    st.session_state[f'widget:draft:{method_name}:paid'] = 0
    if upload is not None:
        st.session_state[pdf_key] = (upload.name, upload.getvalue())
        clean_title = os.path.splitext(upload.name)[0].replace('_', ' ').strip()
        if clean_title:
            stored_title = f'draft:{method_name}:title'
            widget_title = f'widget:{stored_title}'
            st.session_state[stored_title] = clean_title
            st.session_state[widget_title] = clean_title
    else:
        st.session_state.pop(pdf_key, None)


def remove_pdf(upload_key, pdf_key, method_name):
    st.session_state.pop(pdf_key, None)
    st.session_state.pop(f'pdf-size-default:{method_name}', None)
    st.session_state.pop(upload_key, None)
    st.session_state[f'draft:{method_name}:paid'] = 0
    st.session_state[f'widget:draft:{method_name}:paid'] = 0
    reset_prelim_and_selection(method_name)
    stored_title = f'draft:{method_name}:title'
    widget_title = f'widget:{stored_title}'
    st.session_state[stored_title] = 'Karya Terhebat'
    st.session_state[widget_title] = 'Karya Terhebat'


try:
    secrets = st.secrets.to_dict()
except FileNotFoundError:
    secrets = {}

configured = 'database' in secrets
version = 0
config = copy.deepcopy(DEFAULT)
if configured:
    try:
        setup()
        version, config = read()
    except Exception:
        st.error('Penyimpanan harga belum dapat diakses. Periksa koneksi database sebelum melanjutkan.')
        st.stop()

logged_in = st.user.get('is_logged_in', False)
admin = bool(identity(secrets, admin_only=True))
operations_allowed = bool(operations_actor(secrets))
if hpp_unlocked(secrets):
    monitor_hpp_access(secrets)
if not admin and finance_unlocked(secrets):
    monitor_finance(secrets)

if 'anon_name' not in st.session_state:
    st.session_state['anon_name'] = 'Tamu Studio'

screen = st.session_state.setdefault('workspace', 'Deteksi Warna PDF')
if screen == 'Pilah Halaman PDF':
    screen = 'Deteksi Warna PDF'
    st.session_state['workspace'] = screen
    # Carry the active PDF and draft into the unified workspace once.
    for key, value in list(st.session_state.items()):
        if key.startswith(('draft:Pilih halaman manual:', 'pdf:Pilih halaman manual')):
            destination = key.replace('Pilih halaman manual', 'Analisis warna otomatis', 1)
            if destination not in st.session_state:
                st.session_state[destination] = value
    st.session_state['draft:Analisis warna otomatis:print_choice'] = PRINT_CHOICES[2]
    st.session_state['draft:Analisis warna otomatis:split_method'] = SPLIT_CHOICES[1]
if (not logged_in and screen in ('Admin Tarif', 'Riwayat Penawaran')) or (screen == 'Operasional' and not operations_allowed):
    screen = 'Deteksi Warna PDF'
    st.session_state['workspace'] = screen

if logged_in:
    raw_name = st.user.get('name') or st.user.get('email', 'User').split('@')[0]
    user_full_name = raw_name.strip()
else:
    user_full_name = st.session_state.get('anon_name', 'Tamu Studio').strip() or 'Tamu Studio'

initials = ''.join([part[0] for part in user_full_name.split()[:2]]).upper() or 'TS'

# ==========================================
# STRUKTUR FLOATING CANVAS: SIDEBAR (DIAM) + MAIN (SCROLLABLE)
# ==========================================
st.markdown("""
<style>
.st-key-mobile_nav, .mobile-total {display:none!important}
.st-key-operations_hub [role="radiogroup"]{flex-wrap:wrap!important;gap:8px!important}
.st-key-operations_hub [data-testid="stForm"]{border-color:#b9d7d2;border-radius:12px}
.st-key-operations_hub [data-testid="stMetric"]{background:rgba(255,255,255,.45);border:1px solid rgba(255,255,255,.7);border-radius:12px;padding:12px;min-width:0}
.st-key-operations_hub [data-testid="stMetricValue"]{font-size:clamp(1.15rem,2vw,1.8rem);white-space:normal;overflow-wrap:anywhere}
@media(max-width:900px){.st-key-operations_hub [role="radiogroup"] label{min-height:44px;padding:6px!important}.st-key-operations_hub [data-testid="stMetric"]{padding:8px}.st-key-operations_hub [data-testid="stMetricValue"]{font-size:1.1rem!important}}
@media(max-width:900px){
 .st-key-canvas_shell [data-testid="stColumn"]:has(.st-key-canvas_sidebar){display:none!important}
 .st-key-mobile_nav{display:block!important;position:fixed!important;bottom:0;left:0;right:0;z-index:9999;
  background:#eef8f6;border-top:1px solid #bddbd5;padding:8px 6px calc(8px + env(safe-area-inset-bottom));box-shadow:0 -4px 18px #123d3919}
 .st-key-mobile_nav [data-testid="stHorizontalBlock"]{gap:4px!important;flex-wrap:nowrap!important}
 .st-key-mobile_nav [data-testid="stColumn"]{flex:1 1 0!important;min-width:0!important;width:auto!important}
 .st-key-mobile_nav button{min-height:44px!important;padding:4px!important;font-size:0.73rem!important;line-height:1.1!important;white-space:normal!important}
 .st-key-mobile_nav button p{font-size:.73rem!important}
 .block-container{margin-bottom:150px!important}
 .st-key-canvas_main{padding:.75rem!important}
 .st-key-canvas_main button{min-height:44px}
 .st-key-canvas_main [data-testid="stHorizontalBlock"]{gap:.5rem!important}
 .mobile-total{display:flex!important;align-items:center;justify-content:space-between;position:fixed;bottom:calc(66px + env(safe-area-inset-bottom));left:8px;right:8px;z-index:999;
  color:#fff;background:#086c66;border-radius:14px;padding:10px 14px;box-shadow:0 4px 15px #0c4f4a33;gap:12px;font-size:.85rem}
 .mobile-total b{font-size:1.2rem}
 .st-key-nav_quote,.top-icon-btn{display:none!important}
}
</style>""", unsafe_allow_html=True)
if screen == 'Operasional':
    st.markdown('<style>'+ (Path(__file__).resolve().parent/'operations_theme.css').read_text(encoding='utf-8') +'</style>',unsafe_allow_html=True)
with st.container(key='mobile_nav'):
    mobile_pages = [('Deteksi Warna PDF','PDF'), ('Kalkulator Cepat','Estimasi')]
    if logged_in:
        mobile_pages.append(('Riwayat Penawaran','Riwayat'))
    if operations_allowed:
        mobile_pages.append(('Operasional','Operasi'))
    if admin:
        mobile_pages.append(('Admin Tarif','Admin'))
    mobile_pages.append(('Ganti Sesi','Akun'))
    for col, (page, label) in zip(st.columns(len(mobile_pages), gap='small'), mobile_pages):
        col.button(label, key=f'mobile:{page}', type='primary' if screen == page else 'secondary',
                   use_container_width=True, on_click=go_to, args=(page,))
with st.container(key='canvas_shell'):
    col_nav, col_main = st.columns([0.24, 0.76], gap='small')

with col_nav:
    with st.container(key='canvas_sidebar'):
        with st.container():
            wordmark_data = base64.b64encode((BRAND_ASSETS / 'wordmark.png').read_bytes()).decode('ascii')
            st.markdown(
                f'<div class="brand-logo"><img src="data:image/png;base64,{wordmark_data}" '
                f'alt="Litnus PrintLab" width="2044" height="257"></div>',
                unsafe_allow_html=True,
            )

            nav_menu = st.container(key='nav_menu')
            nav_admin = st.container(key='nav_admin') if logged_in else None

            for page, (method_name, path) in MENU.items():
                if page == 'Admin Tarif' and not admin:
                    continue
                active = screen == page
                icon_color = '#ffffff' if active else '#0d7a76'
                icon_uri = icon_data_uri(path, icon_color, 30)
                target_container = nav_menu if method_name else nav_admin
                with target_container:
                    st.button(
                        f'![](data:image/svg+xml,{icon_uri}) {MENU_LABELS.get(page, page)} ⓘ',
                        help=MENU_HELP[page],
                        key=f'btn_{page}',
                        type='primary' if active else 'secondary',
                        on_click=go_to,
                        args=(page,),
                        use_container_width=True,
                    )

            if operations_allowed:
                nav_menu.button('Operasional',key='btn_operations',on_click=go_to,args=('Operasional',),type='primary' if screen=='Operasional' else 'secondary',use_container_width=True)

        with st.container(key='nav_session'):
            if screen != 'Operasional':
                with st.container(key='nav_quote'):
                    render_quote_card(screen, compact=True)
            if logged_in:
                st.button('Riwayat penawaran', key='btn_history', on_click=go_to, args=('Riwayat Penawaran',), use_container_width=True)
            sess_active = screen == 'Ganti Sesi'
            sess_icon_color = '#ffffff' if sess_active else '#0d7a76'
            sess_svg_path = '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>'
            sess_uri = icon_data_uri(sess_svg_path, sess_icon_color, 30)
            st.button(
                f'![](data:image/svg+xml,{sess_uri}) Keluar / Ganti Sesi',
                key='btn_switch_session',
                type='primary' if sess_active else 'secondary',
                on_click=go_to,
                args=('Ganti Sesi',),
                use_container_width=True,
            )

with col_main:
    with st.container(key='canvas_main'):
        search_svg = icon_svg('<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>', '#0d7a76', 20)
        bell_svg = icon_svg('<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>', '#0d7a76', 20)

        if screen == 'Operasional':
            st.markdown(
                f'<div class="ops-topbar"><div><div class="ops-mobile-brand">Litnus PrintLab</div>'
                f'<div class="ops-workspace-label">Operasional</div></div>'
                f'<div class="user-chip"><div class="user-avatar">{html.escape(initials)}</div>'
                f'<span class="user-name">{html.escape(user_full_name)}</span></div></div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f'<div class="topbar-wrap">'
                f'<div>'
                f'<div class="welcome-text">Welcome back, {html.escape(user_full_name)} 👋</div>'
                f'<div class="page-title-line"><h1 class="page-main-title">{MENU_LABELS.get(screen, screen)}</h1>{info_html(screen)}</div>'
                f'</div>'
                f'<div class="user-profile-bar">'
                f'<div class="user-chip">'
                f'<div class="user-avatar">{html.escape(initials)}</div>'
                f'<span class="user-name">{html.escape(user_full_name)}</span>'
                f'</div>'
                f'</div>'
                f'</div>',
                unsafe_allow_html=True,
            )

        # ==========================================
        # HALAMAN 0: KELUAR / GANTI SESI
        # ==========================================
        if screen == 'Ganti Sesi':
            col_sess_left, col_sess_right = st.columns(2, gap='medium')
            with col_sess_left:
                with st.container(key='card_session_google'):
                    lock_svg = icon_svg(MENU['Admin Tarif'][1], '#0d7a76', 36)
                    st.markdown(
                        f'<div class="card-header-row">'
                        f'<h3 class="card-title">Akun Google (Admin / Terdaftar)</h3>'
                        f'<span class="card-action-link">Google OAuth 2.0</span>'
                        f'</div>'
                        f'<div style="text-align: center; padding: 1.1rem 0.5rem 1rem 0.5rem;">'
                        f'<div style="display: inline-flex; padding: 14px; border-radius: 18px; background: rgba(13, 122, 118, 0.12); margin-bottom: 0.85rem;">'
                        f'{lock_svg}'
                        f'</div>'
                        f'<h3 style="margin: 0 0 0.4rem 0; font-weight: 700; color: #152627;">Sesi Akun Google</h3>'
                        f'<p style="margin: 0; font-size: 0.88rem; color: #4e6d6c;">'
                        f'Masuk menggunakan akun Google untuk membuka menu Admin Tarif dan sinkronisasi database.'
                        f'</p>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                    if logged_in:
                        st.success(f'Saat ini masuk sebagai **{user_full_name}**.')
                        if st.button('Keluar dari Akun Google', key='btn_do_google_logout', type='primary', use_container_width=True):
                            lock_hpp(secrets, 'logout')
                            lock_finance()
                            st.logout()
                    elif 'auth' in secrets:
                        if st.button('Masuk dengan Akun Google', key='btn_do_google_login', type='primary', use_container_width=True):
                            st.login()
                    else:
                        st.info('OAuth Google belum dikonfigurasi pada `secrets.toml`.')

            with col_sess_right:
                with st.container(key='card_session_guest'):
                    user_svg = icon_svg('<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>', '#0d7a76', 36)
                    st.markdown(
                        f'<div class="card-header-row">'
                        f'<h3 class="card-title">Mode Tamu (Anonim)</h3>'
                        f'<span class="card-action-link">Akses Cepat Operator</span>'
                        f'</div>'
                        f'<div style="text-align: center; padding: 1.1rem 0.5rem 0.6rem 0.5rem;">'
                        f'<div style="display: inline-flex; padding: 14px; border-radius: 18px; background: rgba(13, 122, 118, 0.12); margin-bottom: 0.85rem;">'
                        f'{user_svg}'
                        f'</div>'
                        f'<h3 style="margin: 0 0 0.4rem 0; font-weight: 700; color: #152627;">Lanjutkan sebagai Tamu</h3>'
                        f'<p style="margin: 0; font-size: 0.88rem; color: #4e6d6c;">'
                        f'Gunakan kalkulator cepat dan pemisahan PDF tanpa login (menu Admin Tarif disembunyikan).'
                        f'</p>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                    new_anon = st.text_input(
                        'Nama Lengkap / Tampilan Operator',
                        value=st.session_state['anon_name'],
                        placeholder='Ketik nama tampilan...',
                        key='input_anon_session_page',
                    )
                    if st.button('Lanjutkan sebagai Tamu Anonim', key='btn_continue_guest', type='primary', use_container_width=True):
                        st.session_state['anon_name'] = new_anon.strip() or 'Tamu Studio'
                        if logged_in:
                            lock_hpp(secrets, 'logout')
                            lock_finance()
                            st.logout()
                        else:
                            new_name = st.session_state['anon_name']
                            st.session_state.clear()
                            st.session_state['anon_name'] = new_name
                            st.session_state['workspace'] = 'Kalkulator Cepat'
                            st.rerun()
            st.stop()

        # ==========================================
        # HALAMAN 1: ADMIN TARIF
        # ==========================================
        if screen == 'Admin Tarif':
            if not admin:
                lock_svg = icon_svg(MENU['Admin Tarif'][1], '#0d7a76', 38)
                col_adm_left, col_adm_right = st.columns([1.15, 1], gap='medium')
                with col_adm_left:
                    with st.container(key='card_admin_login'):
                        st.markdown(
                            f'<div class="card-header-row">'
                            f'<h3 class="card-title">Otorisasi Ruang Admin</h3>'
                            f'<span class="card-action-link">Google OAuth 2.0</span>'
                            f'</div>'
                            f'<div style="text-align: center; padding: 1.4rem 0.5rem 1.2rem 0.5rem;">'
                            f'<div style="display: inline-flex; padding: 16px; border-radius: 20px; background: rgba(13, 122, 118, 0.12); margin-bottom: 1rem;">'
                            f'{lock_svg}'
                            f'</div>'
                            f'<h3 style="margin: 0 0 0.45rem 0; font-weight: 700; color: #152627;">Akses Pengaturan Tarif</h3>'
                            f'<p style="margin: 0; font-size: 0.9rem; color: #4e6d6c;">'
                            f'Masuk menggunakan akun Google Admin terdaftar untuk mengatur HPP, target margin, batas diskon, dan persentase DP.'
                            f'</p>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )
                        if logged_in:
                            st.warning(f'Akun **{user_full_name}** belum terdaftar di `admin_emails`.')
                        elif 'auth' in secrets:
                            if st.button('Masuk dengan Google', key='google_login', type='primary', use_container_width=True):
                                st.login()
                        else:
                            st.info('OAuth Google belum dikonfigurasi pada secrets.toml.')
                        st.button('Kembali ke Kalkulator Cepat', key='guest_login', on_click=go_to, args=('Kalkulator Cepat',), use_container_width=True)

                with col_adm_right:
                    with st.container(key='card_admin_info'):
                        st.markdown(
                            f'<div class="card-header-row">'
                            f'<h3 class="card-title">Status Konfigurasi Saat Ini</h3>'
                            f'<span class="card-action-link">Versi v{version or 1}</span>'
                            f'</div>'
                            f'<div style="font-size: 0.88rem; color: #3d5a59; line-height: 1.65;">'
                            f'<p style="margin-bottom: 0.6rem;">• <b>Ukuran Default:</b> Unesco (15.5 x 23 cm)</p>'
                            '<p style="margin-bottom: 0.2rem;">• <b>Harga:</b> HPP + target margin; diskon khusus dibatasi margin minimum.</p>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )
                st.stop()

            if not configured:
                st.info('Hubungkan database PostgreSQL di secrets.toml untuk menyimpan perubahan tarif.')
                st.stop()

            if not render_hpp_gate(secrets, 'admin-hpp', admin_only=True):
                st.stop()
            st.caption(f'Versi tarif aktif: {version}. Perubahan baru berlaku setelah Simpan.')
            migration_key = f'migration-base:{version}'
            with st.expander('Migrasi tarif lama (opsional, hanya mengisi data kosong)', expanded=not ready(config)):
                st.caption('Impor file JSON privat dari paket migrasi. Nilai database yang sudah ada tidak ditimpa. Jangan unggah JSON ke GitHub.')
                source = st.file_uploader('File migrasi privat', type=['json'], key=f'migration-json:{version}')
                if st.button('Isi data yang kosong dari file lama', key=f'migration-apply:{version}', disabled=not source):
                    try:
                        candidate = merge_seed(config, json.loads(source.getvalue()))
                        get_costs(candidate)
                        st.session_state[migration_key] = candidate
                        st.session_state['migration-count'] = st.session_state.get('migration-count', 0) + 1
                        st.rerun()
                    except (ValueError, TypeError, KeyError) as exc:
                        st.error(f'Migrasi belum diterapkan: {exc}')
                if migration_key in st.session_state:
                    st.success('Data migrasi telah dimasukkan ke draft. Periksa, lalu simpan.')
                    if st.button('Batalkan impor draft', key='cancel-seed'):
                        st.session_state.pop(migration_key, None)
                        st.session_state['migration-count'] = st.session_state.get('migration-count', 0) + 1
                        st.rerun()
            base_config = st.session_state.get(migration_key, config)
            draft = copy.deepcopy(base_config)
            edit_version = f'{version}:{st.session_state.get("migration-count", 0)}'
            draft[PRICING_KEY] = policy_draft(base_config)
            def nfloat(value):
                return None if value is None else float(value)
            with st.container(key='card_admin_panel'):
                st.subheader('1. Target margin & kebijakan harga')
                st.caption('Harga dasar = HPP ÷ (1 − target margin). Nilai kosong harus diisi admin.')
                c1, c2, c3 = st.columns(3)
                for column, route in zip((c1, c2, c3), ('bw', 'c70', 'mixed')):
                    key = f'{route}_margin_pct'
                    draft[PRICING_KEY][key] = column.number_input(
                        f'Target margin {ROUTE_LABELS[route]} (%)', min_value=0.0, max_value=99.0,
                        value=nfloat(draft[PRICING_KEY][key]), step=1.0, key=f'pricing:{edit_version}:{key}')
                draft['dp'] = st.number_input('DP (%)', min_value=0, max_value=100,
                    value=int(base_config['dp']) if base_config.get('dp') is not None else None, key=f'dp:{edit_version}')
                with st.expander('Penyesuaian harga legacy & simplex'):
                    c1, c2 = st.columns(2)
                    draft['simplex'] = c1.number_input('Pengali harga isi simplex', min_value=1.0,
                        value=nfloat(base_config.get('simplex')), step=0.1, key=f'pricing:{edit_version}:simplex')
                    draft['hardcover'] = c2.number_input('Pengali finishing hardcover (khusus paket lama)', min_value=1.0,
                        value=nfloat(base_config.get('hardcover')), step=0.1, key=f'pricing:{edit_version}:hardcover')
                    st.caption('Mode bahan terpisah memakai biaya jilid hardcover per ukuran, tanpa pengali hardcover lama.')

            with st.container(key='card_admin_tiers'):
                st.subheader('2. Diskon oplah & batas margin')
                draft[PRICING_KEY]['minimum_margin_pct'] = st.number_input(
                    'Margin minimum setelah diskon (%)', min_value=0.0, max_value=99.0,
                    value=nfloat(draft[PRICING_KEY]['minimum_margin_pct']), step=1.0,
                    key=f'pricing:{edit_version}:minimum_margin_pct')
                draft[PRICING_KEY]['volume_discounts_enabled'] = st.checkbox(
                    'Aktifkan diskon otomatis berdasarkan jumlah cetak',
                    value=draft[PRICING_KEY]['volume_discounts_enabled'], key=f'volume-enabled:{edit_version}')
                draft[PRICING_KEY]['volume_tiers'] = st.data_editor(
                    draft[PRICING_KEY]['volume_tiers'], num_rows='dynamic',
                    key=f'volume-tiers:{edit_version}', hide_index=True, use_container_width=True,
                    column_config={
                        'minimum': st.column_config.NumberColumn('Mulai jumlah (eks)', min_value=1, max_value=1000, step=1, required=True),
                        'discount': st.column_config.NumberColumn('Diskon oplah (%)', min_value=0.0, max_value=100.0, step=0.5, required=True),
                    })
                st.caption('Jenjang pertama 1 eks = 0%. Diskon khusus hanya untuk admin yang membuka PIN; batas aman dihitung di server.')

            with st.container(key='card_admin_hpp'):
                try:
                    draft[COST_KEY] = edit_costs(base_config, edit_version)
                except (ValueError, TypeError, KeyError) as exc:
                    st.error(f'Master bahan belum valid: {exc}')
                    st.stop()

            with st.container(key='card_admin_save'):
                st.subheader('4. Simulasi & simpan perubahan')
                try:
                    validate(draft)
                    render_simulation(draft, calculate_with_toner_complexity)
                    reason = st.text_input('Catatan alasan perubahan tarif')
                    if st.button('Simpan & Terapkan Perubahan Tarif', type='primary', disabled=not reason.strip(), use_container_width=True):
                        save(draft, version, reason.strip())
                        st.session_state.pop(migration_key, None)
                        st.success('Pengaturan tarif berhasil diperbarui.')
                        st.rerun()
                except (ValueError, TypeError, KeyError, PermissionError) as exc:
                    st.warning(f'Perubahan belum disimpan: {exc}')
                except Exception:
                    st.error('Penyimpanan tarif belum berhasil. Periksa koneksi database.')
                with st.expander('Riwayat perubahan & akses internal'):
                    try:
                        with connect() as c:
                            records = c.execute('SELECT created_at,actor,reason,old_data,new_data FROM litnus_history ORDER BY id DESC LIMIT 50').fetchall()
                            access = c.execute('SELECT created_at,actor,event FROM litnus_access_log ORDER BY id DESC LIMIT 100').fetchall()
                        st.dataframe([{'Tanggal': str(d), 'Akun': a, 'Aksi': e} for d,a,e in access],
                                     hide_index=True, use_container_width=True)
                        for date, actor, rsn, old_d, new_d in records:
                            with st.expander(f'{date} • {actor} • {rsn}'):
                                st.json({'sebelum': old_d, 'sesudah': new_d})
                    except Exception:
                        st.warning('Riwayat belum tersedia.')
            st.stop()

        # ==========================================
        # HALAMAN 2: WORKSPACE KALKULATOR & PDF
        # ==========================================
        if screen == 'Operasional':
            if not configured:
                st.info('Hubungkan PostgreSQL untuk operasional.')
            else:
                render_operations(secrets)
            st.stop()
        if screen == 'Riwayat Penawaran':
            st.subheader('Penawaran tersimpan')
            if not account() or not configured:
                st.info('Masuk dengan akun Google terverifikasi dan hubungkan database.')
                st.stop()
            try:
                records = list_quotes()
                if not records:
                    st.info('Belum ada penawaran tersimpan. Gunakan tombol Simpan penawaran pada hasil kalkulasi.')
                for qid, date, name, spec, total, tariff_version in records:
                    with st.expander(f'PL-{qid:06d} · {name} · {rp(total)}'):
                        st.caption(f'{date} · versi tarif {tariff_version}')
                        st.write({k: v for k,v in spec.items() if k not in ('special_discount_pct',)})
                        if st.button('Gunakan spesifikasi sebagai draft baru', key=f'restore:{qid}'):
                            for field in ('title','size','orientation','paper','mode','binding','cover','lamination','package','qty','color','bw','customer'):
                                if field in spec:
                                    key = f'draft:Jumlah halaman saja:{field}'
                                    st.session_state[key] = spec[field]
                                    st.session_state.pop(f'widget:{key}', None)
                            # Always calculate current prices, never treat stored estimates as new price.
                            for field, value in [('manual_fc_complexity', False), ('special_discount_enabled', False)]:
                                key = f'draft:Jumlah halaman saja:{field}'
                                st.session_state[key] = value
                                st.session_state.pop(f'widget:{key}', None)
                            st.session_state['workspace'] = 'Kalkulator Cepat'
                            st.rerun()
            except Exception:
                st.warning('Riwayat belum dapat dibaca.')
            st.stop()
        if not configured or not ready(config):
            st.info('Tarif produksi belum lengkap atau database belum terhubung. Masuk dengan akun admin, buka Admin Tarif, isi/migrasikan tarif, lalu simpan. Harga tidak dihitung menggunakan nominal cadangan.')
            st.stop()
        costs = get_costs(config)
        method = MENU[screen][0]
        col_left, col_right = st.columns([1.15, 1], gap='medium')

        with col_left:
            uploaded = None
            color = bw = 0
            cb = bb = None
            colors = []
            blacks = []
            page_toner_pcts = {}
            roman = 0
            selection = ''
            force = False
            full_color_complexity_mode = False
            print_choice = PRINT_CHOICES[0]
            split_method = SPLIT_CHOICES[0]
            pair = True
            job = None
            pdf_analysis = None
            entries = None
            selected_route = None
            manual_toner_pct = 35.0
            sensitivity = 25
            pct = 0.10
            run_analysis_clicked = False
            geometry_report = preflight_result = None

            with st.container(key='card_naskah'):
                st.markdown(
                    f'<div class="card-header-row">'
                    f'<h3 class="card-title">{"Naskah &amp; Halaman" if method == "Jumlah halaman saja" else "1. Unggah PDF"}</h3>'
                    f'<span class="card-action-link">{"Estimasi manual" if method == "Jumlah halaman saja" else "Satu file, semua pilihan cetak"}</span>'
                    f'</div>',
                    unsafe_allow_html=True,
                )

                if method != 'Jumlah halaman saja':
                    upload_key, pdf_key = f'upload:{method}', f'pdf:{method}'
                    st.file_uploader(
                        'Unggah PDF isi buku (maks 200 MB / 2.000 halaman)',
                        type='pdf',
                        key=upload_key,
                        on_change=remember_pdf,
                        args=(upload_key, pdf_key, method),
                    )
                    uploaded = st.session_state.get(pdf_key)
                    default_book_title = os.path.splitext(uploaded[0])[0].replace('_', ' ') if uploaded else 'Karya Terhebat'

                    with st.container(key='accent_title'):
                        title = draft_widget(st.text_input, 'title', 'Judul buku (otomatis dari nama PDF)', value=default_book_title)

                    if uploaded:
                        st.caption(f'📄 Berkas aktif: **{uploaded[0]}**')
                        st.button('Lepas PDF', key=f'remove:{method}', on_click=remove_pdf, args=(upload_key, pdf_key, method))

                    st.caption('Satu analisis untuk full hitam putih, full warna, dan sebagian warna. '
                               'Bandingkan harga lalu pilih jenis cetak isi di Harga & penawaran.')

                else:
                    with st.container(key='accent_title'):
                        title = draft_widget(st.text_input, 'title', 'Judul buku', value='Karya Terhebat')
                    ca, cb_col = st.columns(2)
                    color = draft_widget(ca.number_input, 'color', 'Halaman warna', min_value=0, value=0)
                    bw = draft_widget(cb_col.number_input, 'bw', 'Halaman hitam putih', min_value=0, value=0)
                    full_color_complexity_mode = draft_widget(
                        st.checkbox,
                        'manual_fc_complexity',
                        'Full warna — seluruh halaman dicetak berwarna',
                        value=False,
                    )
                    if full_color_complexity_mode and (color + bw) > 0:
                        manual_toner_pct = draft_widget(
                            st.slider,
                            'manual_toner_pct',
                            'Perkiraan area nonputih untuk HPP (%)',
                            min_value=0.0,
                            max_value=100.0,
                            value=35.0,
                            step=1.0,
                        )
                        total_man = color + bw
                        page_toner_pcts = {
                            pno: float(manual_toner_pct)
                            for pno in range(1, total_man + 1)
                        }


        with col_right:
            with st.container(key='card_spek'):
                st.markdown(
                    '<div class="card-header-row">'
                    '<h3 class="card-title">Spesifikasi Produksi</h3>'
                    '<span class="card-action-link">Standar Offset/POD</span>'
                    '</div>',
                    unsafe_allow_html=True,
                )

                size_options = [s for s in SIZE_LABELS if available(costs, 'papers', s) and package_options(costs, s)]
                unesco_idx = next((i for i, s in enumerate(size_options) if 'Unesco' in s), 0)

                if uploaded:
                    try:
                        geometry_report = inspect_cached(uploaded[1])
                        size_state_key = f'pdf-size-default:{method}'
                        digest = hashlib.sha256(uploaded[1]).hexdigest()
                        size_state = st.session_state.get(size_state_key)
                        if not size_state or size_state['digest'] != digest:
                            detected_size = infer_default_size(geometry_report, size_options)
                            if detected_size:
                                for field in ('size', 'orientation'):
                                    st.session_state[f'draft:{method}:{field}'] = detected_size[field]
                                    st.session_state[f'widget:draft:{method}:{field}'] = detected_size[field]
                            size_state = {'digest': digest, 'detected': detected_size}
                            st.session_state[size_state_key] = size_state
                        detected_size = size_state['detected']
                    except (ValueError, RuntimeError):
                        detected_size = None

                sa, sb = st.columns(2)
                size = draft_widget(sa.selectbox, 'size', 'Ukuran buku', options=size_options, index=unesco_idx)
                paper = draft_widget(sb.selectbox, 'paper', 'Kertas isi', options=available(costs, 'papers', size))
                mode = draft_widget(sa.selectbox, 'mode', 'Mode cetak', options=['Duplex (Bolak-balik)', 'Simplex (Satu Sisi)'])
                package = draft_widget(st.selectbox, 'package', 'Paket cover & finishing', options=package_options(costs, size))
                cover = lamination = None
                if package == PACK_DETAIL:
                    binding = draft_widget(sb.selectbox, 'binding', 'Tipe jilid', options=available(costs, 'bindings', size))
                    ca, cb_opts = st.columns(2)
                    cover = draft_widget(ca.selectbox, 'cover', 'Kertas cover', options=available(costs, 'covers', size))
                    lamination = draft_widget(cb_opts.selectbox, 'lamination', 'Laminasi', options=[NONE_LAMINATION, *available(costs, 'laminations', size)])
                    st.caption('Bahan cover, cetak cover, laminasi dan penjilidan dihitung terpisah per eksemplar.')
                else:
                    binding = draft_widget(sb.selectbox, 'binding', 'Tipe jilid', options=LEGACY_BINDINGS)
                    st.caption('Paket lama: finishing gabungan. Pilih bahan terpisah setelah tarif baru disiapkan admin.')
                finish_spec = specification(binding, cover, lamination)

                if uploaded and detected_size:
                    label = detected_size['size'].split(' (')[0]
                    note = ' · ukuran terbanyak' if detected_size['matching'] < detected_size['total'] else ''
                    st.caption(f'Terdeteksi: {label} · {detected_size["orientation"]}{note}. Ukuran dapat diubah.')
                elif uploaded:
                    st.caption('Ukuran file belum cocok dengan satu ukuran tarif yang dominan. Pilih ukuran buku secara manual.')

                with st.container(key='accent_qty'):
                    qty = draft_widget(st.number_input, 'qty', 'Jumlah cetak (eksemplar)', min_value=1, value=1)

                with st.expander('Ukuran akhir, bleed & penyesuaian berkas'):
                    orientation = draft_widget(st.selectbox, 'orientation', 'Orientasi buku', options=['Potret', 'Lanskap'])
                    st.markdown('**Bleed standar: 5 mm · atas, bawah & sisi luar**',
                                help='Wajib untuk pemeriksaan semua PDF. Ukuran file dengan bleed = lebar jadi + 5 mm dan tinggi jadi + 10 mm. A5: 153 × 220 mm; Unesco: 160 × 240 mm. Jika TrimBox tersedia, sistem memeriksa batas potong dan area bleed dokumen. Sisi jilid 0 mm.')
                    has_adjustment = draft_widget(st.checkbox, 'has_adjustment', 'Tambahkan biaya penyesuaian berkas', value=False, help='Tambahkan hanya untuk pekerjaan penyesuaian yang disepakati. File dengan ukuran bleed standar tidak memerlukan biaya penyesuaian ukuran. Biaya sekali per pesanan, bukan per eksemplar.')
                    adjustment_fee = draft_widget(st.number_input, 'adjustment_fee', 'Biaya penyesuaian sekali/order (Rp)',
                                                  min_value=0, value=0, step=1000, disabled=not has_adjustment)
                    if not has_adjustment:
                        adjustment_fee = 0
                required_bleed = 5
                target_mm = target_dimensions(size)
                if target_mm and orientation == 'Lanskap':
                    target_mm = target_mm[::-1]
                print_size_label = f'{size} · {orientation}'
                special_discount_pct = 0
                if admin and hpp_unlocked(secrets, admin_only=True):
                    with st.expander('Diskon khusus admin'):
                        if draft_widget(st.checkbox, 'special_discount_enabled', 'Terapkan diskon khusus'):
                            special_discount_pct = draft_widget(
                                st.number_input, 'special_discount_pct', 'Diskon khusus harga per eks (%)',
                                min_value=0.0, max_value=100.0, value=0.0, step=0.1,
                                help='Harga berbasis HPP dan target margin, dibulatkan naik ke ribuan, lalu mendapat diskon oplah. Diskon khusus berlaku setelahnya dan ditolak jika melewati margin minimum. Ongkir dan penyesuaian berkas tidak dipotong.',
                            )
                        st.caption('Nilai 0% tidak mengubah harga. Hanya diskon khusus di atas 0% yang dicantumkan pada estimasi dan nota pelanggan.')

                if method != 'Jumlah halaman saja':
                    run_analysis_clicked = st.button('Analisis & bandingkan harga', type='primary', disabled=not uploaded,
                                                     use_container_width=True, key='calculate-pdf-job')
                if uploaded:
                    data = uploaded[1]
                    try:
                        total = get_pdf_page_count(data)
                        geometry_report = inspect_cached(data)
                        preflight_result = compare_pdf(geometry_report, target_mm, required_bleed)
                        st.caption(f'Total terdeteksi: **{total} halaman PDF**')
                        pdf_digest = hashlib.sha256(data).hexdigest()
                        saved = st.session_state.get('pdf_comparison_analysis')
                        if run_analysis_clicked:
                            pdf_analysis = analyze_pdf_pages(data, _show_progress=True)
                            st.session_state['pdf_comparison_analysis'] = (pdf_digest, pdf_analysis)
                        elif saved and saved[0] == pdf_digest:
                            pdf_analysis = saved[1]
                        else:
                            st.info('Klik Analisis & bandingkan harga untuk menampilkan tiga pilihan harga.')
                        if pdf_analysis:
                            st.caption('Analisis tersedia · harga mengikuti spesifikasi dan jumlah cetak terbaru.')
                    except (ValueError, RuntimeError) as e:
                        st.error(str(e))
                        st.stop()

        with st.container(key='result_navigation'):
            st.markdown('<h2 class="results-title">Hasil perhitungan &amp; analisis</h2>', unsafe_allow_html=True)
            price_tab, inspect_tab, document_tab = st.tabs([
                'Harga & penawaran', 'PDF & pemeriksaan', 'Estimasi & nota',
            ])

        if full_color_complexity_mode and method == 'Jumlah halaman saja':
            color, bw = color + bw, 0

        with price_tab, st.container(key='calculation_results'):
            total_pages_count = 0
            pricing_route = None
            if method != 'Jumlah halaman saja':
                if pdf_analysis:
                    with st.expander('Atur halaman untuk sebagian warna', expanded=False):
                        st.caption('Pengaturan ini hanya mengubah opsi Sebagian warna. Harga Full hitam putih dan Full warna tetap memakai seluruh halaman.')
                        split_method = draft_widget(st.radio, 'split_method', 'Tentukan halaman warna',
                                                    options=SPLIT_CHOICES, horizontal=True)
                        if split_method == SPLIT_CHOICES[0]:
                            sensitivity = draft_widget(st.slider, 'sensitivity', 'Batas Kontras Warna',
                                                       min_value=5, max_value=50, value=25, step=5)
                            pct = draft_widget(st.slider, 'pct', 'Batas Minimum Area Warna (%)',
                                               min_value=0.01, max_value=5.00, value=0.10, step=0.05)
                            st.caption('Pengukuran area nonputih tetap sama. Pada duplex, pasangan depan-belakang ikut masuk mesin yang sama.')
                        else:
                            selection = draft_widget(st.text_area, 'selection', 'Nomor halaman yang dicetak berwarna',
                                                     placeholder='Contoh: 1, 5, 10-15')
                            st.caption('Nomor mengikuti urutan PDF mulai dari 1. Kosongkan jika seluruh halaman ingin dicetak hitam putih.')
                            roman = draft_widget(st.number_input, 'roman', 'Jumlah halaman awal Romawi', min_value=0, value=0, step=1,
                                                 help='Jika diisi 6, input 1 menunjuk halaman PDF ke-7. Gunakan i-vi untuk halaman awal.')
                            pair = draft_widget(st.checkbox, 'pair', 'Sertakan pasangan halaman saat duplex', value=True)
                            if not pair and mode.startswith('Duplex'):
                                st.warning('Pasangan tidak disertakan. Atur ulang imposition/urutan sisi saat mencetak agar halaman tidak tertukar.')
                    jobs = route_assignments(pdf_analysis, mode, split_method, sensitivity=sensitivity,
                                             min_pct=pct, selection=selection, roman=roman, pair=pair)
                    entries = comparison_quotes(config, jobs, size, paper, mode, binding, qty, special_discount_pct, cover=cover, lamination=lamination)
                    selected_route = st.session_state.get('pdf_selected_route')
                    if selected_route not in entries:
                        selected_route = None
                    render_choices(entries, qty, selected_route, choose_pdf_route)
                    if selected_route and not entries[selected_route]['error']:
                        job = entries[selected_route]['job']
                        colors, blacks = job['colors'], job['blacks']
                        color, bw = len(colors), len(blacks)
                        page_toner_pcts = pdf_analysis['coverage']
                        print_choice = PRINT_CHOICES[{'bw': 0, 'c70': 1, 'mixed': 2}[selected_route]]
                        full_color_complexity_mode = selected_route == 'c70'
                        if selected_route == 'bw':
                            cb, bb = None, data
                        elif selected_route == 'c70':
                            cb, bb = data, None
                        else:
                            _, _, cb, bb = split_pdf_by_pages(data, tuple(colors), pdf_analysis['total'])
                        if job['added_pairs']:
                            st.caption(f'Cetak bolak-balik: {len(job["selected_colors"])} halaman dipilih + {len(job["added_pairs"])} pasangan = {color} halaman dicetak berwarna.')
                    elif selected_route:
                        st.error('Pilihan pesanan belum valid. Perbaiki pengaturan atau pilih jenis cetak isi lain sebelum membuat nota.')
                else:
                    st.info('Unggah PDF dan jalankan analisis untuk membandingkan tiga jenis cetak isi.')

            if method == 'Jumlah halaman saja' or job is not None:
                pricing_route = None if method == 'Jumlah halaman saja' else entries[selected_route]['base']['pricing_route']
                total_pages_count = color + bw
                color_ratio_pct = int(round((color / total_pages_count) * 100)) if total_pages_count > 0 else 0
                bw_ratio_pct = 100 - color_ratio_pct if total_pages_count > 0 else 100

                with st.container(key='card_total'):
                    try:
                        r = calculate_with_toner_complexity(
                            config,
                            size,
                            paper,
                            mode,
                            binding,
                            qty,
                            color,
                            bw,
                            override=None,
                            full_color_complexity_mode=full_color_complexity_mode,
                            page_toner_pcts=page_toner_pcts,
                            color_pages_list=colors if page_toner_pcts and not full_color_complexity_mode else None,
                            print_route=pricing_route, cover=cover, lamination=lamination,
                        ) if total_pages_count > 0 else {
                            'unit': 0, 'total': 0, 'dp': 0, 'discount': 0, 'finishing_discount': 0,
                            'finishing': 0, 'color_rate': 0, 'bw_rate': 0, 'full': 0,
                            'avg_toner_pct': 0.0, 'toner_savings_total': 0, 'toner_savings_unit': 0, 'avg_page_rate': 0,
                        }
                    except (ValueError, KeyError, TypeError) as exc:
                        st.error(f'Harga belum dapat dihitung: {exc}')
                        st.stop()

                    try:
                        r = with_special_discount(r, special_discount_pct if total_pages_count else 0, qty, config['dp'])
                    except ValueError as exc:
                        st.error(str(exc))
                        st.info('Kurangi diskon pada bagian Diskon khusus admin. Nota belum dapat dibuat untuk diskon ini.')
                        st.stop()
                    r = with_adjustment(r, adjustment_fee if total_pages_count else 0, config['dp'])
                    if uploaded and total_pages_count == 0:
                        st.info('Ukuran berkas sudah diperiksa. Klik Hitung Harga Cetak untuk menghitung pilihan cetak saat ini.')
                    elif total_pages_count:
                        st.caption(f'Subtotal cetak {rp(r["subtotal"])} · penyesuaian sekali/order {rp(r["adjustment"])}')
                        st.caption(f'Harga kalkulasi {rp(r["unit_before_rounding"])}/eks → '
                                   f'harga normal {rp(r["unit_normal"])}/eks setelah pembulatan ke atas ke ribuan.')
                        st.caption(f'Diskon oplah {r["volume_discount_pct"]:.2f}% '
                                   f'({rp(r["volume_discount_unit"])}/eks) → {rp(r["unit_after_volume"])}/eks.')
                        if r['volume_discount_capped']:
                            st.info('Diskon oplah dibatasi pada harga minimum aman agar margin tetap terjaga.')
                        if special_discount_pct > 0:
                            st.caption(f'Harga sebelum diskon khusus {rp(r["unit_before_special"])}/eks · '
                                       f'diskon khusus {special_discount_pct}% = {rp(r["special_discount_unit"])}/eks · '
                                       f'harga akhir {rp(r["unit"])}/eks. Potongan dibulatkan ke rupiah terdekat per eks.')

                    st.markdown(
                        f'<div class="card-header-row">'
                        f'<h3 class="card-title">Statistik &amp; Ringkasan Biaya</h3>'
                        f'<span class="card-action-link">{size.split()[0]} • {html.escape(paper)}</span>'
                        f'</div>'
                        f'<div style="background: rgba(255,255,255,0.52); border: 1px solid rgba(255,255,255,0.82); border-radius: 18px; padding: 1rem 1rem; margin-bottom: 0.9rem;">'
                        f'<div class="stat-bar-track">'
                        f'<div class="stat-bar-fill-teal" style="width: {bw_ratio_pct}%;"></div>'
                        f'<div class="stat-bar-fill-pink" style="width: {color_ratio_pct}%;"></div>'
                        f'</div>'
                        f'<div class="page-stats-grid">'
                        f'<div><div style="font-size: 0.62rem; font-weight: 600; color: #526c6d;">TOTAL HAL</div><div style="font-size: 0.98rem; font-weight: 700; color: #162627;">{total_pages_count}</div></div>'
                        f'<div><div style="font-size: 0.62rem; font-weight: 600; color: #526c6d;">HITAM PUTIH</div><div style="font-size: 0.98rem; font-weight: 700; color: #0d7a76;">{bw}</div></div>'
                        f'<div><div style="font-size: 0.62rem; font-weight: 600; color: #526c6d;">WARNA</div><div style="font-size: 0.98rem; font-weight: 700; color: #e25c86;">{color}</div></div>'
                        f'<div><div style="font-size: 0.62rem; font-weight: 600; color: #526c6d;">DISKON OPLAH</div><div style="font-size: 0.98rem; font-weight: 700; color: #0d7a76;">{r.get("volume_discount_pct", 0):.2f}%</div></div>'
                        f'<div><div style="font-size: 0.62rem; font-weight: 600; color: #526c6d;">DISKON KHUSUS</div><div style="font-size: 0.98rem; font-weight: 700; color: #0d7a76;">{r.get("special_discount_pct", 0):g}%</div></div>'
                        f'</div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )

                    if total_pages_count > 0:
                        if r['coverage_assumed_full']:
                            st.warning('Cakupan warna belum tersedia: estimasi toner memakai cakupan 100%. Unggah PDF untuk harga sesuai isi.')
                        if full_color_complexity_mode:
                            st.success(f'Full warna: seluruh {total_pages_count} halaman dicetak berwarna · Harga jual {rp(r["unit"])}/eks')
                        else:
                            st.success(f'{color} halaman dicetak berwarna · {bw} halaman dicetak hitam putih · Harga jual {rp(r["unit"])}/eks')
                        production = r.get('production', {})
                        if production.get('c70_pages', 0):
                            st.caption(f'Cakupan asli halaman warna rata-rata {decimal_one(production["coverage_avg"])}% → '
                                       f'level perhitungan rata-rata {decimal_one(production["coverage_pricing_avg"])}%. '
                                       'Level dibulatkan ke atas per halaman sebelum dijumlahkan. Harga akhir termasuk pembulatan dan diskon.')

                    if total_pages_count > 0:
                        if cb or bb:
                            if cb and bb:
                                cp1, cp2 = st.columns(2)
                            else:
                                cp1 = cp2 = st.container()
                            if cb:
                                with cp1:
                                    with st.container(key='dl_pdf_color'):
                                        st.download_button('PDF lengkap — full warna' if full_color_complexity_mode else 'PDF halaman warna', cb,
                                                           f'{title}_Full_Warna.pdf' if full_color_complexity_mode else f'{title}_Warna.pdf',
                                                           'application/pdf', use_container_width=True)
                            if bb:
                                with cp2:
                                    with st.container(key='dl_pdf_bw'):
                                        st.download_button('PDF halaman hitam putih', bb, f'{title}_Hitam_Putih.pdf', 'application/pdf', use_container_width=True)
                                        st.caption('Pilih mode hitam putih pada pengaturan mesin saat mencetak. PDF mempertahankan isi sumber.')

                svg_pie = icon_svg('<path d="M21.21 15.89A10 10 0 1 1 8 2.83"/><path d="M22 12A10 10 0 0 0 12 2v10z"/>', '#ffffff', 24)
                svg_tag = icon_svg('<line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>', '#ffffff', 24)
                svg_wallet = icon_svg('<rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/>', '#ffffff', 24)
                svg_star = icon_svg('<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>', '#ffffff', 24)

                stat_label_1 = 'CAKUPAN ASLI' if full_color_complexity_mode else 'RASIO WARNA'
                stat_val_1 = f'{decimal_one(r["avg_toner_pct"])}%' if full_color_complexity_mode else f'{color_ratio_pct}%'

                # Isi ringkasan setelah membaca kolom pengiriman agar total selalu sinkron.
                invoice_stats = st.empty()
                bill = invoice_totals(r, config['dp'])
                payment_scheme = PAYMENT_SCHEMES[0]

                if total_pages_count > 0:
                    with document_tab, st.container(key='card_documents'):
                        st.subheader('Estimasi & nota')
                        doc_form, doc_preview, doc_visual = st.tabs(['Data pemesan & pembayaran', 'Pratinjau & salin', 'Nota HTML & gambar'])
                        with doc_form:
                            customer_col, service_col = st.columns(2)
                            customer = draft_widget(customer_col.text_input, 'customer', 'Nama pemesan', value='', placeholder='Nama pelanggan / instansi')
                            service = draft_widget(service_col.text_input, 'invoice_service', 'Layanan (opsional)', value='',
                                                   placeholder='Otomatis: Cetak buku sesuai jumlah eksemplar')
                            payment_scheme = draft_widget(
                                st.selectbox, 'payment_scheme', 'Skema pembayaran', options=PAYMENT_SCHEMES,
                                format_func=lambda value: f'DP {config["dp"]}% lalu pelunasan' if value == PAYMENT_SCHEMES[0] else value,
                            )
                            with st.expander('Alamat, kurir & estimasi ongkir', expanded=False):
                                address = draft_widget(st.text_area, 'shipping_address', 'Alamat pengiriman', value='', height=90,
                                                       placeholder='Nama jalan, nomor rumah, desa/kelurahan, kecamatan, kota/kabupaten')
                                vendor_choice = draft_widget(st.selectbox, 'shipping_vendor', 'Vendor kurir', options=SHIPPING_VENDORS)
                                shipping_vendor = vendor_choice
                                if vendor_choice == 'Lainnya':
                                    shipping_vendor = draft_widget(st.text_input, 'shipping_vendor_other', 'Nama kurir lainnya', value='')
                                shipping_known = draft_widget(st.checkbox, 'shipping_known', 'Estimasi ongkir & packing sudah diketahui', value=False)
                                shipping_value = draft_widget(
                                    st.number_input, 'shipping_fee', 'Estimasi ongkir & packing (Rp)',
                                    min_value=0, value=0, step=1000, disabled=not shipping_known,
                                    help='Isi tarif secara manual. Rp0 hanya dipakai jika ongkir gratis atau ambil sendiri.',
                                )
                                shipping_fee = shipping_value if shipping_known else None
                                st.caption('Ongkir belum dihitung otomatis dari alamat. Isi nominal yang sudah diperoleh dari kurir.')
                                if shipping_known and not address.strip() and vendor_choice != 'Ambil sendiri':
                                    st.info('Alamat pengiriman belum diisi. Lengkapi sebelum mengirim invoice kepada pelanggan.')
                            with st.expander('Biaya lain-lain'):
                                if r['adjustment']:
                                    st.caption(f'Penyesuaian berkas {rp(r["adjustment"])} sudah masuk tagihan; jangan dimasukkan ulang.')
                                extra_fee = draft_widget(st.number_input, 'invoice_extra_fee', 'Biaya tambahan lainnya (Rp)',
                                                         min_value=0, value=0, step=1000,
                                                         help='Di luar penyesuaian berkas dan ongkir yang sudah dicatat.')
                                extra_note = draft_widget(st.text_input, 'invoice_extra_note', 'Keterangan biaya tambahan', value='',
                                                          placeholder='Contoh: layanan tambahan')
                            paid = draft_widget(st.number_input, 'paid', 'Pembayaran yang sudah diterima (Rp)', min_value=0, value=0, step=1000,
                                                help='Isi total pembayaran aktual yang diterima, termasuk DP dan pelunasan. Memilih skema tidak menandai lunas otomatis.')
                            notes = draft_widget(st.text_area, 'document_notes', 'Catatan untuk pelanggan', value='', height=80)
                            bill = invoice_totals(r, config['dp'], shipping_fee=shipping_fee, extra_fee=extra_fee, paid=paid)
                            if payment_scheme == PAYMENT_SCHEMES[0]:
                                st.caption(f'DP minimal {config["dp"]}%: {rp(bill["minimum_dp"])} dari layanan dan biaya lain-lain, tanpa ongkir. Ongkir dibayar saat pelunasan.')
                            if not bill['shipping_known']:
                                st.info('Ongkir belum dihitung. Total dan sisa tagihan sementara belum termasuk ongkir.')
                            if bill['settled']:
                                st.success('LUNAS — seluruh nominal tagihan saat ini sudah dibayar.')
                            elif bill['balance'] == 0:
                                st.info('Biaya layanan sudah dibayar; menunggu perhitungan ongkir.')
                            else:
                                st.caption(f'Sisa tagihan: {rp(bill["balance"])}')
                            if bill['excess']:
                                excess_label = 'Kelebihan pembayaran' if bill['shipping_known'] else 'Saldo pembayaran untuk ongkir/konfirmasi'
                                st.info(f'{excess_label}: {rp(bill["excess"])}.')
                        with doc_preview:
                            receipt, invoice = build_documents(
                                title=title, customer=customer, version=version, size=print_size_label, paper=paper,
                                mode=mode, binding=finish_spec, qty=qty, color=color, bw=bw, result=r, dp_percent=config['dp'],
                                paid=paid, notes=notes, preflight_status=preflight_result['status'] if preflight_result else None,
                                full_color=full_color_complexity_mode, service=service, address=address,
                                print_method=selected_route_label(selected_route, job) if selected_route else '',
                                shipping_vendor=shipping_vendor, shipping_fee=shipping_fee,
                                extra_fee=extra_fee, extra_note=extra_note, payment_scheme=payment_scheme,
                            )
                            st.link_button('Bagikan estimasi via WhatsApp', 'https://wa.me/?text=' + quote(receipt), use_container_width=True)
                            if account() and configured:
                                if st.button('Simpan penawaran ke riwayat', key=f'save-quote:{method}', use_container_width=True):
                                    try:
                                        spec = dict(title=title, size=size, orientation=orientation, paper=paper,
                                                    mode=mode, binding=binding, cover=cover, lamination=lamination, package=package,
                                                    qty=qty, color=color, bw=bw, customer=customer,
                                                    special_discount_pct=special_discount_pct, unit=r['unit'], subtotal=r['subtotal'])
                                        qid = save_quote(spec, bill['total'], version)
                                        st.success(f'Penawaran PL-{qid:06d} disimpan untuk akun ini.')
                                    except Exception:
                                        st.warning('Penawaran belum berhasil disimpan.')
                            if operations_can('marketing',secrets):
                                official_spec = dict(title=title,size=size,orientation=orientation,paper=paper,
                                    mode=mode,binding=binding,cover=cover,lamination=lamination,package=package,
                                    qty=qty,color=color,bw=bw,print_method=selected_route_label(selected_route,job) if selected_route else 'Estimasi manual',
                                    notes=notes,extra_note=extra_note,shipping_address=address,shipping_vendor=shipping_vendor,service=service)
                                create_from_calculator(secrets,official_spec,r,version,config['dp'],shipping_fee,
                                                       extra_fee,payment_scheme,special_discount_pct,method)
                            document_kind = render_text_export(receipt, invoice, safe_filename(title), key=f'documents:{method}')
                            is_invoice = document_kind == 'invoice'
                            st.download_button(
                                'Unduh Nota TXT' if is_invoice else 'Unduh Estimasi TXT',
                                invoice if is_invoice else receipt,
                                f'{"Nota" if is_invoice else "Estimasi"}_{safe_filename(title)}.txt',
                                'text/plain; charset=utf-8', key=f'download-document:{method}', use_container_width=True,
                            )

                        with doc_visual:
                            from invoice_export import render_invoice_export
                            render_invoice_export(invoice, uploaded[0] if uploaded else title,
                                                  customer, key=f'invoice-visual:{method}')

                if total_pages_count > 0:
                    total_label = 'Total tagihan' if bill['shipping_known'] else 'Total sementara'
                    st.markdown(f'<div class="mobile-total"><span>Harga cetak/eks<br><b>{rp(r["unit"])}</b></span><span>{total_label}<br><b>{rp(bill["total"])}</b></span></div>', unsafe_allow_html=True)
                invoice_total_label = 'TOTAL TAGIHAN' if bill['shipping_known'] else 'TOTAL SEMENTARA'
                invoice_payment_label = f'DP MIN. ({config["dp"]}%)' if payment_scheme == PAYMENT_SCHEMES[0] else 'KURANG BAYAR'
                invoice_payment_amount = bill['minimum_dp'] if payment_scheme == PAYMENT_SCHEMES[0] else bill['balance']
                invoice_stats.markdown(
                    f'<div class="stat-grid-4">'
                    f'<div class="stat-glass-box"><div class="stat-badge purple">{svg_pie}</div><div class="stat-meta"><span class="stat-meta-label">{stat_label_1}</span><span class="stat-meta-val">{stat_val_1}</span></div></div>'
                    f'<div class="stat-glass-box"><div class="stat-badge pink">{svg_tag}</div><div class="stat-meta"><span class="stat-meta-label">{invoice_total_label}</span><span class="stat-meta-val" style="font-size: 1.18rem;">{rp(bill["total"])}</span></div></div>'
                    f'<div class="stat-glass-box"><div class="stat-badge orange">{svg_wallet}</div><div class="stat-meta"><span class="stat-meta-label">{invoice_payment_label}</span><span class="stat-meta-val" style="font-size: 1.18rem;">{rp(invoice_payment_amount)}</span></div></div>'
                    f'<div class="stat-glass-box"><div class="stat-badge teal">{svg_star}</div><div class="stat-meta"><span class="stat-meta-label">HARGA / EKS</span><span class="stat-meta-val" style="font-size: 1.18rem;">{rp(r["unit"])}</span></div></div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )


        with price_tab:
            if entries:
                mixed_job = entries['mixed']['job']
                mixed_spec = (f'Sebagian warna: {len(mixed_job["colors"])} hlm warna + {len(mixed_job["blacks"])} hlm hitam putih'
                              if not mixed_job['error'] else 'Sebagian warna: pengaturan belum valid')
                render_route_offers(entries, config, title,
                                    f'{print_size_label} | {paper} | {mode} | {finish_spec} | {mixed_spec}',
                                    qty, special_discount_pct)
                with st.expander('Bandingkan HPP & margin tiga jenis cetak isi', expanded=False):
                    if render_hpp_gate(secrets, f'route-hpp:{method}'):
                        render_route_costs(entries)
            if total_pages_count > 0:
                render_content_volume_prices(r, total_pages_count, config['dp'])
                if entries:
                    offer_container = st.expander(f'Penawaran jenis cetak isi terpilih · {ROUTE_NAMES[selected_route]}', expanded=False)
                else:
                    offer_container = st.container()
                with offer_container:
                    render_quantity_offers(
                        config, r, title=title,
                        specification=(f'{print_size_label} | {paper} | {mode} | {finish_spec} | '
                                       f'{ROUTE_NAMES.get(selected_route, "Estimasi manual")} | '
                                       f'{color} hlm warna + {bw} hlm hitam putih'),
                        qty=qty, special_discount=special_discount_pct, key=method,
                    )
                with st.expander('Rincian harga jual', expanded=False):
                    render_sale_details(r, qty)
                with st.expander('HPP & laba cetak — internal', expanded=False):
                    if render_hpp_gate(secrets, f'calculation-hpp:{method}'):
                        with st.container(key='card_hpp'):
                            render_production(config, size, paper, qty, color, bw, r, show_sale_details=False,
                                              page_coverage=page_toner_pcts if page_toner_pcts else None,
                                              color_pages=None if full_color_complexity_mode else colors)

        with inspect_tab:
            if geometry_report:
                from pdf_reader import render_pdf_reader
                st.subheader('Pratinjau PDF')
                st.caption('Dua halaman · pas layar. Gunakan panah untuk berganti tampilan; nomor mengikuti PDF asli.')
                render_pdf_reader(data, uploaded[0], key=f'pdf-reader:{method}',
                                  color_pages=colors if selected_route == 'mixed' and job else None,
                                  bw_pages=blacks if selected_route == 'mixed' and job else None,
                                  duplex=mode.startswith('Duplex'))
                with st.expander('Pemeriksaan ukuran & rincian halaman', expanded=False):
                    render_report(preflight_result, data, uploaded[0], print_size_label,
                                  f'{method}:{hashlib.sha256(data).hexdigest()[:12]}')
                price_for_size = (lambda selected_size: with_special_discount(calculate_with_toner_complexity(
                    config, selected_size, paper, mode, binding, qty, color, bw, override=None,
                    full_color_complexity_mode=full_color_complexity_mode, page_toner_pcts=page_toner_pcts,
                    color_pages_list=colors if page_toner_pcts and not full_color_complexity_mode else None,
                    print_route=pricing_route, cover=cover, lamination=lamination,
                ), special_discount_pct, qty, config['dp'])) if total_pages_count > 0 else None
                with st.expander('Bandingkan ukuran & biaya', expanded=False):
                    render_comparison(geometry_report, size_options, orientation, size, price_for_size,
                                  adjustment_fee, config['dp'], method)


                if colors or blacks:
                    with st.expander('📊 Jenis halaman & cakupan area tercetak', expanded=False):
                        if page_toner_pcts:
                            pricing_levels = r.get('production', {}).get('coverage_pricing_by_page', {})
                            all_toner_items = ', '.join(
                                coverage_item(p, page_toner_pcts[p], pricing_levels.get(p))
                                for p in sorted(page_toner_pcts)
                            )
                            st.markdown(
                                f'<div style="font-size:0.8rem; font-weight:700; color:#0d7a76;">'
                                f'Cakupan asli → level perhitungan (halaman 1–{len(page_toner_pcts)}):</div>'
                                f'<div class="toner-scroll-box">{all_toner_items}</div>',
                                unsafe_allow_html=True,
                            )
                        if page_toner_pcts:
                            st.caption(f'Jumlah cakupan asli seluruh halaman: {decimal_one(sum(page_toner_pcts.values()))}% · '
                                       f'Setara {decimal_one(sum(page_toner_pcts.values()) / 100)} halaman tercetak penuh. '
                                       'Warna, hitam, dan abu-abu dihitung sekali; termasuk bleed yang tercetak.')
                            st.caption('Sorotan kuning: cakupan asli di atas 50%. Angka tampilan dibulatkan satu desimal. '
                                       'Halaman warna memakai level 20%, 40%, 60%, 80%, atau 100%; 0% tetap 0%. '
                                       'Level dihitung dari nilai asli berpresisi penuh, sebelum pembulatan angka tampilan. '
                                       'Toner halaman hitam putih tetap mengikuti tarif admin.')
                        if full_color_complexity_mode:
                            st.caption('Semua halaman dicetak dan ditagihkan sebagai full warna. '
                                       + (f'Deteksi isi: {len(job["detected_colors"])} halaman berwarna dan {total - len(job["detected_colors"])} halaman tanpa warna.' if job else ''))
                        st.write('**Halaman ke mesin warna:**', ', '.join(map(str, colors)) or 'Tidak ada')
                        st.write('**Halaman dicetak hitam putih:**', ', '.join(map(str, blacks)) or 'Tidak ada')

            else:
                st.info('Unggah PDF untuk melihat seluruh halaman dan memeriksa ukuran berkas.')

        if not total_pages_count:
            with document_tab:
                st.info('Pilih jenis cetak isi yang valid pada Harga & penawaran untuk membuat estimasi atau nota.' if pdf_analysis else 'Hitung harga cetak terlebih dahulu untuk membuat estimasi atau nota.')





