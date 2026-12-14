"""Read-only pre-match observations. Times in stored data are UTC."""
import json, re, gzip, time, math, urllib.request, os, csv, html, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter

ROOT=Path('monitor')
LG={'eng.1':'英超','eng.2':'英冠','esp.1':'西甲','ita.1':'意甲','ger.1':'德甲','fra.1':'法甲','ned.1':'荷甲','por.1':'葡超','bel.1':'比甲'}
NAMES={'Hull City':'赫尔城','Tottenham Hotspur':'热刺','Atalanta':'亚特兰大','Genoa':'热那亚','Juventus':'尤文图斯','Monza':'蒙扎','AC Monza':'蒙扎','Espanyol':'西班牙人','Celta Vigo':'塞尔塔','Benfica':'本菲卡','Braga':'布拉加','Sporting Braga':'布拉加','Celta de Vigo':'塞尔塔','AS Monaco':'摩纳哥','SL Benfica':'本菲卡'}
UTC=timezone.utc
JST=timezone(timedelta(hours=9))
now=datetime.now(UTC).replace(microsecond=0)
end=now+timedelta(days=7)

def parse(t): return datetime.fromisoformat(t.replace('Z','+00:00'))
def stamp(t): return parse(t).astimezone(JST).strftime('%m/%d %H:%M')
def encode(obj): return json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':'))
def load(file,default): return json.loads(file.read_text()) if file.is_file() else default

def num(x):
    try: v=float(str(x).strip().lstrip('ouOU').replace('−','-'))
    except (TypeError,ValueError): return None
    return v if math.isfinite(v) else None

def decimal(x):
    if str(x).upper() in ('EVEN','EV'): return 2.0
    a=num(x)
    if a is None or abs(a)<100: return None
    return round(1+(a/100 if a>0 else -100/a),3)

def prices(o,phase):
    def field(m,s,k='odds'):
        return (((o.get(m) or {}).get(s) or {}).get(phase) or {}).get(k)
    def american(m,s,fallback=None):
        z=field(m,s)
        return decimal(fallback if phase=='close' and z is None else z)
    r={}
    for side,key in [('home','h'),('draw','d'),('away','a')]:
        old=o.get(side+'TeamOdds' if key!='d' else 'drawOdds') or {}
        r[key]=american('moneyline',side,old.get('moneyLine'))
        if key!='d': r['s'+key]=american('pointSpread',side,old.get('spreadOdds'))
    for side in ['over','under']: r[side]=american('total',side,o.get(side+'Odds'))
    r['line']=num(field('pointSpread','home','line'))
    r['total']=num(field('total','over','line'))
    if phase=='close':
        if r['line'] is None: r['line']=num(o.get('spread'))
        if r['total'] is None: r['total']=num(o.get('overUnder'))
    return {k:v for k,v in r.items() if v is not None}

def fetch(key):
    league,date=key
    url=f'https://site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard?dates={date}'
    for trial in range(2):
        try:
            time.sleep(.18+trial)
            with urllib.request.urlopen(url,timeout=7) as resp:
                data=json.load(resp)
            if not isinstance(data.get('events'),list): raise ValueError('No events array')
            found=[];skipped=0
            for e in data['events']:
                if not e or not e.get('competitions'):
                    skipped+=1;continue
                c=e['competitions'][0]; ts=parse(c['date'])
                if not now<ts<=end or c['status']['type']['state']!='pre': continue
                if any(x in c['status']['type']['name'] for x in ('CANCEL','POSTPON','SUSPEND')): continue
                t={v['homeAway']:v['team'] for v in c['competitors']}
                m=dict(id=str(e['id']),league=league,kick=c['date'],home=t['home']['displayName'],away=t['away']['displayName'],
                       home_id=str(t['home']['id']),away_id=str(t['away']['id']),source=url,home_color=t['home'].get('color'),away_color=t['away'].get('color'),home_abbr=t['home'].get('abbreviation'),away_abbr=t['away'].get('abbreviation'))
                book=next((o for o in c.get('odds') or [] if isinstance(o,dict) and str((o.get('provider') or {}).get('id'))=='100'),None)
                try:
                    opening=prices(book,'open') if book else {}
                    current=prices(book,'close') if book else {}
                except (TypeError,ValueError,AttributeError):
                    opening={};current={};skipped+=1
                found.append(dict(m,book='DraftKings',opening=opening,current=current))
            return found,(f'{LG[league]} {date} 数据不全 {skipped} 场' if skipped else None)
        except Exception as exc: err=type(exc).__name__+' '+str(exc)[:85]
    return [],f'{LG[league]} {date} {err}'

