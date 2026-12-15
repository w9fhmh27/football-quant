"""Read-only pre-match observations. Times in stored data are UTC."""
import json, re, gzip, time, math, urllib.request, urllib.parse, os, csv, html, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter

ROOT=Path('monitor')
LG={'eng.1':'英超','esp.1':'西甲','ita.1':'意甲','ger.1':'德甲','fra.1':'法甲'}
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
    return dict(asof=now.isoformat(),expires=(now+timedelta(minutes=30)).isoformat(),requests=len(jobs),errors=errors,games=rows),newstate


NAMES.update({"Frosinone":"弗罗西诺内","Lazio":"拉齐奥","Bayern Munich":"拜仁","Werder Bremen":"不来梅","Lecce":"莱切","Internazionale":"国际米兰","Brentford":"布伦特福德","Newcastle United":"纽卡斯尔","Sevilla":"塞维利亚","Racing Santander":"桑坦德","Sassuolo":"萨索洛","Parma":"帕尔马","SV Elversberg":"埃弗斯堡","Hamburg SV":"汉堡","Mainz":"美因茨","FC Cologne":"科隆","FC Augsburg":"奥格斯堡","SC Paderborn 07":"帕德博恩","Bayer Leverkusen":"勒沃库森","Eintracht Frankfurt":"法兰克福","AFC Bournemouth":"伯恩茅斯","Coventry City":"考文垂","Manchester City":"曼城","Leeds United":"利兹联","Fulham":"富勒姆","Valencia":"巴伦西亚","AC Milan":"AC米兰","Como":"科莫","Liverpool":"利物浦","Osasuna":"奥萨苏纳","Villarreal":"比利亚雷亚尔","RB Leipzig":"莱比锡","Borussia Dortmund":"多特蒙德","AS Roma":"罗马","Barcelona":"巴萨","Real Sociedad":"皇家社会","Fiorentina":"佛罗伦萨","Bologna":"博洛尼亚","Rayo Vallecano":"巴列卡诺","Málaga":"马拉加","Torino":"都灵","Cagliari":"卡利亚里","Venezia":"威尼斯","Sunderland":"桑德兰","Crystal Palace":"水晶宫","Brighton & Hove Albion":"布赖顿","Ipswich Town":"伊普斯","Nottingham Forest":"诺丁汉森林","Everton":"埃弗顿","SC Freiburg":"弗赖堡","VfB Stuttgart":"斯图加特","Atlético Madrid":"马竞","Arsenal":"阿森纳","Manchester United":"曼联","1. FC Union Berlin":"柏林联合","TSG Hoffenheim":"霍芬海姆","Udinese":"乌迪内斯","Getafe":"赫塔费","Levante":"莱万特","Alavés":"阿拉维斯","Elche":"埃尔切","Schalke 04":"沙尔克04","Borussia Mönchengladbach":"门兴","Napoli":"那不勒斯","Deportivo":"拉科鲁尼亚","Real Madrid":"皇马","Burnley":"伯恩利","Southampton":"南安普顿"})
from cn_strategy import evaluate_cn_board
from decision import OUT, V
from paper import record_board, cn_review
from lineups import archive_old_logs, enrich_pre_kickoff_lineups
from multibook import enrich as enrich_multibook
from review import run as make_decisions

