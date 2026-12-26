"""Google allowlist + PIN, session-local unlock, persistent attempt throttling/audit."""
import hashlib
import time
import streamlit as st
from hpp_pin_core import config_valid, verify_pin

UNLOCK_KEY = 'litnus:hpp_unlock'
TTL_SECONDS = 600
MAX_ATTEMPTS = 5
LOCK_SECONDS = 900


def identity(config, admin_only=False):
    user = st.user
    if not user.get('is_logged_in', False) or user.get('email_verified') is not True:
        return None
    email, subject = user.get('email', ''), user.get('sub', '')
    if not isinstance(email, str) or not isinstance(subject, str) or not email or not subject:
        return None
    exp = user.get('exp')
    if exp is not None:
        try:
            if float(exp) <= time.time():
                return None
        except (TypeError, ValueError):
            return None
    admins = {e.strip().lower() for e in config.get('admin_emails', []) if isinstance(e, str)}
    viewers = {e.strip().lower() for e in config.get('hpp_access', {}).get('viewer_emails', []) if isinstance(e, str)}
    if email.strip().lower() not in (admins if admin_only else admins | viewers):
        return None
    return subject + ':' + email.strip().lower()


def _pin_config(config):
    hpp = config.get('hpp_access', {})
    salt, digest = hpp.get('pin_salt', ''), hpp.get('pin_hash', '')
    if not config_valid(salt, digest):
        return None
    return salt, digest, hashlib.sha256((salt + ':' + digest).encode()).hexdigest()


def hpp_unlocked(config, admin_only=False):
    who, p = identity(config, admin_only), _pin_config(config)
    state = st.session_state.get(UNLOCK_KEY)
    if who and p and isinstance(state, tuple) and len(state) == 3 and state[:2] == (who, p[2]) and state[2] > time.monotonic():
        return True
    if not admin_only or not identity(config):
        st.session_state.pop(UNLOCK_KEY, None)
    return False


def audit(who, event):
    if not who:
        return
    from settings import connect
    with connect() as c:
        c.execute('INSERT INTO litnus_access_log(actor,event) VALUES (%s,%s)', (who.split(':', 1)[-1], event))


def lock_hpp(config, event='lock'):
    state = st.session_state.pop(UNLOCK_KEY, None)
    if state:
        try:
            audit(identity(config), event)
        except Exception:
            # Lock must still occur even if audit is temporarily unavailable.
            pass


def attempt(who, pin, salt, digest):
    """A row lock gives all sessions/workers the same rate limit."""
    from settings import connect
    with connect() as c:
        c.execute('INSERT INTO litnus_pin_attempt(actor,attempts,until_epoch) VALUES (%s,0,0) ON CONFLICT DO NOTHING', (who,))
        tries, until = c.execute('SELECT attempts,until_epoch FROM litnus_pin_attempt WHERE actor=%s FOR UPDATE', (who,)).fetchone()
        now = c.execute('SELECT extract(epoch from clock_timestamp())').fetchone()[0]
        if until <= now:
            tries = 0
        if tries >= MAX_ATTEMPTS:
            return False, max(1, int(until-now)+1)
        ok = verify_pin(pin, salt, digest)
        tries = 0 if ok else tries + 1
        c.execute('UPDATE litnus_pin_attempt SET attempts=%s,until_epoch=%s WHERE actor=%s',
                  (tries, 0 if ok else now+LOCK_SECONDS, who))
        c.execute('INSERT INTO litnus_access_log(actor,event) VALUES (%s,%s)',
                  (who.split(':',1)[-1], 'unlock' if ok else 'blocked' if tries >= MAX_ATTEMPTS else 'failed'))
        return ok, LOCK_SECONDS if tries >= MAX_ATTEMPTS else 0


@st.fragment(run_every=5)
def monitor_hpp_access(config):
    if not hpp_unlocked(config):
        st.rerun()


def render_hpp_gate(config, key, admin_only=False):
    who = identity(config, admin_only)
    if not who:
        st.info('HPP hanya untuk akun Google yang diizinkan.')
        if not st.user.get('is_logged_in', False) and 'auth' in config:
            if st.button('Masuk dengan Google', key=f'{key}:google', use_container_width=True):
                st.login()
        return False
    p = _pin_config(config)
    if not p:
        st.warning('PIN HPP belum dikonfigurasi. Hubungi admin.')
        return False
    if 'database' not in config:
        st.warning('Database keamanan belum tersedia.')
        return False
    if hpp_unlocked(config, admin_only):
        if st.button('Kunci kembali HPP', key=f'{key}:lock', use_container_width=True):
            lock_hpp(config)
            st.rerun()
        return True
    st.caption('Data internal. Masukkan PIN untuk membukanya selama 10 menit.')
    with st.form(f'{key}:pin', clear_on_submit=True):
        pin = st.text_input('PIN HPP', type='password', max_chars=12)
        submitted = st.form_submit_button('Buka akses HPP', use_container_width=True, type='primary')
    if submitted:
        try:
            ok, remaining = attempt(who, pin, p[0], p[1])
        except Exception:
            st.error('Verifikasi PIN belum tersedia. Hubungi admin.')
            return False
        if ok:
            st.session_state[UNLOCK_KEY] = (who, p[2], time.monotonic() + TTL_SECONDS)
            st.rerun()
        if remaining:
            st.error(f'Akses terkunci sementara. Coba lagi sekitar {(remaining+59)//60} menit.')
        else:
            st.error('PIN salah.')
    return False
