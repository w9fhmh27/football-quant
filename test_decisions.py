"""Offline verification of the pre-match and post-match lifecycle."""
from decision import assess,Engine,parse,CODES,V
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
        available={k:m for k,m in json.loads(p.read_text()).items() if 'probs' in m['decision'] and m.get('league') in CODES}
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
    def test_multibook_parsing_matching_and_trend(self):
        import multibook as mb
        raw=[{
            'id':'ev1','home_team':'FC Bayern München','away_team':'Werder Bremen',
            'commence_time':'2026-12-19T19:30:00Z',
            'bookmakers':[
                {'key':'pinnacle','title':'Pinnacle','markets':[{'key':'h2h','outcomes':[
                    {'name':'FC Bayern München','price':1.50},{'name':'Draw','price':4.60},{'name':'Werder Bremen','price':6.50}]}]},
                {'key':'betfair_ex_eu','title':'Betfair','markets':[{'key':'h2h','outcomes':[
                    {'name':'FC Bayern München','price':1.52},{'name':'Draw','price':4.55},{'name':'Werder Bremen','price':6.40}]}]},
                {'key':'onexbet','title':'1xBet','markets':[{'key':'h2h','outcomes':[
                    {'name':'FC Bayern München','price':1.51},{'name':'Draw','price':4.50},{'name':'Werder Bremen','price':6.30}]}]},
            ]
        }]
        events=mb.parse_odds_api_events(raw)
        self.assertEqual(len(events),1)
        g=dict(id='g1',league='ger.1',home='Bayern Munich',away='Werder Bremen',kick='2026-12-19T19:30:00Z',
               current=dict(h=1.55,d=4.40,a=6.00))
        hit=mb.match_event_to_game(g,events)
        self.assertIsNotNone(hit)
        s=mb.summarize_books(hit['books'],dk_current=g['current'])
        self.assertEqual(s['book_count'],4)
        self.assertEqual(s['sharp_source'],'Pinnacle')
        self.assertTrue(s['has_sharp'])
        # Simulate +4pp coordinated cross-book steam toward home
        prior=[{'t':'2026-12-19T12:00:00+00:00','kick':g['kick'],'book_count':4,
                'sharp_probs':[s['sharp_probs'][0]-0.04,s['sharp_probs'][1]+0.02,s['sharp_probs'][2]+0.02],
                'probs_map':{k:[v[0]-0.04,v[1]+0.02,v[2]+0.02] for k,v in s['_probs_map'].items()}}]
        tr=mb.compute_trend(prior,s,parse('2026-12-19T16:00:00Z'),dk_current=g['current'])
        self.assertEqual(tr['tag'],'尖峰联动拉升')
        self.assertEqual(tr['lead_side'],0)
        self.assertEqual(tr['breadth_agree'],4)
        # Overheated >= +8pp
        prior_hot=[{'t':'2026-12-19T12:00:00+00:00','kick':g['kick'],'book_count':4,
                    'sharp_probs':[s['sharp_probs'][0]-0.09,s['sharp_probs'][1]+0.05,s['sharp_probs'][2]+0.04],
                    'probs_map':{k:[v[0]-0.09,v[1]+0.05,v[2]+0.04] for k,v in s['_probs_map'].items()}}]
        tr_hot=mb.compute_trend(prior_hot,s,parse('2026-12-19T16:00:00Z'),dk_current=g['current'])
        self.assertEqual(tr_hot['tag'],'过热警示')
        # Budget-aware refresh policy
        now=parse('2026-12-19T12:00:00Z')
        self.assertFalse(mb.should_refresh_league('eng.1',[g],None,now))
        self.assertTrue(mb.should_refresh_league('ger.1',[g],None,now,horizon_hours=72))
        recent_cache={'fetched_at':'2026-12-19T11:30:00+00:00'}
        self.assertFalse(mb.should_refresh_league('ger.1',[g],recent_cache,now,ttl_minutes=180,near_ttl_minutes=60))
        near_now=parse('2026-12-19T15:00:00Z')  # 4.5h before kickoff -> 60m TTL
        self.assertTrue(mb.should_refresh_league('ger.1',[g],{'fetched_at':'2026-12-19T13:50:00+00:00'},near_now,ttl_minutes=180,near_ttl_minutes=60))
    def test_sharp_anchor_clv_and_version_split(self):
        e=Engine({})
        m=dict(self.g,home_id='105',away_id='3263',league='ita.1',last='2026-12-14T03:30:00+00:00',
               opening=dict(h=1.80,d=3.75,a=3.95),current=dict(h=1.80,d=3.75,a=3.95),
               multibook=dict(book_count=5,has_sharp=True,sharp_source='Pinnacle',
                              sharp_probs=[0.56,0.24,0.20],consensus=[0.55,0.25,0.20],
                              dispersion=[0.02,0.01,0.01],trend=dict(tag='尖峰联动拉升',lead_side=0,lead_delta=0.04)))
        d=e.evaluate(m,parse(self.t))
        self.assertEqual(d['market_source'],'Pinnacle')
        self.assertEqual(tuple(d['market']),(0.56,0.24,0.20))
        # Verify CLV refresh does not mutate locked decision/asof
        ledger={}
        record(ledger,self.g,self.t)
        later=copy.deepcopy(self.g);later['decision']['pick']=None
        later['multibook']={'sharp_probs':[0.55,0.25,0.20],'sharp_source':'Pinnacle'}
        record(ledger,later,'2026-12-14T05:00:00Z')
        self.assertEqual(ledger['101']['asof'],self.t)
        self.assertEqual(ledger['101']['closing_probs'],[0.55,0.25,0.20])
        s,_=totals(ledger,{})
        self.assertIsNone(s['clv'])
        result={'101':final(ledger['101'],self.doc,self.now)}
        self.assertIsNone(totals(ledger,result)[0]['clv'])  # stale
        record(ledger,later,'2026-12-14T14:52:00Z')
        later['multibook']['sharp_probs']=[.42,.32,.26]
        record(ledger,later,'2026-12-14T14:40:00Z')  # older
        record(ledger,later,'2026-12-14T15:00:00Z')  # kickoff
        self.assertIsNone(totals(ledger,{})[0]['clv'])
        self.assertIsNone(totals(ledger,{'101':{'void':'cancelled'}})[0]['clv'])
        self.assertAlmostEqual(totals(ledger,result)[0]['clv'],.1,places=5)
        del ledger['101']['closing_asof']
        self.assertIsNone(totals(ledger,result)[0]['clv'])
        self.assertIn(V,s['by_version'])
        self.assertIn('full_markets',d)
        self.assertIn('-1',d['full_markets']['hhad'])
    def test_free_crawler_parsers(self):
        import multibook as mb
        # 1. Pinnacle parser (1X2 + AH + Total + limits)
        pin_evs=mb.parse_pinnacle_league(
            [{'id':1,'type':'matchup','isLive':False,'parentId':None,'startTime':'2026-12-19T17:30:00Z',
              'participants':[{'alignment':'home','name':'Liverpool'},{'alignment':'away','name':'Tottenham Hotspur'}]}],
            [{'matchupId':1,'period':0,'type':'moneyline','isAlternate':False,'status':'open',
              'prices':[{'designation':'home','price':-103},{'designation':'draw','price':290},{'designation':'away','price':273}],
              'limits':[{'amount':3000,'type':'maxRiskStake'}]},
             {'matchupId':1,'period':0,'type':'spread','isAlternate':False,'status':'open',
              'prices':[{'designation':'home','points':-0.5,'price':-103},{'designation':'away','points':0.5,'price':-112}],
              'limits':[{'amount':10000,'type':'maxRiskStake'}]},
             {'matchupId':1,'period':0,'type':'total','isAlternate':False,'status':'open',
              'prices':[{'designation':'over','points':2.75,'price':-110},{'designation':'under','points':2.75,'price':-105}],
              'limits':[{'amount':5000,'type':'maxRiskStake'}]}],
        )
        self.assertEqual(len(pin_evs),1)
        self.assertAlmostEqual(pin_evs[0]['books']['pinnacle']['odds'][0],1.971,places=2)
        self.assertEqual(pin_evs[0]['pinnacle_lines']['ah_line'],-0.5)
        self.assertEqual(pin_evs[0]['pinnacle_lines']['total_line'],2.75)
        self.assertEqual(pin_evs[0]['pinnacle_lines']['ah_limit'],10000.0)
        # 2. Kambi/Unibet parser
        kb_evs=mb.parse_kambi_league({'events':[{'event':{'state':'NOT_STARTED','homeName':'Hull City','awayName':'Tottenham','start':'2026-12-14T20:00:00Z'},
            'betOffers':[{'outcomes':[{'type':'OT_ONE','odds':4500},{'type':'OT_CROSS','odds':3700},{'type':'OT_TWO','odds':1790}]}]}]})
        self.assertEqual(kb_evs[0]['books']['unibet']['odds'],[4.5,3.7,1.79])
        # 3. Polymarket parser
        pm_evs=mb.parse_polymarket_events([{'title':'Hull City AFC vs. Tottenham Hotspur FC','startTime':'2026-12-14T20:00:00Z',
            'markets':[
                {'sportsMarketType':'moneyline','groupItemTitle':'Hull City AFC','outcomePrices':'["0.215","0.785"]'},
                {'sportsMarketType':'moneyline','groupItemTitle':'Draw (Hull City vs Spurs)','outcomePrices':'["0.265","0.735"]'},
                {'sportsMarketType':'moneyline','groupItemTitle':'Tottenham Hotspur FC','outcomePrices':'["0.515","0.485"]'},
            ]}])
        self.assertEqual(len(pm_evs),1)
        self.assertIn('polymarket',pm_evs[0]['books'])
        # 4. ESPN Bet365 parser
        b365=mb.parse_espn_core_bet365({'items':[
            {'provider':{'id':'100'}},
            {'provider':{'id':'2000'},'homeTeamOdds':{'odds':{'value':4.1}},'drawOdds':{'value':3.6},'awayTeamOdds':{'odds':{'value':1.9}}}
        ]})
        self.assertEqual(b365,[4.1,3.6,1.9])
    def test_cn_strategy_liquidity_lineups_and_archival(self):
        from cn_strategy import evaluate_cn_board
        from lineups import archive_old_logs, parse_summary_lineup
        import multibook as mb

        # 1. CN single + 2-leg parlay evaluator
        entries=[
            dict(num='周一001',league='意甲',home='尤文',away='蒙扎',kick='2026-12-15T03:45:00+08:00',until='2026-12-14T21:50:00+08:00',
                 id='1',ready=True,single=True,cn_sp=[1.21,5.15,8.40],model_probs=[0.71,0.18,0.11],
                 rq_line=-1,rq_sp=[2.25,3.50,3.20],rq_probs=[0.48,0.24,0.28],
                 shift=[0.02,-0.01,-0.01],lead_side=0,trend_tag='亚欧共振拉升'),
            dict(num='周一002',league='西甲',home='西班牙人',away='塞尔塔',kick='2026-12-15T04:00:00+08:00',until='2026-12-14T21:50:00+08:00',
                 id='2',ready=True,single=False,cn_sp=[2.30,3.20,3.00],model_probs=[0.46,0.28,0.26],
                 shift=[0.01,0.0,-0.01],lead_side=0,trend_tag='温和走强'),
        ]
        plan=evaluate_cn_board(entries)
        self.assertEqual(len(plan['singles']),1)
        self.assertEqual(plan['singles'][0]['market'],'让球(-1)')
        self.assertGreater(plan['singles'][0]['ev'],0.05)
        self.assertEqual(len(plan['parlays']),1)
        self.assertTrue(plan['parlays'][0]['qualified'])

        # 2. Liquidity-weighted trend: thin $500 vs deep $15,000 + AH resonance
        cur=mb.summarize_books({'pinnacle':{'title':'Pinnacle','odds':[1.90,3.60,4.20]},
                                'unibet':{'title':'Unibet','odds':[1.88,3.60,4.20]},
                                'bet365':{'title':'Bet365','odds':[1.88,3.60,4.20]}})
        prior=[{'t':'2026-12-19T12:00:00+00:00','kick':'2026-12-19T19:30:00Z','book_count':3,
                'sharp_probs':[cur['sharp_probs'][0]-0.032,cur['sharp_probs'][1]+0.016,cur['sharp_probs'][2]+0.016],
                'probs_map':{k:[v[0]-0.032,v[1]+0.016,v[2]+0.016] for k,v in cur['_probs_map'].items()},
                'lines':{'ah_eff':-0.50}}]
        tr_thin=mb.compute_trend(prior,cur,parse('2026-12-19T16:00:00Z'),lines={'ah_limit':500.0,'ah_eff':-0.62})
        tr_deep=mb.compute_trend(prior,cur,parse('2026-12-19T16:00:00Z'),lines={'ah_limit':15000.0,'ah_eff':-0.62})
        self.assertEqual(tr_thin['liquidity_tier'],'薄盘')
        self.assertNotEqual(tr_thin['tag'],'亚欧共振拉升')
        self.assertEqual(tr_deep['liquidity_tier'],'深盘')
        self.assertEqual(tr_deep['tag'],'亚欧共振拉升')

        # 3. Lineup rotation + injury detection & old log archival
        doc={'rosters':[
                {'homeAway':'home','team':{'id':'H1'},'formation':'4-3-3',
                 'roster':[{'starter':True,'athlete':{'id':str(i),'shortName':f'P{i}'}} for i in range(1,12)]},
                {'homeAway':'away','team':{'id':'A1'},'formation':'4-4-2',
                 'roster':[{'starter':True,'athlete':{'id':str(100+i),'shortName':f'Q{i}'}} for i in range(1,12)]},
            ],
            'injuries':[{'team':{'id':'H1'},'injuries':[{'status':'Out','athlete':{'shortName':f'Inj{i}'}} for i in range(3)]}]}
        lu=parse_summary_lineup(doc,'H1','A1',recent_home_xi={str(i) for i in range(6,17)})
        self.assertTrue(lu['confirmed'])
        self.assertEqual(lu['home']['rotation_changes'],5)
        self.assertTrue(any('轮换' in a for a in lu['alerts']))
        self.assertTrue(any('伤停' in a for a in lu['alerts']))

        with tempfile.TemporaryDirectory() as tmp:
            tp=Path(tmp); (tp/'multibook_series').mkdir()
            old_f=tp/'multibook_series'/'2020-01-01.jsonl'
            old_f.write_text('{"t":"2020-01-01"}\n')
            self.assertEqual(archive_old_logs(tp,keep_plain_days=7),1)
            self.assertFalse(old_f.exists())
            self.assertTrue((tp/'multibook_series'/'2020-01-01.jsonl.gz').exists())

    def test_expanded_30book_parsers_and_tiered_signals(self):
        import multibook as mb
        # 1. Kalshi parser
        k_evs=mb.parse_kalshi_events({'events':[{'title':'Brentford vs Newcastle','markets':[
            {'yes_sub_title':'Brentford','yes_bid_dollars':'0.49','yes_ask_dollars':'0.51','expected_expiration_time':'2026-12-19T15:30:00Z','volume_fp':'2000'},
            {'yes_sub_title':'Tie','yes_bid_dollars':'0.25','yes_ask_dollars':'0.27','expected_expiration_time':'2026-12-19T15:30:00Z','volume_fp':'500'},
            {'yes_sub_title':'Newcastle','yes_bid_dollars':'0.24','yes_ask_dollars':'0.26','expected_expiration_time':'2026-12-19T15:30:00Z','volume_fp':'1000'},
        ]}]})
        self.assertEqual(len(k_evs),1)
        self.assertAlmostEqual(k_evs[0]['books']['kalshi']['odds'][0],2.0,places=2)
        # 2. Smarkets orderbook midpoint parser
        sm=mb.parse_smarkets_quote('Brentford','Newcastle',
            [{'id':'1','name':'Brentford'},{'id':'2','name':'Draw'},{'id':'3','name':'Newcastle'}],
            {'1':{'bids':[{'price':4950}],'offers':[{'price':5050}]},
             '2':{'bids':[{'price':2500}],'offers':[{'price':2550}]},
             '3':{'bids':[{'price':2450}],'offers':[{'price':2500}]}})
        self.assertIsNotNone(sm)
        self.assertAlmostEqual(sm[0],2.0,places=2)
        # 3. Norsk Tipping parser
        nk=mb.parse_norsk_tipping({'eventList':[{'country':{'name':'England'},'tournament':{'name':'England - Premier League'},
            'homeParticipant':'Brentford','awayParticipant':'Newcastle United',
            'mainMarket':{'marketName':'HUB','live':False,'betStop':'2026-12-19T12:30:00Z',
                'selections':[{'selectionOdds':'1.90'},{'selectionOdds':'3.60'},{'selectionOdds':'3.80'}]}}]})
        self.assertEqual(len(nk['eng.1']),1)
        self.assertEqual(nk['eng.1'][0]['books']['norsk_tipping']['odds'],[1.9,3.6,3.8])
        # 4. Nowgoal schedule + Titan007 1x2 parser
        ng=mb.parse_nowgoal_schedule("B[1]=[36,'ENG PR','English Premier League'];\nA[1]=[3004001,1,10,20,'Brentford','Newcastle United','2026,11,19,12,30,00'];")
        self.assertEqual(len(ng),1)
        self.assertEqual(ng[0]['titan_id'],'3004001')
        self.assertTrue(ng[0]['kick'].startswith('2026-12-19T12:30:00'))
        tt=mb.parse_titan007_1x2('var game=Array("177|x|Pinnacle|1.80|3.90|4.10|0|0|0|0|1.95|3.95|3.75","2|x|Betfair|1.82|3.90|4.00|0|0|0|0|1.98|3.95|3.80","281|x|Bet 365|1.85|3.75|3.80|0|0|0|0|1.91|3.60|3.70","115|x|William Hill|1.85|3.75|3.80|0|0|0|0|1.91|3.75|3.60");')
        self.assertEqual(set(tt.keys()),{'pinnacle','betfair','bet365','williamhill'})
        self.assertEqual(tt['pinnacle']['init_odds'],[1.8,3.9,4.1])
        # 5. OddsMath & BetExplorer parsers
        om_d=mb.parse_oddsmath_day({'data':{'1281':{'events':{'5168639':{'hometeam_name':'Brentford','awayteam_name':'Newcastle United','time':'2026-12-19 12:30:00'}}}}})
        self.assertEqual(len(om_d),1)
        om_l=mb.parse_oddsmath_live({'data':{'SBOBET':{'live':{'1':1.98,'X':3.50,'2':3.60}},'Betfair':{'live':{'1':2.00,'X':3.95,'2':3.85}}}})
        self.assertEqual(set(om_l.keys()),{'sbobet','betfair'})
        be_f=mb.parse_betexplorer_fixtures('<a href="/football/england/premier-league/brentford-newcastle/61OFdvHb/"><span>Brentford</span> - <span>Newcastle</span></a>','eng.1')
        self.assertEqual(len(be_f),1)
        self.assertEqual(be_f[0]['be_id'],'61OFdvHb')
        be_o=mb.parse_betexplorer_odds({'odds':'<tr data-bid="15"><td class="in-bookmaker-logo-link"><span>William Hill</span></td><td data-odd="1.91"></td><td data-odd="3.75"></td><td data-odd="3.60"></td></tr><tr data-bid="899"><td class="in-bookmaker-logo-link"><span>Cloudbet</span></td><td data-odd="1.93"></td><td data-odd="3.90"></td><td data-odd="3.65"></td></tr>'})
        self.assertEqual(set(be_o.keys()),{'williamhill','cloudbet'})
        # 5b. bf.titan007 origin + 1x2 meta + Bovada parsers
        self.assertEqual(mb.parse_bf_titan_next("name='36,1' infoid='1' sId='3004001'"),[('eng.1','3004001')])
        tm=mb.parse_titan007_meta('var MatchTime="2026,12-1,19,12,30,00";\nvar hometeam="Brentford";\nvar guestteam="Newcastle United";','eng.1','3004001')
        self.assertEqual((tm['home'],tm['away']),('Brentford','Newcastle United'))
        self.assertTrue(tm['kick'].startswith('2026-12-19T12:30:00'))
        bv=mb.parse_bovada_events([{'events':[{'description':'Brentford vs Newcastle United','startTime':1797683400000,'live':False,
            'displayGroups':[{'markets':[{'description':'3-Way Moneyline','outcomes':[
                {'type':'H','price':{'decimal':'1.95'}},{'type':'D','price':{'decimal':'3.85'}},{'type':'A','price':{'decimal':'3.65'}}]}]}]}]}])
        self.assertEqual(len(bv),1)
        self.assertEqual(bv[0]['books']['bovada']['odds'],[1.95,3.85,3.65])
        # 6. Tiered sharp-vs-retail divergence verdict
        books={
            'pinnacle':{'title':'Pinnacle','odds':[1.80,3.80,4.60]},
            'betfair':{'title':'Betfair','odds':[1.82,3.85,4.65]},
            'sbobet':{'title':'SBOBET','odds':[1.81,3.70,4.50]},
            'bet365':{'title':'Bet365','odds':[1.95,3.50,3.90]},
            'williamhill':{'title':'William Hill','odds':[1.95,3.50,3.90]},
            'ladbrokes':{'title':'Ladbrokes','odds':[1.95,3.50,3.90]},
            'bwin':{'title':'Bwin','odds':[1.95,3.50,3.90]},
        }
        s=mb.summarize_books(books)
        self.assertEqual(s['book_count'],7)
        self.assertGreater(s['sharp_vs_retail'][0],0.02)
        self.assertEqual(s['market_verdict'],'尖峰领涨·软庄滞后')
        self.assertIsNotNone(s['tier_probs']['asian'])
        self.assertGreater(s['std'][0],0.01)

    def test_quarter_totals_roundtrip(self):
        import math
        from layer2_model.ml_fusion import implied_over25_from_total as convert
        for line in (0.25,1.75,2,2.25,2.5,2.75,3,3.25,3.5,3.75,4):
            mu=2.8
            mass=[math.exp(-mu)*mu**k/math.factorial(k) for k in range(40)]
            lines=[line-.25,line+.25] if line%0.5 else [line]
            win=sum(p for k,p in enumerate(mass) for t in lines if k>t)
            loss=sum(p for k,p in enumerate(mass) for t in lines if k<t)
            self.assertAlmostEqual(convert(line,1+loss/win,1+win/loss),sum(mass[3:]),places=8)
        self.assertLess(convert(2.25,2,2),.5)
        self.assertGreater(convert(2.75,2,2),.5)
        self.assertIsNone(convert(2.68,2,2))

    def test_date_boundaries(self):
        from layer2_model.train_meta import date_folds
        rows=[{'match_date':'2026-10-%02d'%day} for day in (1,1,1,2,3,3,4,4)]
        folds=list(date_folds(rows,2,2))
        self.assertEqual(folds,[(3,6),(6,8)])
        for start,end in folds:
            self.assertLess(rows[start-1]['match_date'],rows[start]['match_date'])
        with self.assertRaises(ValueError):list(date_folds(rows[::-1],2,2))
        with self.assertRaises(ValueError):list(date_folds(rows,2,0))

    def test_cn_locked_singles_parlays_and_void(self):
        from paper import record_board,cn_review,settle
        from cn_strategy import evaluate_cn_board
        a=dict(id='101',num='001',home='H',away='A',kick=self.g['kick'],until='2026-12-14T13:00Z',
               single=True,ready=True,cn_sp=[2,3,3],model_probs=[.59,.22,.19],sharp_probs=[.30,.31,.39])
        b=dict(a,id='102',num='002',single=False)
        self.assertFalse(evaluate_cn_board([dict(a,model_probs=None)])['singles'])
        self.assertFalse(evaluate_cn_board([dict(a,ready=False)])['singles'])
        plan=evaluate_cn_board([a,b])
        self.assertEqual(plan['singles'][0]['prob'],.59)
        board=dict(version=V,asof=self.t,plan=plan)
        ledger={}
        record_board(ledger,board)
        a['cn_sp'][0]=2.05
        record_board(ledger,dict(board,plan=evaluate_cn_board([b,a])))
        self.assertEqual(len(ledger),2)
        res={'101':final(dict(self.g,asof=self.t),self.doc,self.now)}
        stats,_=cn_review(ledger,res)
        self.assertEqual(stats[V]['singles']['profit'],1)
        self.assertEqual(stats[V]['parlays']['pending'],1)
        self.assertIsNone(stats[V]['parlays']['roi'])
        res['102']=res['101']
        self.assertEqual(cn_review(ledger,res)[0][V]['parlays']['profit'],3)
        ticket=copy.deepcopy(next(t for t in ledger.values() if t['kind']=='singles'))
        ticket['legs'][0].update(handicap=-1,index=1)
        self.assertEqual(settle(ticket,res)[0],'win')
        ticket['legs'][0].update(handicap=1,index=2)
        self.assertEqual(settle(ticket,res)[0],'loss')
        res['102']={'void':'cancelled'}
        self.assertEqual(cn_review(ledger,res)[0][V]['parlays']['void'],1)
        with self.assertRaises(ValueError):
            record_board({},dict(board,asof=a['until']))

    def test_board_and_replay(self):
        import odds_monitor as om,paper
        from unittest.mock import patch
        engine=Engine({})
        g=dict(self.g,home_id='105',away_id='3263',league='ita.1',last='2026-12-14T03:30:00Z',
               opening=dict(h=1.8,d=3.75,a=3.95),current=dict(h=1.8,d=3.75,a=3.95),
               multibook=dict(sharp_probs=[.56,.24,.20],has_sharp=True))
        d=engine.evaluate(g,parse(self.t))
        g.update(decision=d,signal={})
        s=dict(games=[g],asof=self.t,expires='2026-12-14T04:30Z',performance={},version=V,errors=[])
        offer=dict(league='意甲',home='Home',away='Away',kick=g['kick'],until='2026-12-14T12:00Z',sp=[2.1,3,3])
        with tempfile.TemporaryDirectory() as tmp,patch.object(om,'ROOT',Path(tmp)):
            with patch.object(om,'cn_market',return_value={'001':offer}):
                om.daily(s)
            self.assertEqual(s['cn']['entries'][0]['model_probs'],d['probs'])
            self.assertEqual(s['cn']['plan']['singles'][0]['prob'],round(d['probs'][0],5))
            self.assertEqual(paper.audit_snapshot(json.loads(json.dumps(s)),(engine.base,engine.steam)),1)
            s['cn']['entries'][0]['model_probs']=[.4,.4,.2]
            with self.assertRaises(ValueError):paper.audit_snapshot(s,(engine.base,engine.steam))
            with patch.object(om,'cn_market',side_effect=OSError('offline')):
                om.daily(s)
            self.assertFalse(s['cn']['ok'])
            self.assertFalse(json.loads((Path(tmp)/'cn_multibook.json').read_text())['plan']['singles'])
            self.assertEqual(len(json.loads((Path(tmp)/'cn_forecasts.json').read_text())),1)

if __name__=='__main__':unittest.main(verbosity=2)
