"""Build a private, reproducible football dataset without changing the archival batches."""
from collections import defaultdict, Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
import csv, gzip, hashlib, io, json, math, os, re, time, urllib.request

OUT = Path('foundation')
OUT.mkdir(exist_ok=True)
NOW = datetime.now(timezone.utc)
LG = {'E0':'eng.1','E1':'eng.2','SP1':'esp.1','D1':'ger.1','F1':'fra.1',
      'I1':'ita.1','N1':'ned.1','P1':'por.1','B1':'bel.1'}
YEARS = ['2122','2223','2324','2425','2526','2627']

def dump(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',',':'), allow_nan=False)

def write(name, rows):
    raw = ''.join(dump(r)+'\n' for r in rows).encode()
    (OUT/name).write_bytes(gzip.compress(raw, compresslevel=6, mtime=0))

def get(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={'User-Agent':'Mozilla/5.0 (compatible; FootballResearch/1.0)'})
            with urllib.request.urlopen(req, timeout=16) as resp:
                raw=resp.read(15000000)
                return gzip.decompress(raw) if raw.startswith(b'\x1f\x8b') else raw
        except Exception:
            if attempt==2: raise
            time.sleep(1+attempt)

def result(h,a): return 'H' if h>a else ('A' if a>h else 'D')
def key(m): return tuple(m[k] for k in ('league','match_date','home_team_id','away_team_id'))
def done(m): return m.get('ftr') in ('H','D','A')

def valid(m):
    assert m['home_team_id']!=m['away_team_id'] and m['league'] in LG
    if done(m):
        h,a=m['fthg'],m['ftag']
        assert min(h,a)>=0 and result(h,a)==m['ftr'], m['match_id']
        assert m['match_date']<=NOW.date().isoformat()

matches, teams, events, leagues = {}, {}, {}, {}
aliases=defaultdict(set)
exact=defaultdict(set)
local=defaultdict(set)
issues=[]

def alias(lg,n,tid):
    if n: aliases[('eng' if lg in ('E0','E1') else lg,n.strip().casefold())].add(tid)

parent='0'*64
for ix,p in enumerate(sorted(Path('history').glob('*/*.json.gz')),1):
    raw=gzip.decompress(p.read_bytes()); batch=json.loads(raw)
    digest=hashlib.sha256(raw).hexdigest()
    assert batch['seq']==ix and digest in p.name and (ix==1 or batch['parent']==parent)
    parent=digest
    for kind,entity,provider,stamp,mid,body in batch['items']:
        if kind not in ('fixture','event','alias','team','league'): continue
        m=json.loads(body)
        if kind=='fixture':
            valid(m); matches[mid]=dict(m,source='archive')
            for side in ('home','away'):
                name=m[side+'_name']; tid=m[side+'_team_id']
                alias(m['league'],name,tid)
                exact[m['league'],m['season'],name.strip().casefold()].add(tid)
                local[m['league'],name.strip().casefold()].add(tid)
        elif kind=='event' and mid: events[m['event_id']]=(mid,m)
        elif kind=='league': leagues[m['code']]=m['name']
        else:
            if kind not in ('team','alias'): continue
            tid=m['team_id']; teams.setdefault(tid,dict(team_id=tid,name=m['canonical_name'],zh=m.get('zh_name') or ''))
            for n in [m['canonical_name'],*m.get('aliases',[]),*json.loads(m.get('aliases_json') or '[]')]: alias(m['league'],n,tid)
assert parent==json.loads(Path('HEAD.json').read_text())['digest']
old={mid for mid,m in matches.items() if done(m)}
index={key(m):mid for mid,m in matches.items()}
assert len(index)==len(matches)

