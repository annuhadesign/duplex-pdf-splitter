import os, unittest, uuid
from pathlib import Path
from unittest.mock import patch
import streamlit as st
import settings, operations as op
from streamlit.testing.v1 import AppTest
from psycopg.types.json import Jsonb
from test_v2 import fixture
from hpp_pin_core import create_pin_config

@unittest.skipUnless(os.environ.get('LITNUS_V3_TEST_DB'),'Isolated PostgreSQL required')
class V3AppTests(unittest.TestCase):
    def test_app_workflow(self):
        import psycopg
        uri=os.environ['LITNUS_V3_TEST_DB'];app=str(Path(__file__).resolve().parents[1]/'app.py')
        cfg=fixture();salt,digest=create_pin_config('834921')
        staff=dict(is_logged_in=True,email_verified=True,sub='ui-staff',email='ui-staff@example.test',name='Staf UI')
        admin=dict(is_logged_in=True,email_verified=True,sub='ui-admin',email='ui-admin@example.test',name='Admin UI')
        with patch.object(settings,'connect',lambda:psycopg.connect(uri)):
            settings.ensure_schema.clear();settings.read_cached.clear();op.schema.clear();settings.setup();op.schema()
            with settings.connect() as c:c.execute('UPDATE litnus_settings SET data=%s WHERE id=1',(Jsonb(cfg),))
            settings.read_cached.clear()
            at=AppTest.from_file(app,default_timeout=40)
            at.secrets['database']={'url':uri};at.secrets['operations']={'staff_emails':[staff['email']]};at.secrets['admin_emails']=[admin['email']];at.secrets['hpp_access']={'pin_salt':salt,'pin_hash':digest}
            with patch.object(st,'user',staff):
                at.session_state['workspace']='Operasional';at.run();self.assertFalse(at.exception);self.assertFalse(at.error)
                at.button(key='crm-add').click().run()
                next(w for w in at.text_input if w.label=='Nama pelanggan *').set_value('AppTest '+uuid.uuid4().hex[:7]);next(w for w in at.button if w.label=='Simpan pelanggan').click().run();self.assertFalse(at.error);self.assertFalse(at.exception)
                # Actual calculator result and staff forms must render with actual database.
                at.session_state['workspace']='Kalkulator Cepat';at.run();at.number_input(key='widget:draft:Jumlah halaman saja:bw').set_value(100).run();self.assertFalse(at.error);self.assertFalse(at.exception)
                self.assertTrue(any(w.label=='Simpan penawaran resmi' for w in at.button))
                next(w for w in at.button if w.label=='Simpan penawaran resmi').click().run();self.assertFalse(at.error);self.assertFalse(at.exception);self.assertTrue(any('PLQ-' in w.value for w in at.success))
                at.session_state['workspace']='Operasional';at.run();at.button(key='ops-nav:Penawaran').click().run();self.assertFalse(at.error);self.assertFalse(at.exception)
                at.selectbox(key='quote-select').select(at.selectbox(key='quote-select').options[0]).run()
                self.assertFalse(at.error);self.assertFalse(at.exception);self.assertFalse(any(w.label=='PIN HPP' for w in at.text_input))
            with patch.object(st,'user',admin):
                at.run();at.button(key='ops-nav:Dashboard').click().run();self.assertFalse(at.error);self.assertFalse(at.exception)
                self.assertFalse(any('HPP cetak snapshot'==w.label for w in at.metric))
                next(w for w in at.text_input if w.label=='PIN HPP').set_value('834921');next(w for w in at.button if w.label=='Buka akses HPP').click().run();self.assertFalse(at.error);self.assertFalse(at.exception)
                self.assertTrue(any('HPP cetak snapshot'==w.label for w in at.metric))
                next(w for w in at.button if w.label=='Kunci kembali HPP').click().run();self.assertFalse(any('HPP cetak snapshot'==w.label for w in at.metric))
            with patch.object(st,'user',dict(is_logged_in=False)):
                at.session_state['workspace']='Operasional';at.run();self.assertFalse(at.exception);self.assertFalse(any(w.key=='btn_operations' for w in at.button))
        settings.ensure_schema.clear();settings.read_cached.clear();op.schema.clear()
