"""V4 role, accounting, inventory and export tests with synthetic data only."""
import io,json,os,unittest,uuid
from datetime import timedelta
from unittest.mock import patch
import fitz, openpyxl, streamlit as st
from operations_core import STAGES,CANCELLED,today
from operations_roles import roles
from operations_documents import invoice_pdf,receipt_pdf
from operations_v4 import stock_qty
import operations as op,operations_v4 as v4,operations_reports as reports,settings
from test_v3 import sample


def user(email):return dict(is_logged_in=True,email_verified=True,sub='sub-'+email.split('@')[0],email=email,name='Test')


class RoleTests(unittest.TestCase):
    def test_roles_and_stock_validation(self):
        cfg={'admin_emails':['admin@example.test'],'operations':{'staff_emails':['legacy@example.test'],'marketing_emails':['m@example.test'],'production_emails':['p@example.test'],'finance_emails':['f@example.test']},'hpp_access':{'viewer_emails':['viewer@example.test']}}
        cases={'legacy':{'marketing','production'},'m':{'marketing'},'p':{'production'},'f':{'finance'},'viewer':set(),'admin':{'admin','marketing','production','finance'}}
        for name,expected in cases.items():
            with patch.object(st,'user',user(name+'@example.test')):self.assertEqual(roles(cfg),expected)
        self.assertEqual(str(stock_qty('1.125')),'1.125')
        for invalid in (1.0001,-1,float('nan')):
            with self.assertRaises(ValueError):stock_qty(invalid)


