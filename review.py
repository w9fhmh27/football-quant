"""Paper decisions and verified 90-minute outcomes. Never place orders."""
import csv, json, urllib.request, time, html, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from decision import Engine, parse, CODES, OUT, V
NAMES={}

R=Path('monitor'); JST=timezone(timedelta(hours=9))
def fmt(t):return parse(t).astimezone(JST).strftime('%m/%d %H:%M')
def read(name):
    p=R/name
    return json.loads(p.read_text()) if p.is_file() else {}
def save(name,obj):
    (R/name).write_text(json.dumps(obj,ensure_ascii=False,sort_keys=True,allow_nan=False)+'\n')

def final(row,doc,now):
    head=doc['header'];c=head['competitions'][0];status=c['status']['type']
    if str(head['id'])!=row['id']:raise ValueError('event_id')
    if status['name'] in ('STATUS_CANCELED','STATUS_CANCELLED','STATUS_POSTPONED','STATUS_ABANDONED'):return dict(void=status['name'],checked=now.isoformat())
    if not status.get('completed') or status['name']!='STATUS_FULL_TIME':return None
    sides={t['homeAway']:t for t in c['competitors']}
    if any(str(sides[s]['team']['id'])!=row[s+'_id'] for s in ('home','away')):raise ValueError('team ids')
    start=parse(c['date'])
    if abs((start-parse(row['kick'])).total_seconds())>3600:return dict(void='改期，原预测作废',checked=now.isoformat())
    if parse(row['asof'])>=start: return dict(void='不符合赛前时间要求',checked=now.isoformat())
    if now<=start: return None
    h,a=(int(sides[s]['score']) for s in ('home','away'))
    if min(h,a)<0:raise ValueError('score')
    i=0 if h>a else (2 if a>h else 1)
    d=dict(score=[h,a],outcome=i,checked=now.isoformat(),kick=c['date'])
    if row.get('teams'):
        lg=CODES[row['league']];home,away=row['teams'];day=start.date().isoformat()
        m=dict(match_id='espn_'+row['id'],event_id=row['id'],league=lg,match_date=day,home_team_id=home,away_team_id=away,
               home_name=row['home'],away_name=row['away'],home_espn_id=row['home_id'],away_espn_id=row['away_id'],
               fthg=h,ftag=a,ftr='HDA'[i],status='FINISHED',source='ESPN')
        for t in (doc.get('boxscore') or {}).get('teams',[]):
            prefix=next((s[0] for s in sides if str(sides[s]['team']['id'])==str(t['team']['id'])),None)
            if not prefix:continue
            for x in t.get('statistics',[]):
                k={'totalShots':'s','shotsOnTarget':'st','redCards':'r','yellowCards':'y','wonCorners':'c','foulsCommitted':'f'}.get(x.get('name'))
                if k and str(x.get('displayValue')).isdigit():
                    field=prefix+k;m['as_' if field=='as' else field]=int(x['displayValue'])
        d['match']=m
    return d

def fetch_result(row,now):
    try:
        u='https://site.api.espn.com/apis/site/v2/sports/soccer/'+row['league']+'/summary?event='+str(int(row['id']))
        time.sleep(.2)
        with urllib.request.urlopen(u,timeout=9) as resp:d=final(row,json.load(resp),now)
        if d:d['source']=u
        return row['id'],d,None
    except Exception as e:return row['id'],None,str(e)[:100]

def record(ledger,m,asof):
    key=m['id'];old=ledger.get(key);d=m['decision']
    at=parse(asof)
    if at>=parse(m['kick']):return
    if old and (old['kick']!=m['kick'] or old['home_id']!=m['home_id'] or old['away_id']!=m['away_id']):
        old=None
    if old and at<parse(old.get('closing_asof') or old['asof']):return
    if not old or old['decision']['pick'] is None:
        if old and 'probs' in old['decision'] and 'probs' not in d:return
        item={k:m[k] for k in ('id','home','away','kick','league','home_id','away_id','book','decision','current','opening')}
        item.update(asof=asof,teams=m.get('teams'),version=V)
        ledger[key]=item
    # Keep the first pick immutable. Never invent a timestamp for a legacy quote.
    mb=m.get('multibook') or {}
    ref=mb.get('sharp_probs') or d.get('market')
    if ref and len(ref)==3 and all(0<x<1 for x in ref) and abs(sum(ref)-1)<1e-3:
        ledger[key].update(closing_probs=list(ref),closing_asof=asof,
                           closing_source=mb.get('sharp_source') or d.get('market_source') or m.get('book'))


