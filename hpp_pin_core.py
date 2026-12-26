"""Server-side PIN validation; no Streamlit dependency."""
import hashlib
import hmac
import re
import secrets

PIN_PATTERN = r"[0-9]{6,12}"


def valid_pin(pin):
    return isinstance(pin, str) and re.fullmatch(PIN_PATTERN, pin) is not None


def digest_pin(pin, salt_hex):
    return hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt_hex),
                          n=2**14, r=8, p=1, dklen=32).hex()


def create_pin_config(pin):
    if not valid_pin(pin):
        raise ValueError("PIN harus 6–12 digit angka.")
    salt = secrets.token_hex(16)
    return salt, digest_pin(pin, salt)


def config_valid(salt_hex, digest):
    return (isinstance(salt_hex, str) and isinstance(digest, str)
            and re.fullmatch(r"[0-9a-fA-F]{32}", salt_hex) is not None
            and re.fullmatch(r"[0-9a-fA-F]{64}", digest) is not None)


def verify_pin(pin, salt_hex, digest):
    if not valid_pin(pin) or not config_valid(salt_hex, digest):
        return False
    return hmac.compare_digest(digest_pin(pin, salt_hex), digest.lower())

