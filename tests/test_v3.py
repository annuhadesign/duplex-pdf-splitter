"""Synthetic V3 tests; optional PostgreSQL integration uses ONLY an isolated test URI."""
import os, unittest, tempfile, uuid
from datetime import datetime,timedelta
from decimal import Decimal
from unittest.mock import patch
import fitz
import streamlit as st
from operations_core import *
from official_quote import quote_pdf
import operations as op
import settings
from test_v2 import fixture
from print_documents import with_special_discount,with_adjustment
from pricing import calculate_margin


def sample():
    cfg=fixture();r=calculate_margin(cfg,'A5','Test Paper','Duplex (Bolak-balik)','Hard Cover',10,0,100)
    r=with_adjustment(with_special_discount(r,0,10,cfg['dp']),13,cfg['dp'])
    spec=dict(title='Buku Pengujian',size='A5',paper='Test Paper',mode='Duplex (Bolak-balik)',binding='Hard Cover',qty=10,color=0,bw=100,hpp_total=12345)
    return cfg,spec,r


class V3CoreTests(unittest.TestCase):
    def test_snapshot_and_discount(self):
        cfg,spec,r=sample();safe,b=freeze(spec,r,cfg['dp'],0,11,'DP lalu pelunasan')
        self.assertNotIn('hpp_total',safe)
        self.assertEqual(final_price(b,0)['printing'],r['subtotal'])
        self.assertEqual(final_price(b,0)['total'],r['subtotal']+24)
        self.assertEqual(b['hpp_total'],Decimal(str(r['hpp_unit']))*10)
        with self.assertRaises(ValueError):final_price(b,100)
        with self.assertRaises(ValueError):percentage(float('nan'))
        with self.assertRaises(ValueError):amount(-1)
    def test_order_gates(self):
        kw=dict(minimum_dp=20,service=100,shipping=None,payment_scheme='DP lalu pelunasan')
        with self.assertRaises(ValueError):next_status(STAGES[0],STAGES[1],paid=19,**kw)
        self.assertEqual(next_status(STAGES[0],STAGES[1],paid=20,**kw),STAGES[1])
        with self.assertRaises(ValueError):next_status(STAGES[-2],STAGES[-1],paid=100,**kw)
        kw['shipping']=0
        self.assertEqual(next_status(STAGES[-2],STAGES[-1],paid=100,**kw),STAGES[-1])
    def test_pdf_and_pagination(self):
        q=dict(id=5,status='Disetujui',unit=100,printing=1000,total=1000,minimum_dp=500,approved_discount=0,qty=10,shipping=None,adjustment=0,extra=0,created_at=datetime.now(JAKARTA),valid_until=today()+timedelta(days=14),customer={'name':'Uji pelanggan','address':'Alamat test'},spec={'title':'Buku Test','size':'A5','paper':'Test Paper','bw':100,'notes':'Teks pengujian panjang '*100},payment_scheme='DP lalu pelunasan',hpp_total=99887766,min_unit=88776655)
        with fitz.open(stream=quote_pdf(q),filetype='pdf') as pdf:
            content=''.join(p.get_text() for p in pdf)
            self.assertIn('PLQ-0000005',content);self.assertIn('Ongkir',content);self.assertNotIn('99887766',content);self.assertNotIn('HPP',content)
            self.assertGreaterEqual(len(pdf),2)
        q['status']='Menunggu persetujuan'
        with self.assertRaises(ValueError):quote_pdf(q)
    def test_allowlist(self):
        config={'admin_emails':['admin@example.test'],'operations':{'staff_emails':['staff@example.test']},'hpp_access':{'viewer_emails':['viewer@example.test']}}
        for email,expected in [('admin@example.test',True),('staff@example.test',True),('viewer@example.test',False),('guest@example.test',False)]:
            with patch.object(st,'user',dict(is_logged_in=True,email_verified=True,email=email,sub='sub')):
                self.assertEqual(bool(op.actor(config)),expected)
        with patch.object(st,'user',dict(is_logged_in=True,email_verified=False,email='staff@example.test',sub='sub')):
            self.assertFalse(op.actor(config))


