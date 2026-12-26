"""Generate separate finance PIN hashes locally; never transmit the plaintext PIN."""
from getpass import getpass
from hpp_pin_core import create_pin_config

pin=getpass('PIN keuangan baru (6–12 digit; berbeda dari PIN HPP): ')
if pin!=getpass('Ulangi PIN keuangan: '):raise SystemExit('PIN tidak sama.')
try:salt,digest=create_pin_config(pin)
except ValueError as exc:raise SystemExit(str(exc))
print('\nTambahkan dua baris berikut DI DALAM tabel [operations] yang sudah ada di Streamlit Secrets. Jangan commit ke GitHub.\n')
print(f'finance_pin_salt = "{salt}"')
print(f'finance_pin_hash = "{digest}"')
