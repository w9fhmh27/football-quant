"""Deterministic board accounting and replay. No network or model refitting."""
from copy import deepcopy
from decision import V, apply_filters, assess, parse, price_all_markets
from cn_strategy import evaluate_cn_board


def record_board(ledger, board):
    """One immutable first published observation per version and distinct selection."""
    at = parse(board['asof'])
    plan = board['plan']
    for kind in ('singles', 'parlays'):
        for ticket in plan[kind]:
            legs = [ticket] if kind == 'singles' else ticket['legs']
            if not all(at < parse(x['until']) <= parse(x['kick']) for x in legs):
                raise ValueError("expired CN offer")
            if len({x['id'] for x in legs}) != len(legs):
                raise ValueError("duplicate match in parlay")
            ids = sorted(f"{x['id']}:{x['kick']}:{x['handicap']}:{x['index']}" for x in legs)
            key = '|'.join([board['version'], kind, *ids])
            if key not in ledger:
                ledger[key] = dict(asof=board['asof'], version=board['version'], kind=kind,
                                   legs=deepcopy(legs), prob=ticket['prob'], ev=ticket['ev'],
                                   odds=ticket['sp'] if kind == 'singles' else ticket['odds'])


def settle(ticket, results):
    """Only score verified final results. Void the whole simulated ticket on cancellation."""
    won = True
    pending = False
    for leg in ticket['legs']:
        result = results.get(leg['id'], {})
        if 'void' in result:
            return 'void', None
        if 'outcome' not in result or len(result.get('score') or []) != 2:
            pending = True
            continue
        kickoff = parse(result['kick'])
        if abs((kickoff-parse(leg['kick'])).total_seconds()) > 3600 or parse(ticket['asof']) >= kickoff:
            return 'void', None
        home, away = result['score']
        diff = home + leg['handicap'] - away
        won &= leg['index'] == (0 if diff > 0 else 2 if diff < 0 else 1)
    if pending:
        return 'pending', None
    return ('win', ticket['odds']-1) if won else ('loss', -1.0)


def cn_review(ledger, results):
    stats = {}
    rows = []
    for t in sorted(ledger.values(), key=lambda x:x['asof'], reverse=True):
        status, net = settle(t, results)
        group = stats.setdefault(t['version'], {})
        b = group.setdefault(t['kind'],dict(pending=0,void=0,win=0,loss=0,profit=0.0))
        b[status] += 1
        b['profit'] = round(b['profit']+(net or 0), 6)
        label = ' + '.join(f"{x['num']} {x['match']} {x['market']}{x['side']}" for x in t['legs'])
        state = dict(pending='待结算',void='作废',win='命中',loss='未中')[status]
        rows.append(f"| {t['asof']} | {t['version']} | {label} | {t['odds']:.3f} | {state} |")
    lines = ['## 竞彩模拟复盘', '', '单关和二串一单独统计，与上方海外报价分开。每个版本首次展示时锁定同一组合的方向、时间与赔率，每组按 1 单位等额模拟。任一场作废则整组作废。', '',
             '[查看全部锁定记录](cn_forecasts.json)', '']
    if rows:
        for ver, group in sorted(stats.items()):
            for kind, b in group.items():
                n = b['win'] + b['loss']
                b.update(settled=n,roi=b['profit']/n if n else None)
                title = '单关' if kind == 'singles' else '二串一'
                lines.append(f"- v{ver} {title}已结算 {n} 组，命中 {b['win']} 组，净收益 {b['profit']:+.3f} 单位，待结算 {b['pending']} 组，作废 {b['void']} 组。")
        lines += ['', '| 首次展示（UTC） | 版本 | 组合 | 赔率 | 结果 |','|---|---|---|---:|---|', *rows[:80]]
    else:
        lines.append('尚无已锁定的竞彩方案。')
    return stats, '\n'.join(lines)+'\n'


def audit_snapshot(snapshot, models):
    """Reapply the live gates to frozen pre-match outputs, including domestic offers."""
    if snapshot.get('version') != V or 'cn' not in snapshot:
        return None
    decisions = {}
    for g in snapshot['games']:
        d = g['decision']
        if 'probs' not in d:
            continue
        mb = dict(d['market_intel'], trend=g['signal'])
        x = d['inputs']
        pa = models[0].predict_probs(x['base'])
        pb = models[1].predict_probs(x['steam'])
        new = apply_filters(assess(pa,pb,d['odds'],d['shift']),mb,d['ready'])
        new['full_markets'] = price_all_markets(tuple(new['probs']),ou25_prob=x['ou25'],ah_eff=x['ah_eff'])
        if new['full_markets'] != d['full_markets']:
            raise ValueError('derived market mismatch '+g['id'])
        if any(new[k]!=d[k] for k in ('probs','ev','pick','status','reason')):
            raise ValueError('decision mismatch '+g['id'])
        decisions[g['id']] = new
    cn = snapshot['cn']
    if cn['asof'] != snapshot['asof'] or cn['version'] != snapshot['version']:
        raise ValueError('mismatched CN snapshot')
    for e in cn['entries']:
        d = decisions[e['id']]
        if e.get('rq_probs') and e['rq_probs'] != d['full_markets']['hhad'][f"{e['rq_line']:+d}"]:
            raise ValueError('CN handicap mismatch')
        if e['model_probs'] != d['probs'] or e['ready'] != d['ready']:
            raise ValueError('CN probability mismatch')
    if evaluate_cn_board(cn['entries']) != cn['plan']:
        raise ValueError('CN plan mismatch')
    return len(decisions)