def closing_value(row,result):
    """Latest observed pre-match price within 30 minutes, only after confirmed FT."""
    j=row['decision']['pick']
    stamp=row.get('closing_asof')
    ref=row.get('closing_probs') or []
    if j is None or not stamp or len(ref)!=3 or 'outcome' not in result or 'void' in result:
        return None
    kick=parse(result.get('kick') or row['kick'])
    if not (parse(row['asof'])<=parse(stamp)<kick and kick-parse(stamp)<=timedelta(minutes=30)):
        return None
    return row['decision']['odds'][j]*ref[j]-1


def totals(ledger,res):
    sample=[]; picks=[]; clvs=[]; ou_sample=[]; summaries=[]; by_ver={}
    for key,r in sorted(ledger.items(),key=lambda p:p[1]['kick'],reverse=True):
        if r.get('league') not in CODES: continue
        d=r['decision'];z=res.get(key,{});j=d['pick'];bet=j is not None
        ver=str(r.get('version') or '1.0')
        vb=by_ver.setdefault(ver,dict(sample=[],picks=[],clvs=[],tracked=0,locked=0))
        vb['tracked']+=1
        if bet and key not in res: vb['locked']+=1
        c_val=closing_value(r,z)
        if c_val is not None:
            clvs.append(c_val); vb['clvs'].append(c_val)
        ret=None; score='待赛果';hit=None
        if 'void' in z:score='作废'
        elif 'outcome' in z:
            i=z['outcome'];score='%d–%d'%tuple(z['score'])
            if 'probs' in d:
                def brier(q):return sum((x-int(k==i))**2 for k,x in enumerate(q))
                hit=int(d['likely']==i);t_row=(hit,brier(d['probs']),brier(d['market']))
                sample.append(t_row); vb['sample'].append(t_row)
            fm=d.get('full_markets') or {}
            if fm.get('over_2_5') is not None and len(z.get('score') or [])==2:
                y_ov=int(sum(z['score'])>=3); po=float(fm['over_2_5'])
                ou_sample.append((int((po>=0.5)==bool(y_ov)),(po-y_ov)**2))
            if bet:
                ret=d['odds'][j]*(i==j)-1;picks.append(ret); vb['picks'].append(ret)
        summaries.append([key,fmt(r['kick']),NAMES.get(r['home'],r['home'])+' vs '+NAMES.get(r['away'],r['away']),fmt(r['asof']),OUT[d['likely']] if 'likely' in d else '—',
                          OUT[j] if bet else d['status'],d['odds'][j] if bet else '',score,'' if ret is None else f'{ret:+.3f}'])
    def pack(s_list,p_list,c_list,tracked,locked):
        n=len(s_list);p=len(p_list)
        return dict(scored=n,hit=sum(t[0] for t in s_list)/n if n else None,brier=sum(t[1] for t in s_list)/n if n else None,
                    market=sum(t[2] for t in s_list)/n if n else None,settled=p,profit=sum(p_list),wins=sum(x>0 for x in p_list),
                    roi=sum(p_list)/p if p else None,clv=round(sum(c_list)/len(c_list),5) if c_list else None,
                    clv_n=len(c_list),tracked=tracked,locked=locked)
    out=pack(sample,picks,clvs,sum(r.get('league') in CODES for r in ledger.values()),sum(r.get('league') in CODES and r['decision']['pick'] is not None and k not in res for k,r in ledger.items()))
    if ou_sample:
        out['ou25_scored']=len(ou_sample)
        out['ou25_hit']=round(sum(x[0] for x in ou_sample)/len(ou_sample),4)
        out['ou25_brier']=round(sum(x[1] for x in ou_sample)/len(ou_sample),5)
    out['by_version']={v:pack(b['sample'],b['picks'],b['clvs'],b['tracked'],b['locked']) for v,b in sorted(by_ver.items())}
    return out,summaries

