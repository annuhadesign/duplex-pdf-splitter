"""Synthetic test values only. No production tariffs or credentials."""
import copy
import importlib.util
import json
import math
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from catalog import PAGE_SIZES, available, package_options, PACK_DETAIL
from production_costs import COST_KEY, get_costs, calculate_production
from pricing import PRICING_KEY, calculate_margin
from print_documents import with_special_discount, with_adjustment, build_documents
from config_migration import merge_seed
from hpp_pin_core import create_pin_config, verify_pin
import settings


def fixture():
    # Invented small figures for assertions only. Not defaults used by the app.
    config = {'simplex': 1.2, 'hardcover': 1.7, 'dp': 31,
              PRICING_KEY: {'bw_margin_pct': 33, 'c70_margin_pct': 43, 'mixed_margin_pct': 37,
                            'minimum_margin_pct': 13, 'volume_discounts_enabled': True,
                            'volume_tiers': [{'minimum': 1, 'discount': 0}, {'minimum': 10, 'discount': 7}]},
              COST_KEY: {'schema_version': 3, 'toner_a3_100': 71, 'bw_toner_per_page': 7, 'finishing': 113,
                         'rates': {s: {'Test Paper': {'paper': 9}} for s in PAGE_SIZES}}}
    costs = get_costs(config)
    cat = costs['catalog']
    for name in ('HVS 70','BP 57'):
        cat['papers'][name]['active'] = False
    cat['covers']['Test Cover'] = {'active': True, 'rates': {s: 11 for s in PAGE_SIZES},
                                   'print_rates': {s: 13 for s in PAGE_SIZES}}
    cat['laminations']['Test Lam'] = {'active': True, 'rates': {s: 17 for s in PAGE_SIZES}}
    cat['bindings']['Hard Cover'] = {'active': True, 'rates': {s: 19 for s in PAGE_SIZES},
                                     'sale_overrides': {s: None for s in PAGE_SIZES}}
    config[COST_KEY] = get_costs({COST_KEY: costs})
    return config


class PricingTests(unittest.TestCase):
    def setUp(self):
        self.config = fixture()
        settings.validate(self.config)

    def calculate(self, size='Unesco', **kw):
        return calculate_margin(self.config, size, 'Test Paper', 'Duplex (Bolak-balik)', 'Hard Cover',
                                10, 0, 100, **kw)

    def test_no_implicit_tariffs(self):
        self.assertFalse(settings.ready(settings.DEFAULT))
        self.assertIsNone(get_costs({})['finishing'])
        self.assertIsNone(get_costs({})['toner_a3_100'])
        self.assertRaises(ValueError, calculate_margin, settings.DEFAULT, 'A5', 'HVS 70', 'Duplex (Bolak-balik)', 'Soft Cover', 1, 0, 100)

    def test_legacy_bundle(self):
        r = self.calculate()
        self.assertEqual(r['production']['finishing_cost'], 113)
        self.assertAlmostEqual(r['hpp_unit'], 100*(9+7)+113)
        self.assertAlmostEqual(r['finishing'], 113/.67*1.7)

    def test_detailed_not_double_counted(self):
        r = self.calculate(cover='Test Cover',lamination='Test Lam')
        self.assertEqual(r['production']['finishing_cost'], 60)
        self.assertEqual(r['hpp_unit'], 1660)
        self.assertAlmostEqual(r['finishing'], 60/.67)
        self.assertEqual(r['finishing_price_factor'],1)
        self.assertEqual(len(r['finishing_sale_parts']),4)

    def test_per_size_and_optional_sale(self):
        row=self.config[COST_KEY]['catalog']['bindings']['Hard Cover']
        row['rates']['A4']=123
        row['sale_overrides']['A4']=456
        r=self.calculate('A4',cover='Test Cover')
        self.assertEqual(r['production']['finishing_cost'],147)
        self.assertAlmostEqual(r['finishing'],24/.67+456)
        row['sale_overrides']['A4']=1
        self.assertRaises(ValueError,settings.validate,self.config)

    def test_unavailable(self):
        row=self.config[COST_KEY]['catalog']['covers']['Test Cover']
        row['active']=False
        self.assertRaises(ValueError,self.calculate,cover='Test Cover')
        self.assertNotIn(PACK_DETAIL,package_options(get_costs(self.config),'Unesco'))
        self.assertRaises(ValueError,self.calculate,lamination='Test Lam')

    def test_coverage(self):
        r=calculate_margin(self.config,'Unesco','Test Paper','Duplex (Bolak-balik)','Hard Cover',2,2,2,
                           page_toner_pcts={1:4,2:21,3:0,4:100},color_pages_list=[1,2],
                           cover='Test Cover',lamination='Test Lam')
        self.assertEqual(r['production']['coverage_pricing_sum'],60)
        self.assertEqual(r['production']['coverage_pricing_by_page'],{1:20,2:40})
        self.assertEqual(r['production']['finishing_cost'],60)

    def test_discount_and_export(self):
        b=self.calculate(cover='Test Cover',lamination='Test Lam')
        q=with_special_discount(b,0,10,self.config['dp'])
        self.assertGreaterEqual(q['unit'],b['minimum_unit'])
        with self.assertRaisesRegex(ValueError,'tidak dapat diterapkan') as cm:
            with_special_discount(b,100,10,self.config['dp'])
        self.assertNotIn(str(b['minimum_unit']),str(cm.exception))
        receipt,invoice=build_documents(title='Test',customer='Test Buyer',version=1,size='Unesco',paper='Test Paper',
                      mode='Duplex (Bolak-balik)',binding='Hard Cover | Cover: Test Cover | Test Lam',qty=10,color=0,bw=100,
                      result=with_adjustment(q,0,self.config['dp']),dp_percent=self.config['dp'])
        self.assertIn('Cover: Test Cover',receipt)
        self.assertNotIn('HPP',receipt+invoice)
        self.assertNotIn('margin',receipt+invoice)

    def test_merge_preserves_existing_and_zero(self):
        seed=fixture()
        old={COST_KEY:{'rates':{'B5':{'Test Paper':{'paper':41}}},'bw_toner_per_page':0},'dp':0,
             PRICING_KEY:{'volume_discounts_enabled':False}}
        # Migration input follows v1 raw layout, not new catalog.
        seed[COST_KEY].pop('catalog')
        merged=merge_seed(old,seed)
        c=get_costs(merged)
        self.assertEqual(c['rates']['B5 ISO']['Test Paper']['paper'],41)
        self.assertEqual(c['rates']['B5 JIS']['Test Paper']['paper'],41)
        self.assertEqual(c['bw_toner_per_page'],0)
        self.assertEqual(merged['dp'],0)
        self.assertIs(merged[PRICING_KEY]['volume_discounts_enabled'],False)

    def test_pin_hash(self):
        salt,digest=create_pin_config('946218')
        self.assertTrue(verify_pin('946218',salt,digest))
        self.assertFalse(verify_pin('946219',salt,digest))
        self.assertFalse(verify_pin('123',salt,digest))