def team(lg,name,y):
    for candidates in (exact[lg,y,name.strip().casefold()],local[lg,name.strip().casefold()]):
        if len(candidates)==1: return next(iter(candidates))
    ids=aliases.get(('eng' if lg in ('E0','E1') else lg,name.strip().casefold()),set())
    if len(ids)==1: return next(iter(ids))
    if ids: raise ValueError('ambiguous team '+name)
    tid=lg+'_'+re.sub('[^A-Z0-9]+','_',name.upper()).strip('_')
    if tid in teams: raise ValueError('team id collision '+name)
    teams[tid]=dict(team_id=tid,name=name,zh='');alias(lg,name,tid)
    return tid

def number(r,k):
    try: n=float(r.get(k))
    except (ValueError,TypeError): return None
    return n if math.isfinite(n) else None

def odds(r):
    out={}
    for name,col in [('avg','Avg'),('pin','PS'),('bfe','BFE'),('b365','B365')]:
        for phase,c in [('open',''),('close','C')]:
            prefix=col+c
            if name=='pin' and c: prefix='PSC'
            values=[number(r,prefix+k) for k in 'HDA']
            if all(x and x>1 for x in values):
                for k,x in zip('hda',values):
                    out[f'{name}_{phase}_{k}']=x
                    if phase=='open' and name in ('avg','pin'): out[name+'_'+k]=x
    out['ah_line']=number(r,'AHh')
    for k,col in [('ou25_over','Avg>2.5'),('ou25_under','Avg<2.5'),('ah_home','AvgAHH'),('ah_away','AvgAHA')]:
        value=number(r,col)
        if value and value>1: out[k]=value
    return {k:v for k,v in out.items() if v is not None}

stats='HTHG HTAG HS AS HST AST HF AF HC AC HY AY HR AR'.split()

def download(pair):
    lg,y=pair
    url=f'https://www.football-data.co.uk/mmz4281/{y}/{lg}.csv'
    raw=get(url)
    try: text=raw.decode('utf-8-sig')
    except UnicodeDecodeError: text=raw.decode('cp1252',errors='replace')
    rows=list(csv.DictReader(io.StringIO(text)))
    assert rows and 'FTHG' in rows[0],url
    time.sleep(.32)
    return lg,y,url,hashlib.sha256(raw).hexdigest(),rows

files=[]
seen=set()
with ThreadPoolExecutor(3) as pool:
    for lg,y,url,sha,rows in pool.map(download,[(lg,y) for y in YEARS for lg in LG]):
        count=0
        for r in rows:
            if not r.get('Date') or not r.get('FTR'): continue
            assert r['Div']==lg
            date=datetime.strptime(r['Date'],'%d/%m/%Y').date().isoformat()
            try: h,a=[team(lg,r[k],y) for k in ('HomeTeam','AwayTeam')]
            except ValueError as e:
                issues.append([lg,date,str(e)]); continue
            k=lg,date,h,a
            mid=index.get(k) or f"{lg}_{date.replace('-','')}_{h}_{a}"
            m=matches.get(mid,{})
            hg,ag=int(r['FTHG']),int(r['FTAG'])
            if done(m) and (m['fthg'],m['ftag'])!=(hg,ag):
                issues.append([mid,'score conflict',hg,ag]);continue
            if k in seen: issues.append([mid,'duplicate in source']);continue
            seen.add(k)
            m.update(league=lg,season=y,match_id=mid,match_date=date,home_team_id=h,away_team_id=a,
                     home_name=r['HomeTeam'],away_name=r['AwayTeam'],fthg=hg,ftag=ag,ftr=r['FTR'],
                     source='football-data',status='FINISHED',source_time=r.get('Time') or None)
            for col in stats+['HxG','AxG']:
                v=number(r,col)
                if v is not None and v>=0:
                    field={'AS':'as_','HxG':'h_xg','AxG':'a_xg'}.get(col,col.lower())
                    m[field]=v if col.endswith('xG') else int(v)
            if r.get('HTR'): m['htr']=r['HTR']
            if r.get('Referee'): m['referee']=r['Referee']
            m.update(odds(r));valid(m);matches[mid]=m;index[k]=mid;count+=1
        files.append(dict(league=lg,season=y,url=url,sha256=sha,matched=count))
        print('CSV',lg,y,count,flush=True)