LABEL={'line':'主让球','total':'大小球','h':'主胜','d':'平局','a':'客胜','sh':'主水','sa':'客水','over':'大','under':'小'}
def fmt(key,v):
    if v is None: return '—'
    if key=='line': return ('+' if v>0 else '')+f'{v:g}'
    if key=='total': return f'{v:g}'
    return f'{v:.2f}'

def compare(old,cur):
    out=[]
    for k in LABEL:
        if k not in cur or k not in old: continue
        if k in ('over','under') and old.get('total')!=cur.get('total'): continue
        if k in ('sh','sa') and old.get('line')!=cur.get('line'): continue
        x,y=old[k],cur[k]
        if fmt(k,x)==fmt(k,y): continue
        out.append(dict(key=k,before=x,after=y,flag=k in ('line','total') or abs(y-x)>=.099999))
    return out

def changes(diff):
    return ' · '.join(LABEL[d['key']]+' '+fmt(d['key'],d['before'])+' → '+fmt(d['key'],d['after']) for d in diff)

def trio(q): return ' / '.join(fmt(k,q.get(k)) for k in ('h','d','a'))
def line(q): return fmt('line',q.get('line'))+'  ('+' / '.join(fmt(k,q.get(k)) for k in ('sh','sa'))+')'
def total(q): return fmt('total',q.get('total'))+'  ('+' / '.join(fmt(k,q.get(k)) for k in ('over','under'))+')'
def name(x):return NAMES.get(x,x)
def matchup(m): return name(m['home'])+' vs '+name(m['away'])

def observe():
    prev=load(ROOT/'state.json',{})
    index={};errors=[]
    jobs=[(lg,(now.date()+timedelta(days=i)).strftime('%Y%m%d')) for i in range(8) for lg in LG]
    with ThreadPoolExecutor(4) as pool:
        for group,err in pool.map(fetch,jobs):
            if err: errors.append(err)
            for m in group: index[m['id']]=m
    rows=sorted(index.values(),key=lambda m:(m['kick'],m['id']))
    newstate={k:v for k,v in prev.items() if parse(v['kick'])>now}
    for m in rows:
        k=m['id']; p=prev.get(k,{})
        if any(p.get(x)!=m[x] for x in ('home_id','away_id','book','kick')): p={}
        if not all(k in p.get('current',{}) for k in 'hda'): p={}
        m['last']=p.get('asof');m['prior']=p.get('current',{})
        m['moves']=compare(m['prior'],m['current']);m['alert']=any(d['flag'] for d in m['moves'])
        m['vs_open']=compare(m['opening'],m['current'])
        if m['current']:
            newstate[k]={x:m[x] for x in ('home_id','away_id','book','kick','current')}
            newstate[k]['asof']=now.isoformat()
    return dict(asof=now.isoformat(),expires=(now+timedelta(minutes=60)).isoformat(),requests=len(jobs),errors=errors,games=rows),newstate


from championship import NAMES as ENGLISH_NAMES, refresh
NAMES.update(ENGLISH_NAMES)
from decision import OUT
from review import run as make_decisions

def action(m):
    d=m['decision'];j=d['pick']
    if j is not None:return '模拟选'+OUT[j]+' @ '+format(d['odds'][j],'.2f')
    return d['status']

