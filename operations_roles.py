"""Role checks for V4, with finance PIN separate from HPP PIN."""
import hashlib,time
import streamlit as st
from hpp_access import identity,hpp_unlocked,render_hpp_gate,attempt,TTL_SECONDS
from hpp_pin_core import config_valid
from quote_history import account

ROLE_KEYS={'marketing':'marketing_emails','production':'production_emails','finance':'finance_emails'}
FIN_KEY='litnus:finance_unlock'


def emails(values):
    return {x.strip().lower() for x in values if isinstance(x,str)} if isinstance(values,(list,tuple)) else set()


def roles(config=None):
    cfg=st.secrets.to_dict() if config is None else config
    who=account()
    if not who:return set()
    if identity(cfg,admin_only=True):return {'admin','marketing','production','finance'}
    email=st.user.get('email','').strip().lower();section=cfg.get('operations',{})
    result={r for r,k in ROLE_KEYS.items() if email in emails(section.get(k,[]))}
    if email in emails(section.get('staff_emails',[])):result.update(('marketing','production'))
    return result


def actor(config=None):
    return account() if roles(config) else None


def can(role,config=None):return role in roles(config)


def _finance_config(cfg):
    d=cfg.get('operations',{});salt,digest=d.get('finance_pin_salt',''),d.get('finance_pin_hash','')
    if not config_valid(salt,digest):return None
    return salt,digest,hashlib.sha256((salt+':'+digest).encode()).hexdigest()


def finance_unlocked(config):
    rs=roles(config)
    if 'admin' in rs:return hpp_unlocked(config,admin_only=True)
    who=account();p=_finance_config(config);state=st.session_state.get(FIN_KEY)
    if 'finance' in rs and who and p and isinstance(state,tuple) and len(state)==3 and state[:2]==(who,p[2]) and state[2]>time.monotonic():return True
    st.session_state.pop(FIN_KEY,None)
    return False


def lock_finance():st.session_state.pop(FIN_KEY,None)


@st.fragment(run_every=5)
def monitor_finance(config):
    if not finance_unlocked(config):st.rerun()


def render_finance_gate(config,key):
    rs=roles(config)
    if 'admin' in rs:return render_hpp_gate(config,key,admin_only=True)
    if 'finance' not in rs:return False
    p=_finance_config(config)
    if not p:
        st.warning('PIN khusus keuangan belum dikonfigurasi oleh admin.');return False
    if finance_unlocked(config):
        if st.button('Kunci akses keuangan',key=f'{key}:lock',use_container_width=True):lock_finance();st.rerun()
        return True
    st.caption('Keuangan memerlukan PIN terpisah (berlaku 10 menit). PIN ini tidak membuka HPP.')
    with st.form(f'{key}:finance-pin',clear_on_submit=True):
        pin=st.text_input('PIN keuangan',type='password',max_chars=12)
        submit=st.form_submit_button('Buka akses keuangan',type='primary',use_container_width=True)
    if submit:
        try:ok,remaining=attempt('finance:'+account(),pin,p[0],p[1])
        except Exception:st.error('Verifikasi PIN belum tersedia.');return False
        if ok:
            st.session_state[FIN_KEY]=(account(),p[2],time.monotonic()+TTL_SECONDS);st.rerun()
        st.error(f'Akses terkunci {((remaining+59)//60)} menit.' if remaining else 'PIN keuangan salah.')
    return False