assert all(f['matched']>0 for f in files), 'An entire season is missing'
print('Issues',len(issues),issues[:8],flush=True)
print('Review',Counter(str(row[2]) for row in issues if len(row)==3))
assert not issues, 'Resolve ambiguous records before saving'
assert sum(f['matched'] for f in files if f['season']=='2122')>=3280

# Crosswalk from the December daily scoreboards. Validate both teams again on the detail page.
verified = [
    ["B1","2026-12-11","Genk","Oud-Heverlee Leuven","401878924","938","5579"],
    ["B1","2026-12-12","Beveren","Cercle Brugge","401878921","13450","3610"],
    ["B1","2026-12-12","Kortrijk","Lommel SK","401878923","5786","22269"],
    ["B1","2026-12-12","Waregem","Standard","401878920","4691","559"],
    ["B1","2026-12-13","布鲁日","Westerlo","401878918","570","606"],
    ["B1","2026-12-13","Mechelen","圣吉尔联合","401878916","7879","5807"],
    ["B1","2026-12-13","安德莱赫特","Charleroi","401878919","441","3616"],
    ["D1","2026-12-11","汉堡","沙尔克04","401884704","127","133"],
    ["D1","2026-12-12","科隆","莱比锡红牛","401884703","122","11420"],
    ["D1","2026-12-12","帕德博恩","埃尔弗斯贝格","401884701","3307","10388"],
    ["E1","2026-12-11","Bolton","Wrexham","401880099","358","352"],
    ["F1","2026-12-11","欧塞尔","图卢兹","401876375","172","179"],
    ["F1","2026-12-12","勒阿弗尔","勒芒","401876373","3236","2697"],
    ["I1","2026-12-11","乌迪内斯","弗洛西诺内","401874775","118","4057"],
    ["N1","2026-12-13","阿贾克斯","Cambuur","401875520","139","3736"],
    ["N1","2026-12-13","Groningen","费耶诺德","401875518","145","142"],
    ["P1","2026-12-11","Academico Viseu","Arouca","401885375","21607","15784"],
    ["P1","2026-12-13","Casa Pia","Nacional","401885374","21581","3472"],
    ["P1","2026-12-13","Moreirense","Famalicao","401885370","3696","12698"],
    ["SP1","2026-12-11","埃尔切","塞维利亚","401882773","3751","243"],
    ["SP1","2026-12-13","拉科鲁尼亚","毕尔巴鄂竞技","401882774","90","93"],
]
for lg,dt,home,away,eid,home_espn,away_espn in verified:
    candidates=[m for m in matches.values() if (m['league'],m['match_date'],m['home_name'],m['away_name'])==(lg,dt,home,away)]
    if not candidates: continue  # The source may already have refreshed display names.
    assert len(candidates)==1
    m=candidates[0];mid=m['match_id']
    events[eid]=(mid,dict(league=lg,home_team_id=m['home_team_id'],away_team_id=m['away_team_id'],
                          home_espn_id=home_espn,away_espn_id=away_espn,kickoff_utc=dt))