def top_summary(s):
    games=s['games']; picks=[g for g in games if g['decision']['pick'] is not None];n=sum('probs' in m['decision'] for m in games)
    p=s['performance'];due=p['locked']
    out=['## 九联赛本轮建议','',f"**{len(games)} 场赛程 · {n} 场可评估 · {len(picks)} 场达标**",'']
    if not picks:out+=['**暂不选择。** '+('当前没有比赛同时满足筛选条件。' if n else '等待完整赛程与报价。'),'']
    else:
        for m in picks:
            d=m['decision'];j=d['pick'];out+=['**'+matchup(m)+'　'+action(m)+'**','',f"模型 {d['probs'][j]:.1%} · 模拟 EV {d['ev'][j]:+.1%} · 赔率低于 {d['threshold']:.2f} 需重新评估。",'']
    out+=['> 仅供模拟复盘。九联赛历史检验中模型未超过市场基准。所有选择只对应本页所列报价，变盘或开赛后失效。','',
          '[英冠球员档案](squads.md) · [赛后复盘](review.md) · [算法与验证](../MODEL.md) · [决策明细](decisions.csv)','',
          '| 比赛 · 主队在前 | 概率最高 | 当前判断 |','|---|---|---|']
    for m in games:
        d=m['decision'];j=d.get('likely'); likely='—' if j is None else OUT[j]+' '+format(d['probs'][j],'.1%')
        out.append('| '+html.escape(matchup(m))+' | '+likely+' | **'+action(m)+'** |')
    out+=['',f"模拟记录已锁定 {due} 场待结算，累计结算 {p['settled']} 场。点击下方比赛可查看全部概率、盘口变化和筛选原因。",'']
    if s.get('model_errors'):out+=['> 本轮有 '+str(len(s['model_errors']))+' 项计算或赛果待复核。','']
    return out

def explain(m):
    d=m['decision'];out=['**'+action(m)+'**　'+d['reason'],'']
    if m.get('locked'):
        v=m['locked'];out+=['已锁定的首个模拟记录　'+stamp(v['asof'])+'　'+OUT[v['pick']]+' @ '+format(v['odds'],'.2f')+'。该记录保留用于复盘。','']
    if 'probs' not in d:return out
    j=d['best'];out+=['| 方向 | 模型 | 市场去水 | EV |','|---|---:|---:|---:|']
    for i,k in enumerate(OUT):out.append(f"| {k} | {d['probs'][i]:.1%} | {d['market'][i]:.1%} | {d['ev'][i]:+.1%} |")
    out+=['',f"EV 最高为{OUT[j]}。当前 {d['odds'][j]:.2f}，按本轮概率推算，过筛价至少 {d['threshold']:.2f}。赔率变化后需重新计算。",'',
          f"该方向基础模型 {d['base'][j]:.1%}，变盘模型 {d['steam'][j]:.1%}。从开盘到本轮，去水概率变化 {100*d['shift'][j]:+.2f} 个百分点。",'',
          f"历史样本截至 {d['through']}，主队 {d['samples'][0]} 场，客队 {d['samples'][1]} 场。近六场场均积分差 {d['form_diff']:+.2f}，休息天数差 {d['rest']:+.0f} 天。",'']
    return out

