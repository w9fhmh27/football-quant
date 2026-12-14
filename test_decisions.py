"""Offline verification of the pre-match and post-match lifecycle."""
from decision import assess,Engine,parse,CODES
from review import final,record,totals
import json,gzip,os,copy,tempfile,unittest
from pathlib import Path

class Checks(unittest.TestCase):
    def setUp(self):
        self.t='2026-12-14T04:00:00+00:00'
        self.d=assess([.60,.22,.18],[.57,.23,.20],[2,3,4],[.01,0,-.01])
        from layer2_model.quant_baseline import power_devig
        self.d['market']=power_devig(*self.d['odds'])
        self.g=dict(id='101',home='Home',away='Away',home_id='A',away_id='B',league='eng.1',teams=['H','A'],
                    kick='2026-12-14T15:00:00Z',opening={},current={},book='test',decision=self.d)
        self.c=dict(date=self.g['kick'],status=dict(type=dict(completed=True,name='STATUS_FULL_TIME')),
                    competitors=[dict(team=dict(id='A'),score='2',homeAway='home'),dict(team=dict(id='B'),score='1',homeAway='away')])
        self.doc=dict(header=dict(id='101',competitions=[self.c]));self.now=parse('2026-12-14T17:00:00Z')
    def test_threshold_and_hold(self):
        self.assertEqual(self.d['pick'],0)
        self.assertEqual(self.d['threshold'],1.80)
        self.assertIsNone(assess([.60,.22,.18],[.57,.23,.20],[2,3,4],[-.04,.02,.02])['pick'])
        self.assertIsNone(assess([.60,.22,.18],[.49,.30,.21],[2,3,4],[0,0,0])['pick'])
    def test_freeze_and_replay(self):
        ledger={};record(ledger,self.g,self.t)
        later=copy.deepcopy(self.g);later['decision']['pick']=None
        record(ledger,later,'2026-12-14T05:00:00Z');self.assertEqual(ledger['101']['asof'],self.t)
        settled={}
        for _ in range(2):settled['101']=final(ledger['101'],self.doc,self.now)
        s,_=totals(ledger,settled);self.assertEqual((s['settled'],s['profit'],s['hit']),(1,1.,1.))
        self.c['competitors'][0]['score']='0';settled['101']=final(ledger['101'],self.doc,self.now)
        self.assertEqual(totals(ledger,settled)[0]['profit'],-1)
    def test_real_saved_probabilities(self):
        # Score an isolated copy. Never modify a published forecast or actual result.
        p=Path('monitor/forecasts.json')
        if not p.exists():self.skipTest('No archived predictions yet')
        available={k:m for k,m in json.loads(p.read_text()).items() if 'probs' in m['decision']}
        if not available:self.skipTest('Nothing priced yet')
        for outcome in range(3):
            results={k:dict(outcome=outcome,score=[(1,0),(0,0),(0,1)][outcome]) for k in available}
            s,_=totals(available,results)
            self.assertEqual(s['scored'],len(available))
            self.assertEqual(s['settled'],sum(m['decision']['pick'] is not None for m in available.values()))
    def test_invalid_results(self):
        m=dict(self.g,asof=self.t);self.c['status']['type']['completed']=False
        self.assertIsNone(final(m,self.doc,self.now));self.c['status']['type']['name']='STATUS_POSTPONED'
        self.assertIn('void',final(m,self.doc,self.now));self.c['status']['type']=dict(completed=True,name='STATUS_FULL_TIME')
        self.c['competitors'][0]['team']['id']='C'
        with self.assertRaises(ValueError):final(m,self.doc,self.now)
    def test_data_quality(self):
        engine=Engine({});m=dict(self.g,home_id='105',away_id='3263',league='ita.1')
        self.assertIsNone(engine.evaluate(m,parse(self.t))['pick'])
        m['current']=dict(h=1.80,d=3.75,a=3.95);m['opening']=dict(h=1.74,d=3.60,a=4.0)
        d=engine.evaluate(m,parse(self.t));self.assertEqual(d['status'],'观望');self.assertAlmostEqual(sum(d['probs']),1.)
        self.assertLess(d['through'],'2026-12-14');self.assertEqual(len(d['steam']),3)
        self.assertIsNone(engine.evaluate(m,self.now)['pick'])
    def test_all_leagues_and_unseen_teams(self):
        e=Engine({});self.assertEqual(set(CODES.values()),set(e.history))
        self.assertIsNone(e.resolve(self.g,'home'))
        for lg in e.history:
            self.assertTrue(len(e.history[lg])>240)
    def test_live_spread_and_high_total_calibration(self):
        e=Engine({})
        m=dict(self.g,home_id='382',away_id='306',league='eng.1',
               opening=dict(h=1.19,d=7.5,a=12.0,line=-1.5,sh=1.54,sa=2.25,total=3.5,over=2.0,under=1.8),
               current=dict(h=1.19,d=7.5,a=12.0,line=-1.5,sh=1.54,sa=2.25,total=3.5,over=2.0,under=1.8))
        d=e.evaluate(m,parse(self.t))
        self.assertIn('probs',d)
        self.assertLess(abs(d['probs'][1]-d['market'][1]),0.025)
        self.assertIsNone(d['pick'])

if __name__=='__main__':unittest.main(verbosity=2)