class _Result:
    def __init__(self, rows=()):
        self.rows=list(rows)
    def fetchone(self):
        return self.rows[0] if self.rows else None
    def fetchall(self):
        return self.rows


class FakeDatabase:
    """SQL contract stub for UI tests; not a PostgreSQL transaction/concurrency test."""
    def __init__(self):
        self.version=1
        self.data=copy.deepcopy(settings.DEFAULT)
        self.attempts={}
        self.access=[]
        self.history=[]
        self.quotes=[]
    def __enter__(self):
        return self
    def __exit__(self,*args):
        return False
    def execute(self,sql,args=()):
        if sql.startswith('CREATE TABLE') or sql.startswith('INSERT INTO litnus_settings'):
            return _Result()
        if sql.startswith('SELECT version,data FROM litnus_settings'):
            return _Result([(self.version,copy.deepcopy(self.data))])
        if sql.startswith('UPDATE litnus_settings SET version=1'):
            self.version=1
            self.data=copy.deepcopy(args[0].obj)
            return _Result()
        if sql.startswith('UPDATE litnus_settings SET version=version+1'):
            self.version+=1
            self.data=copy.deepcopy(args[0].obj)
            return _Result()
        if sql.startswith('SELECT version FROM litnus_settings'):
            return _Result([(self.version,)])
        if sql.startswith('INSERT INTO litnus_history'):
            self.history.append((str(time.time()),args[0],args[1],args[2].obj,args[3].obj))
            return _Result()
        if sql.startswith('SELECT created_at,actor,reason'):
            return _Result(self.history)
        if sql.startswith('INSERT INTO litnus_pin_attempt'):
            self.attempts.setdefault(args[0],(0,0))
            return _Result()
        if sql.startswith('SELECT attempts,until_epoch'):
            return _Result([self.attempts[args[0]]])
        if sql.startswith('SELECT extract(epoch'):
            return _Result([(time.time(),)])
        if sql.startswith('UPDATE litnus_pin_attempt'):
            tries,until,who=args
            self.attempts[who]=(tries,until)
            return _Result()
        if sql.startswith('INSERT INTO litnus_access_log'):
            self.access.append((str(time.time()),args[0],args[1]))
            return _Result()
        if sql.startswith('SELECT created_at,actor,event'):
            return _Result(self.access)
        if sql.startswith('SELECT count(*) FROM litnus_access_log'):
            return _Result([(sum(row[1]=='locktest@example.test' for row in self.access),)])
        if sql.startswith('INSERT INTO litnus_quotes'):
            qid=len(self.quotes)+1
            self.quotes.append((args[0],(qid,str(time.time()),args[1],args[2].obj,args[3],args[4])))
            return _Result([(qid,)])
        if sql.startswith('SELECT id,created_at,title,spec,total,tariff_version'):
            return _Result([row for who,row in self.quotes if who==args[0]])
        raise AssertionError(f'Unexpected SQL: {sql}')


class MockDatabaseAndAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db=FakeDatabase()
        cls.connect_patch=patch.object(settings,'connect',lambda:cls.db)
        cls.connect_patch.start()
        settings.ensure_schema.clear()
        settings.read_cached.clear()
        settings.setup()

    @classmethod
    def tearDownClass(cls):
        cls.connect_patch.stop()
        settings.ensure_schema.clear()
        settings.read_cached.clear()

    def reset_config(self,data):
        from psycopg.types.json import Jsonb
        with settings.connect() as c:
            c.execute('UPDATE litnus_settings SET version=1,data=%s WHERE id=1',(Jsonb(data),))
        settings.read_cached.clear()

    def test_db_lockout_persistent_and_account_isolated(self):
        from hpp_access import attempt
        salt,digest=create_pin_config('946218')
        for i in range(5):
            ok,seconds=attempt('sub:locktest@example.test','123456',salt,digest)
            self.assertFalse(ok)
        self.assertGreater(seconds,0)
        self.assertFalse(attempt('sub:locktest@example.test','946218',salt,digest)[0])
        self.assertTrue(attempt('sub:another@example.test','946218',salt,digest)[0])
        with settings.connect() as c:
            count=c.execute("SELECT count(*) FROM litnus_access_log WHERE actor='locktest@example.test'").fetchone()[0]
            self.assertEqual(count,5)

    def test_guest_app_and_pdf(self):
        from streamlit.testing.v1 import AppTest
        import streamlit as st, fitz
        self.reset_config(fixture())
        with patch.object(st,'user',{'is_logged_in':False}):
            at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=35)
            at.secrets['database']={'url':'fake'}
            at.session_state['workspace']='Kalkulator Cepat'
            at.run()
            self.assertFalse(at.exception)
            at.number_input(key='widget:draft:Jumlah halaman saja:bw').set_value(100).run()
            self.assertFalse(at.exception)
            self.assertNotIn('HPP / hlm',str(at.dataframe))
            at.selectbox(key='widget:draft:Jumlah halaman saja:package').select(PACK_DETAIL).run()
            self.assertFalse(at.exception)
            self.assertTrue(any(x.label=='Kertas cover' for x in at.selectbox))
            at.selectbox(key='widget:draft:Jumlah halaman saja:lamination').select('Test Lam').run()
            self.assertFalse(at.exception)
            # A tiny generated PDF in its actual session upload key.
            doc=fitz.open(); page=doc.new_page(width=439,height=652); page.insert_text((50,50),'Test PDF'); doc.new_page()
            data=doc.tobytes(); doc.close()
            at.session_state['workspace']='Deteksi Warna PDF'
            at.session_state['pdf:Analisis warna otomatis']=('sample.pdf',data)
            at.run()
            self.assertFalse(at.exception)
            at.button(key='calculate-pdf-job').click().run()
            self.assertFalse(at.exception)
            at.button(key='choose-route-bw').click().run()
            self.assertFalse(at.exception)
            self.assertFalse(any('Margin laba cetak' in x.value for x in at.markdown))

    def test_quote_history_scoped(self):
        import streamlit as st
        from quote_history import save_quote,list_quotes
        user={'is_logged_in':True,'email_verified':True,'sub':'first','email':'first@example.test'}
        with patch.object(st,'user',user):
            qid=save_quote({'title':'Saved Test','qty':2,'hpp_unit':9999},123,1)
            rows=list_quotes()
            self.assertEqual(rows[0][0],qid)
            self.assertNotIn('hpp_unit',rows[0][3])
        with patch.object(st,'user',dict(user,sub='second',email='second@example.test')):
            self.assertEqual(list_quotes(),[])

    def test_admin_pin_and_save(self):
        import streamlit as st
        from streamlit.testing.v1 import AppTest
        self.reset_config(fixture())
        salt,digest=create_pin_config('946218')
        user={'is_logged_in':True,'email_verified':True,'sub':'test-google-admin','email':'admin@example.test','name':'Test'}
        with patch.object(st,'user',user):
            at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=35)
            at.secrets['database']={'url':'fake'}
            at.secrets['admin_emails']=['admin@example.test']
            at.secrets['hpp_access']={'pin_salt':salt,'pin_hash':digest}
            at.session_state['workspace']='Admin Tarif'
            at.run()
            self.assertFalse(at.exception)
            self.assertFalse(any('Target margin Full' in x.label for x in at.number_input))
            next(x for x in at.text_input if x.label=='PIN HPP').set_value('946218')
            next(x for x in at.button if x.label=='Buka akses HPP').click().run()
            self.assertFalse(at.exception)
            self.assertTrue(any('Target margin Full' in x.label for x in at.number_input))
            next(x for x in at.text_input if x.label=='Catatan alasan perubahan tarif').set_value('Test update')
            at.run()
            next(x for x in at.button if x.label=='Simpan & Terapkan Perubahan Tarif').click().run()
            self.assertFalse(at.exception)
            with settings.connect() as c:
                version=c.execute('SELECT version FROM litnus_settings WHERE id=1').fetchone()[0]
            self.assertEqual(version,2)
            next(x for x in at.button if x.label=='Kunci kembali HPP').click().run()
            self.assertFalse(at.exception)
            self.assertFalse(any('Target margin Full' in x.label for x in at.number_input))


if __name__=='__main__':
    unittest.main(verbosity=2)