NAMES.update({"Chelsea":"切尔西","West Ham United":"西汉姆联","Aston Villa":"阿斯顿维拉","Wolverhampton Wanderers":"狼队","Leicester City":"莱斯特城","Paris Saint-Germain":"巴黎圣日耳曼","Marseille":"马赛","Lyon":"里昂","Lille":"里尔","Strasbourg":"斯特拉斯堡","Nice":"尼斯","Toulouse":"图卢兹","Rennes":"雷恩","Lorient":"洛里昂","Lens":"朗斯","Angers":"昂热","Nantes":"南特","Brest":"布雷斯特","Paris FC":"巴黎FC","Bordeaux":"波尔多","AJ Auxerre":"欧塞尔","Le Havre AC":"勒阿弗尔","Metz":"梅斯","Saint-Etienne":"圣埃蒂安","Real Betis":"贝蒂斯","Athletic Club":"毕尔巴鄂","Mallorca":"马略卡","Girona":"赫罗纳","Sporting CP":"葡萄牙体育","FC Porto":"波尔图","Rio Ave":"里奥阿维","FC Famalicao":"法马利康","Famalicao":"法马利康","Vitória SC":"吉马良斯","VfL Wolfsburg":"沃尔夫斯堡","Werder Bremen":"不来梅","1. FC Heidenheim 1846":"海登海姆","St. Pauli":"圣保利","Eintracht Frankfurt":"法兰克福","AFC Ajax":"阿贾克斯","Inter Milan":"国际米兰","Inter":"国际米兰","Monaco":"摩纳哥","FC Barcelona":"巴塞罗那","Tottenham":"热刺","FC Bayern München":"拜仁","ACF Fiorentina":"佛罗伦萨","Roma":"罗马","Juventus":"尤文图斯","Manchester United":"曼联"})
def cn_market(mode,day,when):
    url=('https://www.cpbao.com/jczq/scheme%21editNew.action?passMode=SINGLE&playType=SPF' if mode=='single' else 'https://cpbao.com/jczq/scheme%21editNew.action?passMode=PASS&playType=SPF')
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=12) as response:
        page=response.read().decode('utf-8')
    data={}
    if '胜平负' not in page or 'mk="' not in page:raise ValueError('listing missing')
    for tr in re.findall(r'<tr\b[^>]*>.*?</tr>',page,re.I|re.S):
        row=' '.join(html.unescape(re.sub('<[^>]+>',' ',tr)).split())
        mk=re.search(r'mk="(\d{8})-(\d{3})"',tr)
        if not mk or mk[1]!=day.strftime('%Y%m%d') or 'end="false"' not in tr:continue
        nm=re.match(r'(周[一二三四五六日天])\s*(\d{3})\s+(\S+)',row)
        kt=re.search(r'比赛开始时间[：:](\d{4}-\d\d-\d\d \d\d:\d\d)',tr)
        et=re.search(r'endtime="(\d{4}-\d\d-\d\d \d\d:\d\d)"',tr)
        pair=re.search(r'\d\d:\d\d\s+(?:\[[^\]]*\]\s*)?(\S+)\s+vs\s+(\S+?)\s*(?:\[[^\]]*\]\s*)?0\s+(\d+\.\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)(?:\s+([+-]\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)\s+(\d+\.\d+))?',row,re.I)
        if not(nm and kt and et and pair and mk[2]==nm[2]):continue
        kick=parse(kt[1]+'+08:00');endtime=parse(et[1]+'+08:00')
        if endtime.date()!=day or not when<endtime<=kick:continue
        prices=[float(x) for x in pair.groups()[2:5]]
        if not all(1<x<100 for x in prices):continue
        rec=dict(league=nm[3],home=pair[1],away=pair[2],kick=kick.isoformat(),until=endtime.isoformat(),sp=prices)
        if pair[6] and pair[7] and pair[8] and pair[9]:
            rq_prices=[float(pair[7]),float(pair[8]),float(pair[9])]
            if all(1<x<100 for x in rq_prices):
                rec.update(rq_line=int(pair[6]),rq_sp=rq_prices)
        data[nm[1]+nm[2]]=rec
    return data

