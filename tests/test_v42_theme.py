import unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest

ROOT=Path(__file__).resolve().parents[1]


def preview_customers():
    import streamlit as st
    from unittest.mock import patch
    from operations_ui import customer_view
    def fake_records(search='', include_archived=False, limit=200):
        if st.session_state.get('archived_fixture') and include_archived and not search:
            return [dict(id=1,name='Nama Uji',company='',phone='',email='',active=False,version=1)]
        return []
    with patch('operations_ui.op.customers',side_effect=fake_records):
        customer_view()


class ThemeTests(unittest.TestCase):
    def test_no_global_override(self):
        css=(ROOT/'operations_theme.css').read_text()
        for marker in ['.stApp', '.block-container', '.st-key-canvas_', 'stAppViewContainer', ':root', '.topbar-wrap']:
            self.assertNotIn(marker,css)
        self.assertEqual(css.count('{'),css.count('}'))
        app=(ROOT/'app.py').read_text()
        self.assertNotIn('ops-topbar',app)
        self.assertNotIn("if screen != 'Operasional':",app)
        self.assertIn("render_quote_card(screen, compact=True)",app)

    def test_empty_customer_flow(self):
        at=AppTest.from_function(preview_customers).run()
        self.assertFalse(at.exception)
        self.assertTrue(any('Belum ada pelanggan' in x.value for x in at.markdown))
        self.assertFalse(at.text_input)
        at.button(key='crm-add').click().run()
        self.assertTrue(any(x.label=='Nama pelanggan *' for x in at.text_input))
        at.button(key='crm-add-cancel').click().run()
        self.assertFalse(at.text_input)
        self.assertFalse(at.exception)

    def test_archived_and_search(self):
        at=AppTest.from_function(preview_customers)
        at.session_state['archived_fixture']=True
        at.run()
        at.checkbox(key='crm-archived').check().run()
        self.assertEqual(len(at.dataframe),1)
        at.text_input(key='crm-search').set_value('lain').run()
        self.assertFalse(at.dataframe)
        self.assertTrue(at.info)
        self.assertFalse(at.exception)
