"""Verified 2026/27 Championship roster snapshots, separated from pre-match model inputs."""
import json,csv,gzip,time,urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import timedelta,timezone

CLUBS={
  "314": [
    "E1_LINCOLN",
    "Lincoln City",
    "林肯城"
  ],
  "318": [
    "E1_SWANSEA",
    "Swansea City",
    "斯旺西"
  ],
  "333": [
    "E1_BRISTOL_CITY",
    "Bristol City",
    "布里斯托尔城"
  ],
  "334": [
    "E1_QPR",
    "Queens Park Rangers",
    "女王公园巡游者"
  ],
  "336": [
    "E1_STOKE",
    "Stoke City",
    "斯托克城"
  ],
  "347": [
    "E1_CARDIFF",
    "Cardiff City",
    "卡迪夫城"
  ],
  "352": [
    "E1_WREXHAM",
    "Wrexham",
    "雷克瑟姆"
  ],
  "358": [
    "E1_BOLTON",
    "Bolton Wanderers",
    "博尔顿"
  ],
  "365": [
    "E1_BLACKBURN",
    "Blackburn Rovers",
    "布莱克本"
  ],
  "369": [
    "E1_MIDDLESBROUG",
    "Middlesbrough",
    "米德尔斯堡"
  ],
  "371": [
    "E0_WHU",
    "West Ham United",
    "西汉姆联"
  ],
  "372": [
    "E1_CHARLTON",
    "Charlton Athletic",
    "查尔顿"
  ],
  "374": [
    "E1_DERBY",
    "Derby County",
    "德比郡"
  ],
  "376": [
    "E1_SOUTHAMPTON",
    "Southampton",
    "南安普顿"
  ],
  "379": [
    "E1_BURNLEY",
    "Burnley",
    "伯恩利"
  ],
  "380": [
    "E0_WOL",
    "Wolverhampton Wanderers",
    "狼队"
  ],
  "381": [
    "E1_NORWICH",
    "Norwich City",
    "诺维奇"
  ],
  "383": [
    "E1_WEST_BROM",
    "West Bromwich Albion",
    "西布朗"
  ],
  "385": [
    "E1_PORTSMOUTH",
    "Portsmouth",
    "朴茨茅斯"
  ],
  "391": [
    "E1_MILLWALL",
    "Millwall",
    "米尔沃尔"
  ],
  "392": [
    "E1_BIRMINGHAM",
    "Birmingham City",
    "伯明翰"
  ],
  "394": [
    "E1_PRESTON",
    "Preston North End",
    "普雷斯顿"
  ],
  "395": [
    "E1_WATFORD",
    "Watford",
    "沃特福德"
  ],
  "398": [
    "E1_SHEFFIELD_UN",
    "Sheffield United",
    "谢菲尔德联"
  ]
}
NAMES={v[1]:v[2] for v in CLUBS.values()}
ROOT=Path('monitor')

def read_club(id):
    url=f'https://site.api.espn.com/apis/site/v2/sports/soccer/eng.2/teams/{id}/roster'
    for i in range(2):
        try:
            time.sleep(.3+i)
            with urllib.request.urlopen(url,timeout=10) as f: data=json.load(f)
            if str(data['team']['id'])!=id: raise ValueError('team mismatch')
            squad={}
            for player in data['athletes']:
                stats={}
                for cat in ((player.get('statistics') or {}).get('splits') or {}).get('categories',[]):
                    for r in cat.get('stats',[]):
                        if r.get('name') and r.get('value') is not None:stats[r['name']]=r['value']
                squad[str(player['id'])]=dict(name=player['displayName'],position=(player.get('position') or {}).get('abbreviation'),
                                               number=player.get('jersey'),stats=stats)
            if len(squad)<11:raise ValueError('roster too small')
            return id,dict(source=url,players=squad,season=(data.get('season') or {}).get('year'))
        except Exception as e:failure=type(e).__name__
    print('Roster unavailable',id,failure);return id,None

def refresh(now):
    ROOT.mkdir(exist_ok=True);file=ROOT/'squads.json';day=now.astimezone(timezone(timedelta(hours=9))).date().isoformat()
    data=json.loads(file.read_text()) if file.exists() else {}
    ids=[k for k in CLUBS if data.get(k,{}).get('day')!=day]
    if not ids:return
    with ThreadPoolExecutor(3) as pool:
        for k,d in pool.map(read_club,ids):
            if d:data[k]=dict(d,day=day,asof=now.isoformat(),team_id=CLUBS[k][0])
    file.write_text(json.dumps(data,ensure_ascii=False,sort_keys=True)+'\n')
    xi={}
    for r in map(json.loads,gzip.open('foundation/events.jsonl.gz','rt')):
        if r['match_id'].startswith('E1_'):
            for t in r['teams']:
                if t['complete']:xi[t['team_id']]={str(p['id']) for p in t['players'] if p.get('starter')}
    names=set();full=0;linked=0;fresh=0;rows=[]
    with (ROOT/'players.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f);w.writerow(['球队','ESPN 球员编号','球员','位置','球衣','有统计字段','进球','助攻','出场','更新日'])
        for id,(tid,label,cn) in sorted(CLUBS.items(),key=lambda t:t[1][1]):
            record=data.get(id,{});ps=record.get('players',{});names.update(ps)
            count=sum(bool(x['stats']) for x in ps.values());full+=count
            found=len(xi.get(tid,set()) & set(ps));linked+=found;fresh+=record.get('day')==day
            rows.append(f"| {cn} | {len(ps)} | {count} | {found} / {len(xi.get(tid,set()))} | {record.get('day','待更新')} |")
            for pid,p in ps.items():
                s=p['stats'];w.writerow([cn,pid,p['name'],p['position'],p['number'],'是' if s else '否',s.get('totalGoals',s.get('goals')),s.get('goalAssists',s.get('assists')),s.get('appearances'),record.get('day')])
    lines=['# 英冠 · 球队与球员','','[赛前看板](README.md) · [逐名球员](players.csv) · [来源与详细统计](squads.json) · [九联赛数据对比](../foundation/coverage.md)','',
           f'日本时间 {day}。本日成功更新 {fresh} / 24 队，共有 {len(names)} 名不同编号的球员。已关联 {linked} / {sum(map(len,xi.values()))} 个参考首发位置。','',
           '人数按 ESPN 阵容页统计。“有统计”指至少一个统计字段有值，不要求每项都齐全。参考首发取 12 月 11–13 日已核对的英冠上轮名单，非下一场已确认首发。球队统计用于人工核对，个人数据没有直接加入原模型。','',
           '| 球队 | 名单人数 | 有统计 | 参考首发匹配 | 名单日期 |','|---|---:|---:|---:|---|',*rows]
    (ROOT/'squads.md').write_text('\n'.join(lines)+'\n')
    print('ROSTERS',fresh,len(names),full,linked)