def daily(s):
    when=parse(s['asof']).astimezone(timezone(timedelta(hours=8)))
    day=when.date()
    info=dict(day=day.isoformat(),asof=s['asof'],expires=s['expires'],ok=False,issues=len(s['errors']),listed=0,matched=0,scored=0,singles=0,entries=[])
    try:
        with ThreadPoolExecutor(2) as pool:
            singles,offers=pool.map(lambda mode:cn_market(mode,day,when),['single','pass'])
        offers={**offers,**singles}
        alias={'曼彻斯特城':'曼城','曼彻斯特联':'曼联','诺丁汉':'诺丁汉森林','埃弗顿':'埃弗顿','纽卡斯尔联':'纽卡斯尔','纽卡':'纽卡斯尔','莱切城':'莱斯特城','狼队':'狼队','亚特兰':'亚特兰大','国米':'国际米兰','尤文':'尤文图斯','皇马':'皇家马德里','巴萨':'巴塞罗那','马竞':'马德里竞技','马德里竞技':'马德里竞技','拉科':'拉科鲁尼亚','莱比锡红牛':'莱比锡','拜仁慕尼黑':'拜仁','霍芬海姆':'霍芬海姆','葡国民':'马德拉国民','维拉':'阿斯顿维拉','瓦伦西亚':'巴伦西亚','布莱顿':'布赖顿','毕尔巴鄂竞技':'毕尔巴鄂','皇家贝蒂斯':'贝蒂斯','里斯本竞技':'葡萄牙体育','多特':'多特蒙德','门兴格拉德巴赫':'门兴','热刺':'托特纳姆热刺'}
        norm=lambda x:alias.get(name(x),name(x))
        info['listed']=len(offers)
        cn_multi=[]
        for num,o in offers.items():
            hits=[g for g in s['games'] if LG[g['league']]==o['league'] and parse(g['kick'])==parse(o['kick']) and all(norm(g[k])==norm(o[k]) for k in ('home','away'))]
            if len(hits)!=1:continue
            g=hits[0];d=g['decision'];single=num in singles
            info['matched']+=1;info['singles']+=int(single);info['scored']+=int('probs' in d)
            item=dict(id=g['id'],num=num,league=o['league'],home=o['home'],away=o['away'],kick=o['kick'],until=o['until'],single=single,valid=False)
            info['entries'].append(item)
            mb=g.get('multibook') or {}
            ref_p=d.get('probs')
            if ref_p:
                cn_evs=[round(ref_p[i]*o['sp'][i]-1,5) for i in range(3)]
                bj=max(range(3),key=cn_evs.__getitem__)
                tr=mb.get('trend') or {}
                cn_entry=dict(id=g['id'],ready=d['ready'],num=num,league=o['league'],home=o['home'],away=o['away'],kick=o['kick'],until=o['until'],single=single,
                              cn_sp=o['sp'],sharp_source=mb.get('sharp_source',g.get('book')),book_count=mb.get('book_count',1),
                              model_probs=list(ref_p),sharp_probs=mb.get('sharp_probs'),cn_ev=cn_evs,best_side=OUT[bj],best_ev=cn_evs[bj],
                              shift=d.get('shift') or [0,0,0],lead_side=tr.get('lead_side'),
                              trend_tag=tr.get('tag','—'),lead_delta=tr.get('lead_delta',0.0))
                if 'rq_line' in o and 'rq_sp' in o:
                    fm=d.get('full_markets') or {}
                    rq_key=f"{o['rq_line']:+d}"
                    rq_p=(fm.get('hhad') or {}).get(rq_key)
                    cn_entry.update(rq_line=o['rq_line'],rq_sp=o['rq_sp'])
                    if rq_p:
                        rq_evs=[round(rq_p[i]*o['rq_sp'][i]-1,5) for i in range(3)]
                        rj=max(range(3),key=rq_evs.__getitem__)
                        cn_entry.update(rq_probs=rq_p,rq_ev=rq_evs,rq_best_side=OUT[rj],rq_best_ev=rq_evs[rj])
                cn_multi.append(cn_entry)
        cn_plan=evaluate_cn_board(cn_multi)
        for item in info['entries']:
            leg=next((x for x in cn_plan['singles'] if x['id']==item['id'] and x['handicap']==0),None)
            if leg:
                item.update(valid=True,side=leg['side'],sp=leg['sp'],p=leg['prob'],ev=leg['ev'])
        info['ok']=True
        print('CN inputs',len(offers),'matched',info['matched'],'single',info['singles'],'pass',sum(m['valid'] for m in info['entries']),'plan_s',len(cn_plan['singles']),'plan_p',len(cn_plan['parlays']))
    except Exception as exc:
        print('CN unavailable',type(exc).__name__)
        info.update(ok=False,entries=[])
        cn_multi=[];cn_plan=evaluate_cn_board([])
    board=dict(day=day.isoformat(),asof=s['asof'],version=V,ok=info['ok'],entries=cn_multi,plan=cn_plan)
    s['cn']=board
    ledger=load(ROOT/'cn_forecasts.json',{})
    record_board(ledger,board)
    stats,report=cn_review(ledger,load(ROOT/'results.json',{}))
    s['performance']['cn_by_version']=stats
    for path,value in [('cn_forecasts',ledger),('cn_multibook',board),('performance',s['performance'])]:
        (ROOT/(path+'.json')).write_text(encode(value)+'\n')
    with (ROOT/'review.md').open('a',encoding='utf-8') as f:
        f.write('\n'+report)
    (ROOT/'daily.json').write_text(encode(info)+'\n')