# Supplement archived event IDs only. Do not match by guessed team names.
def summary(pair):
    eid,(mid,e)=pair
    url=f"https://site.api.espn.com/apis/site/v2/sports/soccer/{LG[e['league']]}/summary?event={int(eid)}"
    try:
        time.sleep(.45)
        data=json.loads(get(url));header=data['header'];game=header['competitions'][0]
        if str(header['id'])!=str(eid): raise ValueError('event id mismatch')
        if not game['status']['type'].get('completed') or game['status']['type']['name']!='STATUS_FULL_TIME': return None
        if game['date'][:10]!=e['kickoff_utc'][:10]: raise ValueError('date changed')
        sides={v['homeAway']:v for v in game['competitors']}
        m=matches[mid]
        for side in ('home','away'):
            if str(sides[side]['team']['id'])!=str(e[side+'_espn_id']) or m[side+'_team_id']!=e[side+'_team_id']:
                raise ValueError('team mismatch')
        h,a=[int(sides[side]['score']) for side in ('home','away')]
        info=data.get('gameInfo') or {}
        detail=dict(match_id=mid,event_id=eid,kickoff=game['date'],url=url,venue=info.get('venue') or e.get('venue_details'),
                    attendance=info.get('attendance'),officials=info.get('officials'),teams=[],statistics={},fthg=h,ftag=a)
        for teamstats in (data.get('boxscore') or {}).get('teams',[]):
            side=next((s for s in sides if str(sides[s]['team']['id'])==str(teamstats['team']['id'])),None)
            if side: detail['statistics'][side]={x['name']:x.get('displayValue') for x in teamstats.get('statistics',[]) if x.get('name')}
        for group in data.get('rosters') or []:
            side=group.get('homeAway')
            if side not in sides or str(group['team']['id'])!=str(sides[side]['team']['id']): continue
            players=[]
            for row in group.get('roster',[]):
                person=row.get('athlete') or {}
                if not person.get('id'): continue
                players.append(dict(id=person['id'],name=person.get('displayName'),starter=row.get('starter'),
                                    sub_in=row.get('subbedIn'),sub_out=row.get('subbedOut'),position=row.get('position'),
                                    shirt=row.get('jersey'),statistics={v['name']:v.get('displayValue') for v in row.get('stats') or [] if v.get('name')}))
            xi=[p['id'] for p in players if p['starter'] is True]
            detail['teams'].append(dict(side=side,team_id=m[side+'_team_id'],formation=group.get('formation'),
                                        players=players,complete=len(xi)==len(set(xi))==11))
        return detail
    except Exception as exc: return [mid,str(eid),str(exc)[:130]]

details={}
if (OUT/'events.jsonl.gz').exists():
    with gzip.open(OUT/'events.jsonl.gz','rt') as f:
        details={r['match_id']:r for r in map(json.loads,f)}
with ThreadPoolExecutor(3) as pool:
    for d in pool.map(summary,[(eid,t) for eid,t in events.items() if t[0] in matches and t[0] not in details]):
        if d is None: continue
        if isinstance(d,list): issues.append(d);continue
        details[d['match_id']]=d
for mid,d in sorted(details.items()):
    m=matches[mid];h,a=d['fthg'],d['ftag']
    if done(m) and (h,a)!=(m['fthg'],m['ftag']):
        issues.append([mid,'ESPN conflict']);continue
    if not done(m):
        m.update(fthg=h,ftag=a,ftr=result(h,a),status='FINISHED',source='ESPN')
    m.update(event_id=d['event_id'],kickoff_utc=d['kickoff'])
    for s,prefix in [('home','h'),('away','a')]:
        for name,suffix in [('totalShots','s'),('shotsOnTarget','st'),('wonCorners','c'),('foulsCommitted','f'),('yellowCards','y'),('redCards','r')]:
            k=prefix+suffix if prefix+suffix!='as' else 'as_'
            v=number(d['statistics'].get(s,{}),name)
            if v is not None and v>=0 and m.get(k) is None: m[k]=int(v)
    valid(m)