@unittest.skipUnless(os.environ.get('LITNUS_V3_TEST_DB'),'Isolated test PostgreSQL required')
class V4PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        cls.uri=os.environ['LITNUS_V3_TEST_DB'];cls.conn=patch.object(settings,'connect',lambda:psycopg.connect(cls.uri));cls.conn.start()
        cls.cfg,cls.spec,cls.result=sample();settings.ensure_schema.clear();op.schema.clear();settings.setup();op.schema()
        cls.config={'database':{'url':cls.uri},'admin_emails':['v4-admin@example.test'],'operations':{'marketing_emails':['v4-m@example.test'],'production_emails':['v4-p@example.test'],'finance_emails':['v4-f@example.test']}}
    @classmethod
    def tearDownClass(cls):cls.conn.stop();settings.ensure_schema.clear();settings.read_cached.clear();op.schema.clear()
    def setUp(self):
        self.secret=patch.object(st,'secrets');self.secret_obj=self.secret.start();self.secret_obj.to_dict.return_value=self.config;self.addCleanup(self.secret.stop)
    def as_role(self,role,pin=False):
        from contextlib import ExitStack
        stack=ExitStack();stack.enter_context(patch.object(st,'user',user(f'v4-{role}@example.test')))
        stack.enter_context(patch.object(op,'hpp_unlocked',return_value=pin and role=='admin'))
        stack.enter_context(patch.object(op,'finance_unlocked',return_value=pin and role=='f'))
        return stack
    def order(self,shipping=0,due=None):
        with self.as_role('m'):
            cid=op.save_customer({'name':'V4 '+uuid.uuid4().hex[:10],'email':'dummy@example.test'})
            spec=dict(self.spec,title='=TEST-FORMULA '+uuid.uuid4().hex[:7])
            q=op.create_quote(cid,spec,self.result,1,self.cfg['dp'],shipping,3,'DP lalu pelunasan',0,'',today()+timedelta(days=7),uuid.uuid4().hex)
            return op.convert(q,today()+timedelta(days=2),due)
    def get_order(self,i):return next(o for o in op.orders(search=f'PLO-{i:07d}') if o['id']==i)
    def test_correction_refund_and_cancel(self):
        i=self.order()
        with self.as_role('f'):
            o=self.get_order(i)
            with self.assertRaises(PermissionError):op.payment(i,o['version'],100,'Tunai','ref',uuid.uuid4().hex)
        with self.as_role('f',True):
            o=self.get_order(i);pid=op.payment(i,o['version'],100,'Tunai','ref',uuid.uuid4().hex);o=self.get_order(i)
            nonce=uuid.uuid4().hex;aid=v4.adjust_payment(i,o['version'],pid,40,'Koreksi','input salah','koreksi',nonce)
            self.assertEqual(aid,v4.adjust_payment(i,o['version'],pid,40,'Koreksi','input salah','koreksi',nonce))
            o=self.get_order(i);self.assertEqual(o['paid'],60)
            with self.assertRaises(ValueError):v4.adjust_payment(i,o['version'],pid,61,'Refund','lebih','ref',uuid.uuid4().hex)
            v4.adjust_payment(i,o['version'],pid,60,'Refund','dana kembali','refund',uuid.uuid4().hex)
            o=self.get_order(i);self.assertEqual(o['paid'],0);self.assertEqual(len(op.payments(i)),3)
        with self.as_role('admin',True):
            op.move(i,o['version'],CANCELLED,'dibatalkan setelah refund');self.assertEqual(self.get_order(i)['status'],CANCELLED)
    def test_role_projections_and_production_block(self):
        i=self.order()
        with self.as_role('p'):
            o=self.get_order(i);self.assertNotIn('paid',o);self.assertNotIn('printing',o);self.assertNotIn('unit',o);self.assertFalse(o['can_start'])
            for fn in (op.customers,op.quotes,lambda:op.dashboard(today()),lambda:v4.document_order(i)):
                with self.assertRaises(PermissionError):fn()
            with self.assertRaises(ValueError):op.move(i,o['version'],STAGES[1])
        with self.as_role('m'):
            o=self.get_order(i)
            with self.assertRaises(PermissionError):op.move(i,o['version'],STAGES[1])
            with self.assertRaises(PermissionError):v4.stock_list()
        with self.as_role('f',True):
            o=self.get_order(i);op.payment(i,o['version'],o['service'],'Tunai','ref',uuid.uuid4().hex)
            with self.assertRaises(PermissionError):op.dashboard(today())
            with self.assertRaises(PermissionError):op.quote_private(o['quote_id'])
        with self.as_role('p'):
            for stage in STAGES[1:]:o=self.get_order(i);op.move(i,o['version'],stage)
        with self.as_role('admin',True):
            o=self.get_order(i);self.assertEqual(o['status'],STAGES[-1]);v4.reopen(i,o['version'],'koreksi dibutuhkan');self.assertEqual(self.get_order(i)['status'],STAGES[-2])
    def test_stock_and_alerts(self):
        i=self.order(due=today())
        with self.as_role('p'):
            sid=v4.save_stock('Kertas uji '+uuid.uuid4().hex[:8],'Kertas isi','rim',2)
            r=next(x for x in v4.stock_list() if x['id']==sid);self.assertEqual(r['balance'],0)
            self.assertTrue(any(x['id']==sid for x in v4.stock_list(category='Kertas isi',status='Stok habis')))
            self.assertGreaterEqual(v4.stock_summary()['empty'],1)
            self.assertFalse(any(x['id']==sid for x in v4.stock_list(category='Toner')))
            n=uuid.uuid4().hex;mid=v4.stock_move(sid,r['version'],5,'Masuk','stok awal',None,n)
            self.assertEqual(mid,v4.stock_move(sid,r['version'],5,'Masuk','stok awal',None,n))
            r=next(x for x in v4.stock_list() if x['id']==sid)
            with self.assertRaises(ValueError):v4.stock_move(sid,r['version'],6,'Keluar','test',i,uuid.uuid4().hex)
            v4.stock_move(sid,r['version'],4,'Keluar','pakai',i,uuid.uuid4().hex)
            r=next(x for x in v4.stock_list() if x['id']==sid);self.assertEqual(r['balance'],1);self.assertGreaterEqual(v4.stock_summary()['low'],1);self.assertTrue(any(x['id']==sid for x in v4.stock_list(status='Stok rendah')));self.assertTrue(any(x['id']==sid for x in v4.alerts()['low']));self.assertFalse(v4.alerts()['unpaid'])
            with self.assertRaises(ValueError):v4.archive_stock(sid,r['version'],False)
        with self.as_role('m'):self.assertTrue(any(x['id']==i for x in v4.alerts()['unpaid']))
    def test_reports_pdf_and_backup(self):
        i=self.order()
        with self.as_role('f',True):
            o=self.get_order(i);op.payment(i,o['version'],10,'Tunai','fake',uuid.uuid4().hex);order,ledger=v4.document_order(i)
            for blob,token in [(invoice_pdf(order,ledger),'PLI-'),(receipt_pdf(order,ledger[0],ledger),'PLR-')]:
                with fitz.open(stream=blob,filetype='pdf') as d:
                    content=''.join(p.get_text() for p in d);self.assertIn(token,content);self.assertNotIn('HPP',content)
            with self.assertRaises(PermissionError):reports.backup_json()
        with self.as_role('admin',True):
            v4.set_target(today(),'v4-m@example.test',123456);data=reports.report_xlsx(today())
            wb=openpyxl.load_workbook(io.BytesIO(data));self.assertIn('Ledger',wb.sheetnames)
            self.assertTrue(any(c.value and isinstance(c.value,str) and c.value.startswith('=TEST-FORMULA') and c.data_type=='s' for row in wb['Pesanan'] for c in row))
            backup=json.loads(reports.backup_json());self.assertIn('litnus_v4_adjustments',backup['tables']);self.assertNotIn('litnus_pin_attempt',backup['tables']);self.assertNotIn('pin_hash',backup)
            settings.ensure_schema.clear();op.schema.clear();op.schema();self.assertEqual(self.get_order(i)['paid'],10)
        with self.as_role('m'):
            rows=v4.marketing(today());self.assertEqual(len(rows),1);self.assertEqual(rows[0]['target'],123456)
            with self.assertRaises(PermissionError):v4.marketing(today(),True)