def action(m):
    d=m['decision'];j=d['pick']
    if j is not None:return '模拟选'+OUT[j]+' @ '+format(d['odds'][j],'.2f')
    return d['status']

def top_summary(s):
    games=s['games']; picks=[g for g in games if g['decision']['pick'] is not None];n=sum('probs' in m['decision'] for m in games)
    p=s['performance'];due=p['locked']
    out=['## 五大联赛本轮建议','',f"**{len(games)} 场赛程 · {n} 场可评估 · {len(picks)} 场达标**",'']
    if not picks:out+=['**暂不选择。** '+('当前没有比赛同时满足筛选条件。' if n else '等待完整赛程与报价。'),'']
    else:
        for m in picks:
            d=m['decision'];j=d['pick'];out+=['**'+matchup(m)+'　'+action(m)+'**','',f"模型 {d['probs'][j]:.1%} · 模拟 EV {d['ev'][j]:+.1%} · 赔率低于 {d['threshold']:.2f} 需重新评估。",'']
    out+=['> 仅供模拟复盘。所有选择只对应本页所列报价，变盘或开赛后失效。','',
          '[赛后复盘](review.md) · [算法与验证](../MODEL.md) · [决策明细](decisions.csv) · [多庄趋势](multibook.csv)','',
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

def multibook_summary(s):
    meta=s.get('multibook_meta') or {}
    games=[g for g in s['games'] if g.get('multibook')]
    if not games: return []
    out=['## 多家赔率对比与资金趋势','']
    srcs=' / '.join((meta.get('sources') or ['DraftKings'])[:12])
    if len(meta.get('sources') or [])>12: srcs+=f" 等共 {len(meta['sources'])} 家"
    rem=(meta.get('quota') or {}).get('remaining')
    q_str=f" · OddsAPI 剩余 {rem}" if rem is not None else ''
    out+=[f"已接入免费多源采集（**{srcs}**）：单场最高 **{meta.get('max_books_per_match',0)} 家**机构同步对比，{meta.get('matched_multi',0)} 场多机构对齐，{meta.get('sharp_matches',0)} 场含尖峰/交易所复合基准{q_str}。[导出多庄表](multibook.csv)",'']
    active=[g for g in games if (g['multibook'].get('trend') or {}).get('tag') not in (None,'平稳','首次建档')]
    active.sort(key=lambda g:abs((g['multibook'].get('trend') or {}).get('lead_delta',0)),reverse=True)
    if active:
        out+=['### 跨庄资金趋势信号','','| 比赛 | 基准来源 | 机构数 | 趋势信号 | 方向变动 | 同向机构 | 市场分歧 |','|---|---|---:|---|---:|---:|---:|']
        for g in active[:15]:
            mb=g['multibook'];tr=mb['trend'];ls=tr.get('lead_side')
            dir_txt=(OUT[ls]+f" {100*tr['lead_delta']:+.1f}pp") if ls is not None else '—'
            disp=max(mb.get('dispersion') or [0])*100
            out.append(f"| {html.escape(matchup(g))} | {html.escape(mb['sharp_source'])} | {mb['book_count']} | **{tr['tag']}** | {dir_txt} | {tr['breadth_agree']}/{tr['breadth_total']} | {disp:.1f}pp |")
        out+=['']
    multi=[g for g in games if g['multibook'].get('book_count',0)>=2]
    if multi:
        out+=['### 多机构盘口速览（按开球时间）','','| 开球 | 比赛 | 基准 | 机构数 | 基准概率 (胜/平/负) | 最高赔率 (胜/平/负) | 分歧 | 趋势 |','|---|---|---|---:|---|---|---:|---|']
        for g in multi[:20]:
            mb=g['multibook'];tr=mb.get('trend') or {};sp=mb['sharp_probs'];bo=mb['best_odds']
            disp=max(mb.get('dispersion') or [0])*100
            out.append(f"| {stamp(g['kick'])} | {html.escape(matchup(g))} | {html.escape(mb['sharp_source'])} | {mb['book_count']} | {sp[0]:.1%} / {sp[1]:.1%} / {sp[2]:.1%} | {bo[0]:.2f} / {bo[1]:.2f} / {bo[2]:.2f} | {disp:.1f}pp | {tr.get('tag','—')} |")
        out+=['']
    else:
        out+=['本轮暂无多机构对齐场次（单机构时序记录中）。','']
    return out

def multibook_detail(m):
    mb=m.get('multibook')
    if not mb: return []
    tr=mb.get('trend') or {}
    ls=tr.get('lead_side')
    dir_txt=(OUT[ls]+f" {100*tr['lead_delta']:+.2f}pp") if ls is not None else '无显著单边'
    out=['',f"**多庄基准**　{mb['sharp_source']}（共 {mb['book_count']} 家 · 尖峰/交易所 {mb.get('sharp_venues',0)} 家 · {mb.get('market_verdict','—')}）· 趋势 **{tr.get('tag','—')}**（{dir_txt}，同向 {tr.get('breadth_agree',0)}/{tr.get('breadth_total',mb['book_count'])}，已采样 {tr.get('samples',1)} 次）",'']
    tp=mb.get('tier_probs') or {}; svr=mb.get('sharp_vs_retail') or [0,0,0]; std=mb.get('std') or [0,0,0]
    if tp.get('sharp') and tp.get('retail'):
        sp_t=tp['sharp']; rt_t=tp['retail']; as_t=tp.get('asian')
        as_s=f" · 亚洲大庄 {as_t[0]:.1%}/{as_t[1]:.1%}/{as_t[2]:.1%}" if as_t else ''
        out+=[f"**分层共识**　尖峰 {sp_t[0]:.1%}/{sp_t[1]:.1%}/{sp_t[2]:.1%} vs 软庄 {rt_t[0]:.1%}/{rt_t[1]:.1%}/{rt_t[2]:.1%}{as_s} · 尖峰-软庄差 {100*svr[0]:+.1f}/{100*svr[1]:+.1f}/{100*svr[2]:+.1f}pp · 标准差 {100*max(std):.1f}pp",'']
    if mb.get('book_count',0)>=2:
        out+=['| 机构 | 层级 | 胜 / 平 / 负 | 去水概率 | 抽水 |','|---|---|---|---|---:|']
        t_cn={'sharp':'尖峰','asian':'亚洲','low_margin':'低水','retail':'主流'}
        for b in mb.get('books',[])[:30]:
            od=' / '.join(f"{x:.2f}" for x in b['odds'])
            pr=' / '.join(f"{x:.1%}" for x in b['probs'])
            out.append(f"| {html.escape(b['name'])} | {t_cn.get(b.get('tier','retail'),'主流')} | {od} | {pr} | {b['margin']:.1f}% |")
        best=' / '.join(f"{mb['best_odds'][i]:.2f}({mb['best_books'][i]})" for i in range(3))
        out+=['',f"**各方向最高价**　{best}"]
    ticks=mb.get('recent_ticks') or []
    if len(ticks)>=2:
        out+=['','**每 10 分钟打点走势（最近 8 点）**','','| 时间 JST | 机构数 | 尖峰概率 (胜/平/负) | Pinnacle | Bet365 | Unibet | DraftKings |','|---|---:|---|---|---|---|---|']
        def _od(om,k):
            v=om.get(k)
            return '/'.join(f"{x:.2f}" for x in v) if v else '—'
        for pt in ticks:
            sp=pt.get('sharp_probs') or [0,0,0];om=pt.get('odds_map') or {}
            out.append(f"| {stamp(pt['t'])} | {pt.get('book_count',0)} | {sp[0]:.1%}/{sp[1]:.1%}/{sp[2]:.1%} | {_od(om,'pinnacle')} | {_od(om,'bet365')} | {_od(om,'unibet')} | {_od(om,'draftkings')} |")
    return out

def export_multibook(s):
    with (ROOT/'multibook.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f)
        w.writerow(['快照 JST','开赛 JST','联赛','主队','客队','机构数','尖峰数','尖峰基准','基准胜','基准平','基准负','共识胜','共识平','共识负','尖峰软庄差胜','尖峰软庄差平','尖峰软庄差负','最大标准差','最大分歧','跨庄判断','趋势标签','主导方向','累计变动','3h变动','同向比例','DK胜','DK平','DK负','赛事ID'])
        for m in s['games']:
            mb=m.get('multibook')
            if not mb: continue
            tr=mb.get('trend') or {};ls=tr.get('lead_side');q=m.get('current') or {}
            sp=mb['sharp_probs'];cp=mb['consensus'];r3=tr.get('recent_3h') or [0,0,0]
            svr=mb.get('sharp_vs_retail') or [0,0,0]; std=mb.get('std') or [0,0,0]
            w.writerow([stamp(s['asof']),stamp(m['kick']),LG[m['league']],name(m['home']),name(m['away']),
                        mb['book_count'],mb.get('sharp_venues',0),mb['sharp_source'],*sp,*cp,*svr,
                        round(max(std),5),round(max(mb['dispersion']),5),mb.get('market_verdict',''),
                        tr.get('tag',''),OUT[ls] if ls is not None else '',tr.get('lead_delta',0),
                        r3[ls] if ls is not None else 0,f"{tr.get('breadth_agree',0)}/{tr.get('breadth_total',mb['book_count'])}",
                        q.get('h',''),q.get('d',''),q.get('a',''),m['id']])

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
    text(46,57,'五大联赛 · 赛前决策',30,ink,700);text(675,54,'JST   '+stamp(asof),23,green,'600','end')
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
    compact_games=[{k:v for k,v in m.items() if k not in ('source','home_color','away_color','home_abbr','away_abbr','multibook')} for m in rows]
    for row,m in zip(compact_games,rows):
        tr=(m.get('multibook') or {}).get('trend') or {}
        row['signal']={k:tr.get(k) for k in ('tag','lead_side')}
        mb=m.get('multibook') or {}
        row['multibook']={k:mb.get(k) for k in ('sharp_probs','sharp_source')}
    with (hist/(day+'.jsonl')).open('a',encoding='utf8') as f:
        f.write(encode(dict(version=V,asof=asof,games=compact_games,cn=s['cn']))+'\n')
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
    lines=['# 五大联赛 · 赛前决策与盘口监控','',f"日本时间 **{stamp(asof)}** 采集 · **{stamp(expires)}** 之后如未更新请视为过期。",'',
           f"[刷新记录](https://github.com/w9fhmh27/football-quant/actions/workflows/odds.yml) · [盘口表格](prices.csv) · [历史快照](history) · [最新数据](latest.json)",'']
    lines+=top_summary(s)
    lines+=multibook_summary(s)
    export_decisions(s)
    export_multibook(s)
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
        lines+=multibook_detail(m)
        lines+=['',f"[ESPN 赛事](https://www.espn.com/soccer/match/_/gameId/{m['id']}) · {m['id']}",'','</details>','']
    lines+=['## 最近变化','']
    if not highlights: lines+=['自记录开始，尚无需要列出的价格变化。','']
    for h in highlights[:12]: lines.append('- '+stamp(h['time'])+'　'+('🟠 ' if h['alert'] else '')+h['game']+'　'+h['change'])
    lines+=['','[最近 200 条变化](changes.json)','', '## 采集说明','',
            '- 数据来自 ESPN 展示的 DraftKings 赛前报价。仅代表这一家，时间为抓取时间，来源可能延迟。初盘取来源提供的 open，当前为赛前最新可见报价。',
            '- 监控未来 7 天内的英超、西甲、意甲、德甲、法甲五大联赛。每 10 分钟（每小时第 2/12/22/32/42/52 分）计划运行，GitHub 可能略有延迟，需要刷新页面查看最新结果。',
            '- 同一场让球或总进球线改变，或同盘口十进制赔率较上次变化至少 0.10，标记为重点。缺失用横线表示，不补造。首次、改期或变更球队时重新建立基线。',
            '- 仅在本页显示提示。未连接交易或外部推送。']
    if err:lines+=['','### 本次未返回的请求','']+['- '+html.escape(e) for e in err]
    (ROOT/'README.md').write_text('\n'.join(lines)+'\n')
    print('Snapshot',asof,'games',len(rows),'priced',len(fresh),'compared',sum(bool(m['last']) for m in rows),'alerts',len(alerts),'errors',len(err))
    for m in fresh[:6]:print('QUOTE',matchup(m),trio(m['current']),line(m['current']),total(m['current']))
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
            print(f"[查看监控页](https://github.com/w9fhmh27/football-quant/blob/main/monitor/README.md) · 赛程 {len(rows)} · 报价 {len(fresh)} · 重点变化 {len(alerts)} · 请求失败 {len(err)}",file=f)

def export_web(s):
    docs=Path('docs'); docs.mkdir(exist_ok=True)
    hist=load(ROOT/'multibook_history.json',{})
    cn=s['cn']
    perf=load(ROOT/'performance.json',s.get('performance') or {})
    games=[]
    for m in s.get('games') or []:
        mb=m.get('multibook') or {}
        pts=hist.get(m['id']) or mb.get('recent_ticks') or []
        series=[dict(t=p['t'],n=p.get('book_count'),sp=p.get('sharp_probs'),om=p.get('odds_map') or {}) for p in pts[-72:]]
        d=m.get('decision') or {}
        games.append(dict(
            id=m['id'],league=m['league'],league_name=LG.get(m['league'],m['league']),
            kick=m['kick'],home=name(m['home']),away=name(m['away']),
            home_en=m['home'],away_en=m['away'],book=m.get('book'),
            opening=m.get('opening') or {},current=m.get('current') or {},
            alert=bool(m.get('alert')),moves=m.get('moves') or [],
            decision=dict(status=d.get('status'),reason=d.get('reason'),pick=d.get('pick'),
                          probs=d.get('probs'),market=d.get('market'),market_source=d.get('market_source'),
                          ev=d.get('ev'),odds=d.get('odds'),threshold=d.get('threshold'),
                          likely=d.get('likely'),best=d.get('best'),shift=d.get('shift'),
                          stake=d.get('stake',0.0),full_markets=d.get('full_markets'),
                          form_diff=d.get('form_diff'),rest=d.get('rest'),samples=d.get('samples')),
            lineup=m.get('lineup'),
            multibook=dict(book_count=mb.get('book_count',0),has_sharp=bool(mb.get('has_sharp')),
                           sharp_source=mb.get('sharp_source'),sharp_venues=mb.get('sharp_venues',0),
                           sharp_probs=mb.get('sharp_probs'),consensus=mb.get('consensus'),
                           tier_probs=mb.get('tier_probs'),tier_counts=mb.get('tier_counts'),
                           sharp_vs_retail=mb.get('sharp_vs_retail'),asian_vs_eu=mb.get('asian_vs_eu'),
                           std=mb.get('std'),dispersion=mb.get('dispersion'),
                           open_move=mb.get('open_move'),market_verdict=mb.get('market_verdict'),
                           best_odds=mb.get('best_odds'),best_books=mb.get('best_books'),
                           lines=mb.get('lines') or {},books=mb.get('books') or [],
                           trend=mb.get('trend') or {},series=series) if mb else None,
        ))
    # Freeze daily pre-cutoff snapshot: Mon-Fri 21:30 BJT (freeze 21:10-21:35), Sat-Sun 22:30 BJT (freeze 22:10-22:35)
    cn_now=parse(s['asof']).astimezone(timezone(timedelta(hours=8)))
    is_weekend=cn_now.weekday()>=5
    cut_h,cut_m=(22,30) if is_weekend else (21,30)
    cut_label=f'{cut_h:02d}:{cut_m:02d}'
    payload=dict(asof=s['asof'],expires=s['expires'],version=s.get('decision_version'),
                 cutoff_time_cn=cut_label,multibook_meta=s.get('multibook_meta') or {},performance=perf,
                 cn=cn,games=games)
    cutoffs=load(ROOT/'cutoff_daily.json',{})
    cn_day=cn_now.date().isoformat()
    now_mins=cn_now.hour*60+cn_now.minute
    cut_mins=cut_h*60+cut_m
    if cut_mins-20<=now_mins<=cut_mins+5:
        day_utc=parse(s['asof']).date().isoformat()
        today_games=[g for g in games if g['kick'][:10]==day_utc]
        cutoffs[cn_day]=dict(asof=s['asof'],cutoff=cut_label,games=today_games)
        for old_k in sorted(cutoffs)[:-30]: del cutoffs[old_k]
        (ROOT/'cutoff_daily.json').write_text(encode(cutoffs)+'\n',encoding='utf-8')
    if cn_day in cutoffs:
        payload['cutoff_today']=dict(day=cn_day,cutoff=cutoffs[cn_day].get('cutoff',cut_label),asof=cutoffs[cn_day]['asof'],count=len(cutoffs[cn_day]['games']))
    raw=encode(payload)
    (docs/'data.json').write_text(raw+'\n',encoding='utf-8')
    (docs/'data.js').write_text('window.__FQ_DATA__='+raw+';\n',encoding='utf-8')
    notify_alerts(payload,cn_day,cut_label,cut_mins-15<=now_mins<=cut_mins+5)

def notify_alerts(payload,cn_day,cut_label,in_cutoff_window):
    bark=(os.getenv('BARK_URL') or '').strip().rstrip('/')
    hook=(os.getenv('WEBHOOK_URL') or '').strip()
    if not bark and not hook: return
    sent=load(ROOT/'notified.json',{})
    msgs=[]
    plan=(payload.get('cn') or {}).get('plan') or {}
    if in_cutoff_window and payload['cn'].get('ok') and sent.get('cutoff')!=cn_day:
        sent['cutoff']=cn_day
        n_s,n_p=len(plan.get('singles') or []),len(plan.get('parlays') or [])
        msgs.append((f'五大联赛 {cut_label} 截单定稿',f"{plan.get('summary','今日已定稿')}（单关{n_s}/2串1 {n_p}）"))
    for g in payload.get('games') or []:
        tr=((g.get('multibook') or {}).get('trend') or {})
        tag=tr.get('tag')
        key=f"sig:{g['id']}:{tag}"
        if tag in ('亚欧共振拉升','尖峰联动拉升') and not sent.get(key):
            sent[key]=payload['asof']
            ls=tr.get('lead_side')
            side=OUT[ls] if ls is not None else ''
            msgs.append((f"{tag} · {g['home']} vs {g['away']}",f"{side} +{100*tr.get('lead_delta',0):.1f}pp ({tr.get('liquidity_tier','')})"))
    if not msgs: return
    for old_k in list(sent):
        if old_k!='cutoff' and len(sent)>200: del sent[old_k]
    (ROOT/'notified.json').write_text(encode(sent)+'\n',encoding='utf-8')
    for title,body in msgs[:3]:
        try:
            if bark:
                u=f"{bark}/{urllib.parse.quote(title)}/{urllib.parse.quote(body)}?url=https://w9fhmh27.github.io/football-quant/"
                urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}),timeout=8).read()
            if hook:
                data=json.dumps({'msg_type':'text','content':{'text':f'{title}\n{body}'},'text':f'{title}\n{body}'}).encode()
                urllib.request.urlopen(urllib.request.Request(hook,data=data,headers={'Content-Type':'application/json'}),timeout=8).read()
        except Exception as exc:
            print('Notify skipped:',type(exc).__name__)

if __name__=='__main__':
    snapshot,state=observe()
    assert snapshot['requests']==8*len(LG)==40
    assert all(g['league'] in LG for g in snapshot['games'])
    enrich_multibook(snapshot,ROOT)
    make_decisions(snapshot)
    enrich_pre_kickoff_lineups(snapshot)
    daily(snapshot)
    publish(snapshot,state)
    export_web(snapshot)
    archived=archive_old_logs(ROOT)
    if archived: print('Archived old logs:',archived)