finished=sorted([m for m in matches.values() if done(m)],key=lambda m:(m['match_date'],m['match_id']))
pending=sorted([m for m in matches.values() if not done(m)],key=key)
print('Unconfirmed',[(m['league'],m['match_date'],m['home_name'],m['away_name']) for m in pending],flush=True)
print('Detail fields',list(next(iter(details.values()),{}).get('statistics',{}).get('home',{})),flush=True)
assert len({key(m) for m in finished})==len(finished)
assert old.issubset({m['match_id'] for m in finished}) and len(finished)>17000
assert all(m['home_team_id'] in teams and m['away_team_id'] in teams for m in finished)
assert len({(m['league'],m['season']) for m in finished})==54
for m in finished: valid(m)
if (OUT/'matches.jsonl.gz').exists():
    with gzip.open(OUT/'matches.jsonl.gz','rt') as f:
        for previous in map(json.loads,f):
            current=matches[previous['match_id']]
            assert done(current) and key(current)==key(previous)
            assert (current['fthg'],current['ftag'])==(previous['fthg'],previous['ftag']),previous['match_id']
            for k,v in previous.items():
                if current.get(k) is None: current[k]=v
write('matches.jsonl.gz',finished)
write('events.jsonl.gz',[details[mid] for mid in sorted(details)])
write('pending.jsonl.gz',pending)
write('teams.jsonl.gz',[teams[k] for k in sorted(teams)])

# Post-match snapshots are for review only. Do not join them to earlier matches.
summary_by_team=defaultdict(list)
for m in finished:
    for side in ('home','away'):
        a,b=(m['fthg'],m['ftag']) if side=='home' else (m['ftag'],m['fthg'])
        summary_by_team[m['league'],m['season'],m[side+'_team_id']].append((m['match_date'],side,a,b))
with (OUT/'team_seasons.csv').open('w',newline='',encoding='utf-8-sig') as f:
    writer=csv.writer(f)
    writer.writerow(['league','season','team_id','name','last_match','played','wins','draws','losses','goals_for','goals_against','home_games','away_games','last_5_oldest_first'])
    for (lg,y,tid),games in sorted(summary_by_team.items()):
        form=''.join('W' if a>b else 'L' if a<b else 'D' for _,_,a,b in games)
        home_n=sum(s=='home' for _,s,_,_ in games)
        writer.writerow([lg,y,tid,teams[tid]['name'],games[-1][0],len(games),form.count('W'),form.count('D'),form.count('L'),
                         sum(r[2] for r in games),sum(r[3] for r in games),home_n,len(games)-home_n,form[-5:]])
