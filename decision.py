"""Pre-match decisions for a monitored book. No external actions or stakes."""
import math, gzip, json, re, sys, unicodedata
from collections import defaultdict, Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from functools import lru_cache

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'core'))
from layer2_model.features_elo import EloFormEngine, compute_steam_move
from layer2_model.market_pricing import kelly_stake, price_all_markets
from layer2_model.quant_baseline import DixonColesModel, power_devig
from layer2_model.ml_fusion import MultinomialMetaLearner, extract_feature_vector

CODES=dict(zip('eng.1 esp.1 ita.1 ger.1 fra.1'.split(),'E0 SP1 I1 D1 F1'.split()))
OUT=['主胜','平局','客胜']
V='2.3'
MIN_EV=.05
MAX_REVERSE=.02
# Verified by fixture, league, home/away order and team names.
MANUAL={'105':'I1_ATA','3263':'I1_GENOA','111':'I1_JUV','4007':'I1_MONZA','306':'E0_HULL',
        '367':'E0_TOT','88':'SP1_ESPANOL','85':'SP1_CEL'}

# Exact team identifiers checked against the league's match history and ESPN.
REVIEWED={('ger.1','3307'):'D1_PADERBORN',('esp.1','90'):'SP1_LA_CORUNA',('ger.1','122'):'D1_FC_KOLN'}

def parse(t): return datetime.fromisoformat(t.replace('Z','+00:00'))
def norm(t):
    s=unicodedata.normalize('NFKD',t or '').encode('ascii','ignore').decode().lower()
    return re.sub('[^a-z0-9]','',re.sub(r'\b(?:afc|fc|cf|sc|sv|rc|ac|cd|de|ud|kv|ksv|fk|vfb|vfl|as|sao|rcd)\b',' ',s))

def markets(q):
    a=[q.get(k) for k in 'hda']
    return a if all(isinstance(n,(float,int)) and 1<n<1000 for n in a) else None

def assess(base,steam,odds,delta):
    for p in (base,steam):
        if len(p)!=3 or abs(sum(p)-1)>1e-6 or not all(math.isfinite(v) and 0<=v<=1 for v in p):
            raise ValueError('probability')
    p=[(a+b)/2 for a,b in zip(base,steam)]
    ev=[x*y-1 for x,y in zip(p,odds)]
    j=max(range(3),key=ev.__getitem__)
    floor=max((1+MIN_EV)/p[j],1/min(base[j],steam[j])+1e-9)
    reason=[]
    if ev[j]<MIN_EV: reason.append('最高 EV '+format(ev[j],'+.1%')+'，低于 5%')
    if min(base[j],steam[j])*odds[j]<=1: reason.append('两模型未同时给出正值')
    if delta[j]<-MAX_REVERSE: reason.append('市场概率逆向超过 2 个百分点')
    return dict(probs=p,base=base,steam=steam,ev=ev,odds=odds,shift=delta,best=j,likely=max(range(3),key=p.__getitem__),
                threshold=math.ceil(floor*100)/100,reason='；'.join(reason) if reason else '双模型同向，价格与变盘检查通过',
                pick=None if reason else j,status='放弃' if max(ev)<=0 else ('观望' if reason else '模拟选择'))

def apply_filters(d,mb,ready):
    """Same final gates in production and in the timestamped replay."""
    prices,shift=d['odds'],d['shift']
    d['ready']=ready
    trend=mb.get('trend') or {}
    svr=mb.get('sharp_vs_retail') or [0.0,0.0,0.0]
    if d['pick'] is not None and trend.get('tag')=='过热警示' and trend.get('lead_side')==d['pick']:
        d.update(status='观望',pick=None,reason='尖峰资金单边拉升超 8 个百分点，防过热追涨')
    if d['pick'] is not None and svr[d['pick']]<=-0.02 and mb.get('sharp_venues',0)>=2 and shift[d['pick']]<0.005:
        d.update(status='观望',pick=None,reason='尖峰交易所集体看淡（较软庄低 2pp+），防散户热门陷阱')
    if d['pick'] is not None and prices[d['pick']]>4.50 and (d['ev'][d['pick']]<0.08 or shift[d['pick']]<0.01):
        d.update(status='观望',pick=None,reason='高赔冷门(>4.50)且缺乏正向尖峰资金确认，规避长尾误差')
    if not ready:
        d.update(status='观望',pick=None,reason='等待连续两次有效采集')
    return d


