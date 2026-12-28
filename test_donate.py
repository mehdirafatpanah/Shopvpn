import json, unittest
from pathlib import Path
from unittest.mock import patch
import donate, donate_sync as s

class Tests(unittest.TestCase):
    def setUp(self):
        self.d=json.loads(Path('donate.json').read_text())
        self.now='2026-01-01T00:00:00Z'
        self.p=dict(payment_id=1,created_at=self.now,payment_status='finished',price_amount='3.50',price_currency='usd')
    def sync(self,*rows):
        return donate.parse(json.dumps(s.reconcile(self.d,rows,self.now)))
    def test_duplicate(self):
        self.assertEqual(self.sync(self.p,self.p)['raised'],3.5)
        self.assertTrue(self.sync(self.p)['donate_url'].startswith('https://nowpayments.io/donation'))
    def test_refund(self):
        self.sync(self.p)
        for status in ['partially_paid','failed','refunded','waiting']:
            self.assertEqual(self.sync(dict(self.p,payment_status=status))['raised'],0)
    def test_reset(self):
        self.sync(self.p)
        self.now='2026-01-02T00:00:00Z'
        self.d['campaign_id']='new'
        self.assertEqual(self.sync(self.p)['raised'],0)
    @patch.dict('os.environ',DONATIONS_ONLY='yes',NOWPAYMENTS_API_KEY='test',NP_EMAIL='a@b.c',NP_PASSWORD='x')
    def test_pages(self):
        with patch.object(s,'api',side_effect=[dict(token='t'),dict(total=2,data=[self.p]),dict(total=2,data=[dict(self.p,payment_id=2)])]):
            self.assertEqual(self.sync(*s.payments())['raised'],7)