def export_decisions(s):
    with (ROOT/'decisions.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f);w.writerow(['快照 JST','开赛 JST','赛事','主队','客队','判断','原因','方向','当前赔率','基础概率','变盘概率','模型概率','市场去水概率','模型EV','开盘以来变化','编号'])
        for m in s['games']:
            d=m['decision']
            for i,label in enumerate(OUT):
                w.writerow([stamp(s['asof']),stamp(m['kick']),LG[m['league']],name(m['home']),name(m['away']),action(m),d['reason'],label]+[round(d[k][i],6) if k in d else '' for k in ['odds','base','steam','probs','market','ev','shift']]+[m['id']])

def artwork(rows,asof,expires,errors):
    priced=[m for m in rows if m['current']]; first=sorted(priced,key=lambda m:(m['decision']['pick'] is None,not m['alert'],m['kick']))[:6]
    height=230+len(first)*272
    a=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 700 {height}" width="700" height="{height}">']
    ink='#edf4fa'; muted='#acbfd2'; green='#6bf0bd'; gold='#ffc56e'; gray='#274358'
    def rect(x,y,w,h,fill,r=0): a.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"/>')
    def text(x,y,s,size=21,color=ink,weight=500,anchor='start'):
        a.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-family="Arial, PingFang SC, Microsoft YaHei, sans-serif" font-weight="{weight}" text-anchor="{anchor}">{html.escape(str(s))}</text>')
    rect(0,0,700,height,'#0a1826',22);rect(26,30,7,31,green,3)
    text(46,57,'九联赛 · 赛前决策',30,ink,700);text(675,54,'JST   '+stamp(asof),23,green,'600','end')
    for i,(val,label) in enumerate([(len(priced),'有报价'),(sum(bool(m['moves']) for m in priced),'发生变化'),(sum(m['alert'] for m in priced),'重点变动')]):
        x=28+i*226;text(x,113,val,35,gold if i==2 else ink,700);text(x+61,111,label,21,muted)
    text(28,154,'部分请求失败' if errors else '未来 7 天',20,gold if errors else muted)
    text(671,154,'超过 '+stamp(expires)+' 请检查更新',20,muted,500,'end')
    for i,m in enumerate(first):
        y=176+272*i;rect(16,y,668,258,'#11283b',16)
        text(36,y+36,LG[m['league']]+'   '+stamp(m['kick']),22,green,600)
        tag='重点变动' if m['alert'] else '有变化' if m['moves'] else '与上次一致' if m['last'] else '首次采集'
        text(662,y+36,action(m)+' · '+tag,20,gold if m['alert'] else green,600,'end')
        title=matchup(m);size=min(30, int(612/max(1,sum(.59 if ord(x)<128 else 1 for x in title))))
        text(36,y+79,title,size,ink,700);rect(36,y+96,628,1,gray)
        for x,label in [(36,'胜 / 平 / 负'),(390,'主队让球'),(557,'大小球')]: text(x,y+130,label,21,muted)
        q=m['current'];o=m['opening'];p=m['prior']
        for x,keys,func in [(36,'hda',trio),(390,['line'],lambda r:fmt('line',r.get('line'))),(557,['total'],lambda r:fmt('total',r.get('total')))]:
            text(x,y+168,func(q),26,gold if any(d['key'] in keys for d in m['moves']) else ink,700)
        text(36,y+205,'初盘   '+trio(o),20,muted);text(390,y+205,fmt('line',o.get('line')),20,muted);text(557,y+205,fmt('total',o.get('total')),20,muted)
        text(36,y+237,'上次   '+trio(p),20,muted);text(390,y+237,fmt('line',p.get('line')),20,muted);text(557,y+237,fmt('total',p.get('total')),20,muted)
    text(28,height-18,'模拟选择优先 · 下方可展开全部场次' if first else '本轮没有可用报价，请查看下方采集状态。',19,muted)
    a.append('</svg>');return ''.join(a)

def publish(s,state):
    ROOT.mkdir(exist_ok=True); hist=ROOT/'history';hist.mkdir(exist_ok=True)
    rows=s['games'];asof=s['asof'];expires=s['expires'];err=s['errors'];fresh=[m for m in rows if m['current']]
    day=now.astimezone(JST).strftime('%Y-%m-%d')
    with (hist/(day+'.jsonl')).open('a',encoding='utf8') as f: f.write(encode(s)+'\n')
    (ROOT/'state.json').write_text(encode(state)+'\n')
    (ROOT/'latest.json').write_text(json.dumps(s,ensure_ascii=False,indent=2)+'\n')
    (ROOT/'board.svg').write_text(artwork(rows,asof,expires,err))
    with (ROOT/'prices.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f);w.writerow(['日本时间','联赛','开球时间','主队','客队','时间点',*LABEL,'来源','赛事编号'])
        for m in rows:
            for k,label in [('opening','初盘'),('prior','上次'),('current','当前')]:
                if m[k]:w.writerow([stamp(asof) if k=='current' else stamp(m['last']) if k=='prior' else '',LG[m['league']],stamp(m['kick']),m['home'],m['away'],label,*[m[k].get(p) for p in LABEL],m['book'],m['id']])
    highlights=load(ROOT/'changes.json',[])
    for m in rows:
        if m['moves']: highlights.insert(0,dict(league=m['league'],time=asof,id=m['id'],game=matchup(m),change=changes(m['moves']),alert=m['alert']))
    highlights=highlights[:200];(ROOT/'changes.json').write_text(encode(highlights)+'\n')
    lines=['# 九联赛 · 赛前决策与盘口监控','',f"日本时间 **{stamp(asof)}** 采集 · **{stamp(expires)}** 之后如未更新请视为过期。",'',
           f"[刷新记录](https://github.com/w9fhmh27/football-quant-data/actions/workflows/odds.yml) · [盘口表格](prices.csv) · [历史快照](history) · [最新数据](latest.json)",'']
    if s.get('squads_error'): lines+=['> 球员名单更新暂不可用。','']
    lines+=top_summary(s)
    export_decisions(s)
    if err: lines.extend([f'> ⚠️ {len(err)} / {s["requests"]} 个联赛日期请求异常，以下仅显示本轮成功返回的报价。',''])
    if not fresh: lines.extend(['> 本轮无可用报价。暂无报价不代表没有比赛。',''])
    lines+=['![本轮赛前盘口概览](board.svg)','',f"共 {len(rows)} 场赛程，{len(fresh)} 场有报价。概览最多展示 6 场，下方按日本开球时间排列。",'']
    alerts=[m for m in rows if m['alert']]
    if alerts:
        lines+=['## 本轮重点变化','']+['- **'+matchup(m)+'**　'+changes(m['moves']) for m in alerts]+['']
    lines+=['## 全部比赛','', '让球按主队显示，负数为主让，正数为主受让。括号内为主 / 客或大 / 小的十进制赔率。点开比赛查看对比。','']
    for m in rows:
        tag='🟠 ' if m['alert'] else '🔹 ' if m['moves'] else ''
        lines+=['<details>','<summary>'+html.escape(tag+stamp(m['kick'])+' · '+LG[m['league']]+' · '+matchup(m)+(' · 暂无报价' if not m['current'] else ''))+'</summary>','']
        lines+=explain(m)
        if m['current']:
            lines+=['| 时间点 | 胜 / 平 / 负 |','|---|---|']
            parts=[('初盘',m['opening']),('上次',m['prior']),('当前',m['current'])]
            for label,q in parts:lines.append(f'| {label} | {trio(q)} |')
            lines+=['','| 时间点 | 主队让球 | 大小球 |','|---|---|---|']
            for label,q in parts:lines.append(f'| {label} | {line(q)} | {total(q)} |')
            lines+=['','**比初盘**　'+(changes(m['vs_open']) or ('可比项无变化' if m['opening'] else '未提供初盘')),'',
                    '**比上次**　'+((stamp(m['last'])+'　'+(changes(m['moves']) or '可比项无变化')) if m['last'] else '首次采集，尚无对照')]
        lines+=['',f"[ESPN 赛事](https://www.espn.com/soccer/match/_/gameId/{m['id']}) · {m['id']}",'','</details>','']
    lines+=['## 最近变化','']
    if not highlights: lines+=['自记录开始，尚无需要列出的价格变化。','']
    for h in highlights[:12]: lines.append('- '+stamp(h['time'])+'　'+('🟠 ' if h['alert'] else '')+h['game']+'　'+h['change'])
    lines+=['','[最近 200 条变化](changes.json)','', '## 采集说明','',
            '- 数据来自 ESPN 展示的 DraftKings 赛前报价。仅代表这一家，时间为抓取时间，来源可能延迟。初盘取来源提供的 open，当前为赛前最新可见报价。',
            '- 监控未来 7 天内的英超、英冠、西甲、意甲、德甲、法甲、荷甲、葡超、比甲。每小时第 9 和 39 分计划运行，GitHub 可能延迟，需要刷新页面查看最新结果。',
            '- 同一场让球或总进球线改变，或同盘口十进制赔率较上次变化至少 0.10，标记为重点。缺失用横线表示，不补造。首次、改期或变更球队时重新建立基线。',
            '- 仅在本页显示提示。未连接交易或外部推送。']
    if err:lines+=['','### 本次未返回的请求','']+['- '+html.escape(e) for e in err]
    (ROOT/'README.md').write_text('\n'.join(lines)+'\n')
    print('Snapshot',asof,'games',len(rows),'priced',len(fresh),'compared',sum(bool(m['last']) for m in rows),'alerts',len(alerts),'errors',len(err))
    for m in fresh[:6]:print('QUOTE',matchup(m),trio(m['current']),line(m['current']),total(m['current']))
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
            print(f"[查看监控页](https://github.com/w9fhmh27/football-quant-data/blob/main/monitor/README.md) · 赛程 {len(rows)} · 报价 {len(fresh)} · 重点变化 {len(alerts)} · 请求失败 {len(err)}",file=f)

if __name__=='__main__':
    snapshot,state=observe()
    assert snapshot['requests']==8*len(LG)==72
    assert all(g['league'] in LG for g in snapshot['games'])
    make_decisions(snapshot)
    try:refresh(now)
    except Exception as e:
        print('Roster refresh failed:',type(e).__name__);snapshot['squads_error']=True
    publish(snapshot,state)