class Engine:
    def __init__(self,completed):
        self.history=defaultdict(list); self.ids=defaultdict(set); self.alias=defaultdict(set)
        self.params=json.loads((ROOT/'core/model.json').read_text())
        self.base=MultinomialMetaLearner.load(str(ROOT/'core/data/meta_model_base.json'))
        self.steam=MultinomialMetaLearner.load(str(ROOT/'core/data/meta_model_steam.json'))
        top5=set(CODES.values())
        with gzip.open(ROOT/'foundation/matches.jsonl.gz','rt') as f:
            for m in map(json.loads,f):
                if m['league'] in top5: self.history[m['league']].append(m)
        known={(m['league'],m['match_date'],m['home_team_id'],m['away_team_id']) for group in self.history.values() for m in group}
        for r in completed.values():
            m=r.get('match')
            if m and m['league'] in top5 and (m['league'],m['match_date'],m['home_team_id'],m['away_team_id']) not in known:
                self.history[m['league']].append(m)
        for key,rows in self.history.items():
            rows.sort(key=lambda m:(m['match_date'],m['match_id']))
            for m in rows:
                for side in ('home','away'):
                    n=norm(m.get(side+'_name'))
                    if n:self.alias[key,n].add(m[side+'_team_id'])
        for path in sorted((ROOT/'history').glob('*/*.json.gz')):
            batch=json.loads(gzip.decompress(path.read_bytes()))
            for kind,_,_,_,_,body in batch['items']:
                if kind not in ('alias','event'):continue
                m=json.loads(body); lg=m.get('league')
                if kind=='alias':
                    for n in m.get('aliases',[]):
                        if norm(n): self.alias[lg,norm(n)].add(m['team_id'])
                else:
                    for s in ('home','away'):
                        if m.get(s+'_espn_id') and m.get(s+'_team_id'):
                            self.ids[lg,str(m[s+'_espn_id'])].add(m[s+'_team_id'])
        for t,v in MANUAL.items(): self.ids[v.split('_')[0],t].add(v)
        for lg,ts in self.history.items():
            for m in ts:
                for side in ('home','away'):
                    if m.get(side+'_espn_id'):self.ids[lg,str(m[side+'_espn_id'])].add(m[side+'_team_id'])

    def resolve(self,g,side):
        reviewed=REVIEWED.get((g['league'],g[side+'_id']))
        if reviewed:return reviewed
        league=CODES[g['league']]; ids=self.ids[league,g[side+'_id']]
        names=self.alias[league,norm(g[side])]
        if len(ids)>1 or (ids and names and ids.isdisjoint(names)):return None
        choices=ids or names
        return next(iter(choices)) if len(choices)==1 else None

    @lru_cache(maxsize=32)
    def fit(self,lg,date):
        history=[m for m in self.history[lg] if m['match_date']<date]
        seen=Counter(x for m in history for x in (m['home_team_id'],m['away_team_id']))
        params=self.params
        dc=DixonColesModel(xi=params['time_decay_xi'],l2_reg=params['l2_reg'],max_goals=params['max_goals']).fit(history,ref_date=date)
        return dc,EloFormEngine().fit_history(history),seen,history[-1]['match_date'] if history else '1900-01-01'

    def evaluate(self,g,now):
        def skip(why):return dict(status='观望',reason=why,pick=None)
        h,a=self.resolve(g,'home'),self.resolve(g,'away')
        if not h or not a or h==a:return skip('球队编号待核对')
        g['teams']=[h,a]
        kick=parse(g['kick']);lg=CODES[g['league']];date=kick.date().isoformat()
        if kick<=now:return skip('已开赛')
        q=g['current'];o=g['opening']; prices=markets(q);opening=markets(o)
        if not prices or not opening:return skip('初盘或当前胜平负报价不完整')
        if not all(.98<=sum(1/x for x in odds)<=1.30 for odds in (prices,opening)):return skip('赔率合计异常，等待核实')
        dc,elo,seen,through=self.fit(lg,date)
        if min(seen[h],seen[a])<8: return skip('至少一队同联赛完赛不足 8 场')
        if (now.date()-datetime.fromisoformat(through).date()).days>14:return skip('联赛最近赛果已超过 14 天')
        prob=dc.predict_full_markets(h,a); features=elo.get_features(h,a,date)
        pm=power_devig(*prices);p0=power_devig(*opening);s=compute_steam_move(opening,prices)
        shift=[s['delta_'+k] for k in 'hda']
        mb=g.get('multibook') or {}
        pin_lines=mb.get('lines') or {}
        if mb.get('sharp_probs') and (mb.get('has_sharp') or mb.get('book_count',0)>=2):
            pm_ref=tuple(mb['sharp_probs'])
            mkt_source=mb.get('sharp_source','多庄共识')
        else:
            pm_ref=pm
            mkt_source=g.get('book','DraftKings')
        def vector(market,odds,steam):
            # Prefer Pinnacle sharp quarter-goal AH & Total when available over coarse DraftKings half-goal lines
            use_pin=(odds is q and bool(pin_lines))
            ah_l=pin_lines.get('ah_line') if use_pin and pin_lines.get('ah_line') is not None else odds.get('line')
            ah_h=pin_lines.get('ah_home') if use_pin and pin_lines.get('ah_home') is not None else odds.get('sh')
            ah_a=pin_lines.get('ah_away') if use_pin and pin_lines.get('ah_away') is not None else odds.get('sa')
            tot_l=pin_lines.get('total_line') if use_pin and pin_lines.get('total_line') is not None else odds.get('total')
            ov_o=pin_lines.get('over') if use_pin and pin_lines.get('over') is not None else odds.get('over')
            un_o=pin_lines.get('under') if use_pin and pin_lines.get('under') is not None else odds.get('under')
            return extract_feature_vector(p_mkt=market,p_dc=prob['1x2'],p_elo=elo.predict_probs(h,a,date),
                ah_line=ah_l,ah_home=ah_h,ah_away=ah_a,
                total_line=tot_l,ou25_over=ov_o,ou25_under=un_o,
                fallback_ou25_prob=prob['over_2_5'],xg_net_diff=features['xg_net_diff'],
                rest_diff=features['rest_diff'],ppg_diff=features['ppg_diff'],
                steam_deltas=shift if steam else None,include_steam=steam)
        xa=vector(pm_ref,q,False)
        xb=vector(pm_ref,q,True) if self.steam.market_offset else vector(p0,o,True)
        pa=self.base.predict_probs(xa)
        pb=self.steam.predict_probs(xb)
        d=assess(pa,pb,prices,shift)
        ready=bool(g.get('last') and 0 < (now-parse(g['last'])).total_seconds() <= 5400)
        apply_filters(d,mb,ready)
        svr=mb.get('sharp_vs_retail') or [0.,0.,0.]
        ou25=pin_lines.get('ou25_prob') or prob['over_2_5']
        ah_eff=pin_lines.get('ah_eff')
        full_mkts=price_all_markets(tuple(d['probs']),ou25_prob=ou25,ah_eff=ah_eff)
        d['inputs']=dict(base=xa,steam=xb,ou25=ou25,ah_eff=ah_eff)
        stake=kelly_stake(d['probs'][d['pick']],prices[d['pick']]) if d['pick'] is not None else 0.0
        d.update(market=pm_ref,dk_market=pm,market_source=mkt_source,opening_market=p0,dc=prob['1x2'],
                 elo=elo.predict_probs(h,a,date),through=through,samples=[seen[h],seen[a]],
                 form_diff=features['ppg_diff'],rest=features['rest_diff'],xg=features['xg_net_diff'],
                 full_markets=full_mkts,stake=stake,
                 market_intel=dict(books=mb.get('book_count',1),sharp_venues=mb.get('sharp_venues',0),
                                   sharp_vs_retail=svr,asian_vs_eu=mb.get('asian_vs_eu') or [0.0,0.0,0.0],
                                   std=mb.get('std') or [0.0,0.0,0.0],verdict=mb.get('market_verdict'),
                                   open_move=mb.get('open_move')))
        return d
