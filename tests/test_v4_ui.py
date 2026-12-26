import os,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from datetime import timedelta
import streamlit as st
from streamlit.testing.v1 import AppTest
from psycopg.types.json import Jsonb
import settings,operations as op
from operations_core import today
from test_v3 import sample
from test_v4 import user
from hpp_pin_core import create_pin_config

@unittest.skipUnless(os.environ.get('LITNUS_V3_TEST_DB'),'Isolated PostgreSQL required')
class V4AppTests(unittest.TestCase):
    def test_roles_stock_finance_pin_and_reports(self):
        import psycopg
        uri=os.environ['LITNUS_V3_TEST_DB'];app=str(Path(__file__).resolve().parents[1]/'app.py');cfg,spec,base=sample()
        fs,fh=create_pin_config('916283');hs,hh=create_pin_config('748392')
        ops={'marketing_emails':['ui4-m@example.test'],'production_emails':['ui4-p@example.test'],'finance_emails':['ui4-f@example.test'],'finance_pin_salt':fs,'finance_pin_hash':fh}
        secret={'operations':ops,'admin_emails':['ui4-a@example.test'],'database':{'url':uri},'hpp_access':{'pin_salt':hs,'pin_hash':hh}}
        def app_for(email):
            a=AppTest.from_file(app,default_timeout=40)
            for k,v in secret.items():a.secrets[k]=v
            a.session_state['workspace']='Operasional';a.run();self.assertFalse(a.error);self.assertFalse(a.exception);return a
        with patch.object(settings,'connect',lambda:psycopg.connect(uri)):
            settings.ensure_schema.clear();settings.read_cached.clear();op.schema.clear();settings.setup();op.schema()
            with settings.connect() as c:c.execute('UPDATE litnus_settings SET data=%s WHERE id=1',(Jsonb(cfg),))
            settings.read_cached.clear()
            with patch.object(st,'user',user('ui4-m@example.test')),patch.object(st,'secrets') as sec:
                sec.to_dict.return_value=secret
                cid=op.save_customer({'name':'UI4 customer '+uuid.uuid4().hex[:6]});qid=op.create_quote(cid,spec,base,1,cfg['dp'],0,0,'DP lalu pelunasan',0,'',today()+timedelta(days=7),uuid.uuid4().hex);oid=op.convert(qid,None)
            with patch.object(st,'user',user('ui4-p@example.test')):
                a=app_for('ui4-p@example.test');self.assertNotIn('Pelanggan',a.radio(key='operations-section').options);self.assertNotIn('Dashboard',a.radio(key='operations-section').options)
                self.assertFalse(any(m.label=='Bayar neto' for m in a.metric))
                a.radio(key='operations-section').set_value('Stok').run();self.assertFalse(a.error);self.assertFalse(a.exception)
                a.selectbox(key='stock-pick').select(None).run();next(x for x in a.text_input if x.label=='Nama bahan *').set_value('UI4 kertas '+uuid.uuid4().hex[:5]);next(x for x in a.text_input if x.label.startswith('Satuan (')).set_value('rim');next(x for x in a.button if x.label=='Simpan bahan').click().run();self.assertFalse(a.error);self.assertFalse(a.exception)
            with patch.object(st,'user',user('ui4-f@example.test')):
                a=app_for('ui4-f@example.test');self.assertNotIn('Pelanggan',a.radio(key='operations-section').options);self.assertFalse(any(x.label=='Catat pembayaran' for x in a.button))
                a.selectbox(key='order-select').select(oid).run();self.assertFalse(a.error)
                next(x for x in a.text_input if x.label=='PIN keuangan').set_value('916283');next(x for x in a.button if x.label=='Buka akses keuangan').click().run();self.assertFalse(a.error);self.assertFalse(a.exception)
                self.assertTrue(any(x.label=='Catat pembayaran' for x in a.button));self.assertFalse(any(x.label=='PIN HPP' for x in a.text_input))
                next(x for x in a.number_input if x.label=='Pembayaran diterima (Rp)').set_value(100);next(x for x in a.text_input if x.label=='Referensi transaksi (wajib)').set_value('test-ui');next(x for x in a.checkbox if x.label.startswith('Dana benar-benar diterima')).check();next(x for x in a.button if x.label=='Catat pembayaran').click().run();self.assertFalse(a.error);self.assertFalse(a.exception)
                self.assertTrue(any(x.label=='Catat koreksi/refund' for x in a.button));next(x for x in a.button if x.label=='Kunci akses keuangan').click().run();self.assertFalse(any(x.label=='Catat pembayaran' for x in a.button))
            with patch.object(st,'user',user('ui4-a@example.test')):
                a=app_for('ui4-a@example.test');a.radio(key='operations-section').set_value('Laporan').run();self.assertFalse(a.error);self.assertFalse(any(x.label=='Siapkan backup JSON' for x in a.button))
                next(x for x in a.text_input if x.label=='PIN HPP').set_value('748392');next(x for x in a.button if x.label=='Buka akses HPP').click().run();self.assertFalse(a.error);self.assertTrue(any(x.label=='Siapkan laporan Excel' for x in a.button));next(x for x in a.button if x.label=='Siapkan laporan Excel').click().run();self.assertFalse(a.error);self.assertFalse(a.exception)
        settings.ensure_schema.clear();settings.read_cached.clear();op.schema.clear()
