"""Run locally; enter the PIN privately; copy only the generated TOML block."""
from getpass import getpass
from hpp_pin_core import create_pin_config

pin = getpass("PIN HPP (6–12 digit, jangan gunakan tanggal lahir): ")
if pin != getpass("Ulangi PIN: "):
    raise SystemExit("PIN tidak sama.")
try:
    salt, digest = create_pin_config(pin)
except ValueError as exc:
    raise SystemExit(str(exc))
print("\nTambahkan blok berikut di akhir Streamlit Secrets. Jangan commit ke GitHub.\n")
print("[hpp_access]")
print(f'pin_salt = "{salt}"')
print(f'pin_hash = "{digest}"')
print('viewer_emails = [] # Opsional: email staf yang boleh melihat HPP; admin_emails otomatis diizinkan.')