assert sum(map(len,summary_by_team.values()))==2*len(finished)
with (OUT/'recent.csv').open('w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f); w.writerow(['date','league','home','away','home_goals','away_goals','result','home_shots','away_shots','home_starters','away_starters','venue','match_id','source'])
    for m in reversed(finished):
        if m['match_date']<'2026-12-11': break
        d=details.get(m['match_id'],{}); counts_by_side={t['side']:sum(p['starter'] is True for p in t['players']) for t in d.get('teams',[])}
        w.writerow([m[k] for k in ('match_date','league','home_name','away_name','fthg','ftag','ftr')]+[m.get('hs'),m.get('as_'),counts_by_side.get('home'),counts_by_side.get('away'),(d.get('venue') or {}).get('fullName'),m['match_id'],d.get('url',m['source'])])

def count(*cols): return sum(all(m.get(k) is not None for k in cols) for m in finished)
counts=Counter((m['league'],m['season']) for m in finished)
xi=sum(t['complete'] for e in details.values() for t in e['teams'])
both=sum({t['side'] for t in e['teams'] if t['complete']}=={'home','away'} for e in details.values())
summary_data=dict(built_at=NOW.isoformat(),archive=parent,original=len(old),finished=len(finished),new=len(finished)-len(old),
                  earlier=sum(m['season']=='2122' for m in finished),recent=sum(m['season']=='2627' and m['match_id'] not in old for m in finished),
                  teams=len(teams),pending=len(pending),details=len(details),lineups=xi,both=both,
                  xg=count('h_xg','a_xg'),shots=count('hs','as_','hst','ast'),opening=count('avg_h','avg_d','avg_a'),
                  closing=count('avg_close_h','avg_close_d','avg_close_a'),issues=len(issues))
print('SUMMARY',dump(summary_data),flush=True);print('CHECK',issues[:12])
(OUT/'manifest.json').write_text(json.dumps(dict(summary=summary_data,files=files,issues=issues),ensure_ascii=False,indent=2)+'\n')
report=['# 足球预测基础数据','',NOW.astimezone(timezone(timedelta(hours=9))).strftime('日本时间 %Y-%m-%d %H:%M')+' 构建。历史导入时间与实际比赛时间分开记录。','',
        f'共 {len(finished):,} 场完赛，覆盖 {len(teams)} 个球队编号。原归档 {len(old):,} 场，本次相对归档新增 {len(finished)-len(old):,} 场。另有 {len(pending)} 场未确认赛果，不进入训练。','',
        '| 联赛 | 21/22 | 22/23 | 23/24 | 24/25 | 25/26 | 26/27 | 最近完赛 | 待确认 |','|---|---:|---:|---:|---:|---:|---:|---|---:|']
for lg,label in leagues.items():
    row=[label+' '+lg]+[str(counts[lg,y]) for y in YEARS]+[max(m['match_date'] for m in finished if m['league']==lg),str(sum(m['league']==lg for m in pending))]
    report.append('| '+' | '.join(row)+' |')
report+=['','[九联赛完整度对比](coverage.md) · [近期比赛明细](recent.csv) · [球队分赛季统计](team_seasons.csv)','', '球队统计为各赛季截至最后一场完赛的汇总，近五场从左到右由早到晚。仅供复盘，不得用赛季末汇总去预测赛季中的比赛。','', '## 覆盖与限制','',f"- 双方射门和射正齐全 {summary_data['shots']:,} 场，来源提供双方 xG {summary_data['xg']:,} 场。未以模型估算冒充实测字段。",
         f"- 平均胜平负早盘 {summary_data['opening']:,} 场，收盘 {summary_data['closing']:,} 场。早盘和收盘独立存储，收盘与赛后字段不能作为早盘输入。",
         f'- 近期 ESPN 详情 {len(details)} 场。确认的单队首发名单 {xi} 份，双方均有 11 人首发 {both} 场。替补名单不等于出场。',
         f'- [来源文件、校验值与待核查项](manifest.json) 记录 {len(issues)} 个异常。最近完赛日期不保证该日期之前每场均已返回。',
         '', '## 读取方法','', '在仓库根目录用 Python 3.11 读取按日期排序的完赛记录。传给 core/predict.py 时只选相同联赛，并按预测日期截断。','',
         '    import gzip, json', '    with gzip.open("foundation/matches.jsonl.gz", "rt", encoding="utf-8") as f:', '        history = [m for m in map(json.loads, f) if m["league"] == "E0"]','',
         'matches 为赛果与比赛统计，teams 为球队，events 为已核对赛事编号的近期场地、阵容和个人统计，pending 为尚未确认的旧赛程。四个文件均为 gzip 压缩的逐行 JSON。event_id 和 match_id 用于关联。缺失值为空或省略，勿按零处理。', '',
         '来源为 [Football-Data](https://www.football-data.co.uk/data.php) 和 [ESPN](https://www.espn.com/soccer/)。仅供个人研究。原 history 目录及 HEAD.json 保持不变。运行 python build_base.py 或在 Actions 手动运行 Refresh football foundation 可重建本批次。']
(OUT/'README.md').write_text('\n'.join(report)+'\n')

# League audit: counts always use completed fixtures, never repeated price snapshots.
def coverage_report():
    basic='fthg ftag ftr hthg htag htr hs as_ hst ast hf af hc ac hy ay hr ar'.split()
    pair=['avg_'+phase+'_'+side for phase in ('open','close') for side in 'hda']
    lines=['# 九个联赛的数据覆盖率','',NOW.astimezone(timezone(timedelta(hours=9))).strftime('日本时间 %Y-%m-%d %H:%M')+' · [基础数据](README.md) · [盘口与预测](../monitor/README.md) · [下载明细](coverage.csv)','',
           '每场完赛只计算一次。以下衡量现有记录的字段完整程度，不能说明所有实际比赛均已收录，也不能代表模型准确率。','',
           '## 按联赛比较','', '综合齐全要求同一场具备半全场赛果、双方射门、射正、犯规、角球、黄红牌、平均胜平负早盘和收盘、早盘让球线以及大小 2.5 球双边报价。xG 与首发另列。','',
           '| 联赛 | 已完赛 | 综合齐全 | 其中齐全场次 | 技术统计齐全 | 胜平负早收盘齐全 |','|---|---:|---:|---:|---:|---:|']
    results=[]
    def full(m,keys):return all(m.get(k) is not None and m.get(k)!='' for k in keys)
    def describe(rows):
        metrics={'统计':basic,'胜平负早收盘':pair,'让球线':['ah_line'],'大小球':['ou25_over','ou25_under'],'双方xG':['h_xg','a_xg'],'裁判':['referee'],
                 '综合':basic+pair+['ah_line','ou25_over','ou25_under']}
        v={k:sum(full(m,fields) for m in rows) for k,fields in metrics.items()}
        v['双方首发']=sum({t['side'] for t in details.get(m['match_id'],{}).get('teams',[]) if t.get('complete')}=={'home','away'} for m in rows)
        v['完赛']=len(rows);v['综合覆盖率']=format(v['综合']/len(rows),'.3%') if rows else '—'
        return v
    summary=[]
    for lg,title in leagues.items():
        rows=[m for m in finished if m['league']==lg]
        for y in ['全部']+YEARS:
            group=[m for m in rows if m['season']==y or y=='全部']
            v=describe(group);results.append({'联赛':title,'代码':lg,'赛季':y,**v})
            if y=='全部': overall=v
        season=describe([m for m in rows if m['season']==YEARS[-1]])
        historic=describe([m for m in rows if m['season']!=YEARS[-1]])
        feeds=describe([m for m in rows if m['source']=='football-data'])
        summary.append((title,overall,season,historic,feeds))
    with (OUT/'coverage.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(results[0]));w.writeheader();w.writerows(results)
    summary.sort(key=lambda a:-a[1]['综合']/a[1]['完赛'])
    for name,v,season,hist,source in summary:
        lines.append(f"| {name} | {v['完赛']:,} | {v['综合覆盖率']} | {v['综合']:,} | {v['统计']:,} | {v['胜平负早收盘']:,} |")
    lines+=['','## 本赛季和历史分开看','','近期先从 ESPN 核实的赛果可能还没有历史市场均价。把当季和前五季分开看，可以区分更新延迟与长期缺失。原始 xG 只计来源提供的值，首发只计主客队各 11 人均已核实的场次。','',
            '| 联赛 | 前五季综合覆盖 | 本季综合覆盖 | 本季双方 xG | 本季双方首发 | 本季完赛 |','|---|---:|---:|---:|---:|---:|']
    for name,v,season,hist,source in summary:
        lines.append(f"| {name} | {hist['综合覆盖率']} | {season['综合覆盖率']} | {season['双方xG']} | {season['双方首发']} | {season['完赛']} |")
    lines+=['','## 单看历史赛果文件','','只统计来自 Football-Data 的比赛。已由 ESPN 单独确认的近期结果不计入这张表。','',
            '| 联赛 | 完赛 | 综合齐全 | 缺项场次 | 裁判有记录 |','|---|---:|---:|---:|---:|']
    for name,v,season,hist,source in summary:
        lines.append(f"| {name} | {source['完赛']} | {source['综合覆盖率']} | {source['完赛']-source['综合']} | {source['裁判']} |")
    (OUT/'coverage.md').write_text('\n'.join(lines)+'\n')
coverage_report()