@unittest.skipUnless(os.environ.get('LITNUS_V3_TEST_DB'),'PostgreSQL integration needs isolated test DB URI')
class V3PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        cls.uri=os.environ['LITNUS_V3_TEST_DB']; cls.cfg,cls.spec,cls.r=sample()
        cls.conn=patch.object(settings,'connect',lambda:psycopg.connect(cls.uri));cls.conn.start()
        # Tests never DROP data or alter a production DB. Supply fresh isolated database only.
        settings.ensure_schema.clear();op.schema.clear();settings.setup();op.schema()
        cls.user=dict(is_logged_in=True,email_verified=True,email='staff@example.test',sub='staff',name='Test Staff')
        cls.admin=dict(is_logged_in=True,email_verified=True,email='admin@example.test',sub='admin',name='Test Admin')
        cls.config={'database':{'url':cls.uri},'admin_emails':['admin@example.test'],'operations':{'staff_emails':['staff@example.test']}}
    @classmethod
    def tearDownClass(cls):cls.conn.stop();settings.ensure_schema.clear();op.schema.clear()
    def setUp(self):
        self.user_patch=patch.object(st,'user',self.user);self.user_patch.start()
        self.secret=patch.object(st,'secrets');self.secret_obj=self.secret.start();self.secret_obj.to_dict.return_value=self.config
        self.addCleanup(self.user_patch.stop);self.addCleanup(self.secret.stop)
        self.cid=op.save_customer({'name':'Customer '+uuid.uuid4().hex[:8],'email':'test@example.test'})
    def create(self,requested=0,shipping=0,nonce=None,version=1):
        return op.create_quote(self.cid,self.spec,self.r,version,self.cfg['dp'],shipping,11,'DP lalu pelunasan',requested,'Alasan' if requested else '',today()+timedelta(days=10),nonce or uuid.uuid4().hex)
    def finance(self):
        from contextlib import ExitStack
        stack=ExitStack();stack.enter_context(patch.object(st,'user',self.admin));stack.enter_context(patch.object(op,'hpp_unlocked',return_value=True));return stack
    def test_full_workflow(self):
        nonce=uuid.uuid4().hex;i=self.create(nonce=nonce);self.assertEqual(i,self.create(nonce=nonce))
        q=next(q for q in op.quotes() if q['id']==i);self.assertNotIn('hpp_total',q);self.assertNotIn('min_unit',q)
        oid=op.convert(i,today()+timedelta(days=5));self.assertEqual(oid,op.convert(i,None));o=next(o for o in op.orders() if o['id']==oid);self.assertNotIn('hpp_total',o)
        with self.assertRaises(PermissionError):op.payment(oid,o['version'],1,'Tunai','test',uuid.uuid4().hex)
        with self.assertRaises(ValueError):op.move(oid,o['version'],STAGES[1])
        with self.finance():
            n=uuid.uuid4().hex;p=op.payment(oid,o['version'],o['service'],'Tunai','test',n);self.assertEqual(p,op.payment(oid,o['version'],o['service'],'Tunai','test',n))
        for stage in STAGES[1:]:
            o=next(o for o in op.orders() if o['id']==oid);op.move(oid,o['version'],stage)
        with self.finance():
            d=op.dashboard(today());self.assertGreater(d['cohort']['printing'],0);self.assertGreater(d['cash'],0);self.assertGreater(d['completed']['count'],0)
    def test_discount_pending_and_approval(self):
        i=self.create(requested=100)
        with self.assertRaises(ValueError):op.convert(i,None)
        with self.assertRaises(PermissionError):op.decide(i,True,0,'test')
        with self.finance():
            with self.assertRaises(ValueError):op.decide(i,True,100,'test')
            op.decide(i,True,0,'Disetujui tanpa diskon')
        q=next(q for q in op.quotes() if q['id']==i);self.assertEqual(q['status'],'Disetujui');self.assertEqual(q['approved_discount'],0)
    def test_payment_locking_and_unknown_shipping(self):
        i=self.create(shipping=None);oid=op.convert(i,None);o=next(o for o in op.orders() if o['id']==oid)
        op.confirm_shipping(oid,o['version'],0)
        with self.assertRaises(ValueError):op.confirm_shipping(oid,o['version'],10)
        o=next(o for o in op.orders() if o['id']==oid)
        with self.finance():
            with self.assertRaises(ValueError):op.payment(oid,o['version'],o['service']+1,'Tunai','test',uuid.uuid4().hex)
        with self.assertRaises(ValueError):self.create(version=999)
    def test_customer_archive_and_guest(self):
        c=next(c for c in op.customers() if c['id']==self.cid)
        op.set_customer_active(self.cid,c['version'],False)
        with self.assertRaises(ValueError):self.create()
        with patch.object(st,'user',dict(is_logged_in=False)):
            for fn in (op.customers,op.quotes,op.orders,lambda:op.dashboard(today())):
                with self.assertRaises(PermissionError):fn()