def review(s,ledger,res,errors):
    stats,rows=totals(ledger,res);s['performance']=stats
    save('performance.json',stats)
    with (R/'review.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['赛事ID','开球 JST','比赛','记录 JST','最高概率','模拟选择','锁定赔率','比分','模拟净收益']);w.writerows(rows)
    lines=['# 五大联赛赛后复盘','','[返回决策页](README.md) · [全部记录](review.csv) · [原始赛果](results.json) · [赛前记录](forecasts.json)','',
           '更新于 '+fmt(s['asof'])+' 日本时间。统计英超、西甲、意甲、德甲、法甲五大联赛。每场仅记一次。首次符合条件的模拟选择立即锁定，之后的变盘不会改写它。无选择的比赛保留最后一次有效的赛前预测。','',
           f"已跟踪 {stats['tracked']} 场，已锁定待结算 {stats['locked']} 场。"]
    if stats['scored']:
        lines+=['',f"已结算预测 {stats['scored']} 场，最高概率方向命中率 {stats['hit']:.1%}。模型 Brier {stats['brier']:.4f}，同期去水市场 {stats['market']:.4f}，越低越好。"]
    else: lines+=['','暂无符合条件的已结算预测，暂不计算命中率。']
    if stats['settled']:
        lines+=['',f"模拟结算 {stats['settled']} 场，命中 {stats['wins']}，净收益 {stats['profit']:+.2f} 单位，收益率 {stats['roi']:+.1%}。"]
    else:lines+=['','尚无已结算的模拟选择，收益率暂不可用。']
    if stats.get('clv') is not None:
        lines+=['',f"已完赛临场参考 CLV（共 {stats['clv_n']} 场）：均值 **{stats['clv']:+.2%}**（>0 表示锁定时拿到了优于临场基准的价格）。"]
    lines+=['','临场参考 CLV 只统计已确认完赛、开球前 30 分钟内有带时间戳报价的模拟选择。使用最后一次赛前采样，排除作废、待赛及无时间戳的旧记录。']
    if len(stats.get('by_version') or {})>1:
        lines+=['','### 按模型版本分账','','| 版本 | 跟踪 | 待结算 | 已结算选择 | 已评分预测 | 方向命中率 | 模型 Brier | 市场 Brier | 净收益 | CLV |','|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for ver,vs in sorted(stats['by_version'].items()):
            hit_s='—' if vs['hit'] is None else f"{vs['hit']:.1%}"
            br_s='—' if vs['brier'] is None else f"{vs['brier']:.4f}"
            mk_s='—' if vs['market'] is None else f"{vs['market']:.4f}"
            clv_s='—' if vs['clv'] is None else f"{vs['clv']:+.2%}"
            lines.append(f"| v{ver} | {vs['tracked']} | {vs['locked']} | {vs['settled']} | {vs['scored']} | {hit_s} | {br_s} | {mk_s} | {vs['profit']:+.2f} | {clv_s} |")
    lines+=['','每次模拟选择按 1 单位等额记账，命中净额为十进制赔率减一，未中记负一。仅采用 ESPN 确认的常规时间完赛结果。取消、确认改期或失效记录不计入收益。','',
            '| 开球 | 比赛 | 模拟选择 | 比分 | 净额 |','|---|---|---|---|---:|']
    for row in rows[:80]: lines.append(f'| {row[1]} | {row[2]} | {row[5]} {row[6]} | {row[7]} | {row[8]} |')
    if errors: lines+=['','本轮有 '+str(len(errors))+' 场结果或计算待核对，见运行记录。']
    (R/'review.md').write_text('\n'.join(lines)+'\n')

def run(s):
    now=parse(s['asof']);R.mkdir(exist_ok=True);ledger=read('forecasts.json');res=read('results.json');errors={}
    active={g['id'] for g in s['games']}
    due=[m for k,m in ledger.items() if m.get('league') in CODES and k not in res and k not in active and now-parse(m['kick'])>timedelta(minutes=100)]
    due.sort(key=lambda r:r.get('last_checked',''))
    with ThreadPoolExecutor(4) as pool:
        for k,answer,err in pool.map(lambda row:fetch_result(row,now),due[:40]):
            ledger[k]['last_checked']=s['asof']
            if answer:res[k]=answer
            if err:errors[k]=err
    save('results.json',res)
    engine=Engine(res)
    for m in s['games']:
        try: d=engine.evaluate(m,now)
        except Exception as exc:
            errors[m['id']]=str(exc)[:110];d=dict(pick=None,status='观望',reason='模型计算异常，等待核查')
        m['decision']=d
        if m['id'] not in res and now<parse(m['kick']):record(ledger,m,s['asof'])
        r=ledger.get(m['id'])
        if r and r['decision']['pick'] is not None:
            j=r['decision']['pick'];m['locked']=dict(asof=r['asof'],pick=j,odds=r['decision']['odds'][j])
        print('MODEL',m['id'],m.get('teams'),d['status'],d['reason'],d.get('probs'))
    save('forecasts.json',ledger);review(s,ledger,res,errors)
    s['model_errors']=errors;s['decision_version']=V
    print('REVIEW',s['performance'],'errors',errors)
