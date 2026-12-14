"""Offline study with time split. Run at repo root with Python 3.11+. No live scores written."""
import json,gzip,sys,collections,pathlib
sys.path.insert(0,'core')
from layer2_model.train_meta import build_causal_dataset
from layer2_model.ml_fusion import MultinomialMetaLearner, BASE_FEATURE_NAMES, STEAM_FEATURE_NAMES
from layer2_model.quant_baseline import power_devig
from layer2_model.features_elo import compute_steam_move
from layer2_model.metrics import brier_score, log_loss
from collections import defaultdict

from statistics import mean
TOP5={'E0','D1','I1','SP1','F1'}
lg=defaultdict(list)
for m in map(json.loads,gzip.open('foundation/matches.jsonl.gz','rt')):
    if m['league'] in TOP5 and m['match_date']<='2026-12-09':lg[m['league']].append(m)
allrows={m['match_id']:m for rows in lg.values() for m in rows}
# Align the comparison with the opening and latest prices used at inference time.
def data(key):
    rows=[]
    for m in lg[key]:
        x=m.copy()
        for k in 'hda':
            x['sharp_'+k]=m.get('avg_close_'+k)
            x['bfe_open_'+k]=m.get('avg_open_'+k)
            x['bfe_close_'+k]=m.get('avg_close_'+k)
        rows.append(x)
    return build_causal_dataset({key:rows},leagues=[key])
rows=sum(map(data,sorted(lg)),[])
rows=[r for r in rows if all(allrows[r['match_id']].get('avg_'+s+'_'+k) for k in 'hda' for s in ['close','open'])]
train=[r for r in rows if r['match_date']<'2026-07-01'];test=[r for r in rows if r['match_date']>='2026-07-01']
print('split',len(train),len(test),max(r['match_date'] for r in train),min(r['match_date'] for r in test),max(r['match_date'] for r in test))
def fit(k):
    return MultinomialMetaLearner(BASE_FEATURE_NAMES if k=='x_base' else STEAM_FEATURE_NAMES,l2_lambda=1.0,lr=.05,epochs=100,market_offset=True).fit([r[k] for r in train],[r['y'] for r in train])
a,b=map(fit,['x_base','x_steam'])
metrics=defaultdict(list);returns=[]
for r in test:
    m=allrows[r['match_id']];prices=[m['avg_close_'+x] for x in 'hda']
    pa=a.predict_probs(r['x_base']);pb=b.predict_probs(r['x_steam']);probs=[(x+y)/2 for x,y in zip(pa,pb)]
    for label,pr in [('model',probs),('market',r['p_mkt'])]:
        metrics[label].append(brier_score(pr,r['ftr']))
        metrics[label+'_ll'].append(log_loss(pr,r['ftr']))
        metrics[label+'_hit'].append(int(max(range(3),key=pr.__getitem__)==r['y']))
        metrics[label+'_draw'].append(pr[1])
    ev=[p*o-1 for p,o in zip(probs,prices)];j=max(range(3),key=ev.__getitem__)
    if ev[j]>=.05 and min(pa[j],pb[j])*prices[j]>1 and r['p_mkt'][j]-r['p_open'][j]>=-.02:
        returns.append(prices[j]*(j==r['y'])-1)
metrics['actual_draw']=[int(r['y']==1) for r in test]
print('scores',{k:round(mean(v),5) for k,v in metrics.items()});print('screen',len(returns),sum(r>0 for r in returns),sum(returns),sum(returns)/max(1,len(returns)))
