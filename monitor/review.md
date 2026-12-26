# 五大联赛赛后复盘

[返回决策页](README.md) · [全部记录](review.csv) · [原始赛果](results.json) · [赛前记录](forecasts.json)

更新于 12/27 04:52 日本时间。统计英超、西甲、意甲、德甲、法甲五大联赛。每场仅记一次。首次符合条件的模拟选择立即锁定，之后的变盘不会改写它。无选择的比赛保留最后一次有效的赛前预测。

已跟踪 80 场，已锁定待结算 0 场。

已结算预测 49 场，最高概率方向命中率 61.2%。模型 Brier 0.5250，同期去水市场 0.5285，越低越好。

模拟结算 6 场，命中 3，净收益 +4.30 单位，收益率 +71.7%。

已完赛临场参考 CLV（共 5 场）：均值 **-8.09%**（>0 表示锁定时拿到了优于临场基准的价格）。

临场参考 CLV 只统计已确认完赛、开球前 30 分钟内有带时间戳报价的模拟选择。使用最后一次赛前采样，排除作废、待赛及无时间戳的旧记录。

### 按模型版本分账

| 版本 | 跟踪 | 待结算 | 已结算选择 | 已评分预测 | 方向命中率 | 模型 Brier | 市场 Brier | 净收益 | CLV |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| v1.0 | 6 | 0 | 6 | 6 | 66.7% | 0.4463 | 0.4683 | +4.30 | -8.09% |
| v2.1 | 3 | 0 | 0 | 3 | 33.3% | 0.7862 | 0.7813 | +0.00 | — |
| v2.3 | 71 | 0 | 0 | 40 | 62.5% | 0.5172 | 0.5185 | +0.00 | — |

每次模拟选择按 1 单位等额记账，命中净额为十进制赔率减一，未中记负一。仅采用 ESPN 确认的常规时间完赛结果。取消、确认改期或失效记录不计入收益。

| 开球 | 比赛 | 模拟选择 | 比分 | 净额 |
|---|---|---|---|---:|
| 01/03 04:45 | Monza vs AC Milan | 观望  | 待赛果 |  |
| 01/03 02:30 | AFC Bournemouth vs Aston Villa | 观望  | 待赛果 |  |
| 01/03 02:30 | Real Sociedad vs Osasuna | 放弃  | 待赛果 |  |
| 01/03 02:00 | AS Roma vs Frosinone | 放弃  | 待赛果 |  |
| 01/03 01:00 | Brest vs Marseille | 放弃  | 待赛果 |  |
| 01/03 00:15 | Levante vs Valencia | 放弃  | 待赛果 |  |
| 01/03 00:00 | Sunderland vs Hull City | 观望  | 待赛果 |  |
| 01/03 00:00 | Nottingham Forest vs Fulham | 观望  | 待赛果 |  |
| 01/03 00:00 | Liverpool vs Coventry City | 观望  | 待赛果 |  |
| 01/03 00:00 | Brentford vs Crystal Palace | 观望  | 待赛果 |  |
| 01/03 00:00 | Arsenal vs Ipswich Town | 观望  | 待赛果 |  |
| 01/02 23:00 | Fiorentina vs Lazio | 放弃  | 待赛果 |  |
| 01/02 23:00 | Torino vs Venezia | 放弃  | 待赛果 |  |
| 01/02 22:00 | Rayo Vallecano vs Atlético Madrid | 放弃  | 待赛果 |  |
| 01/02 21:30 | Brighton & Hove Albion vs Manchester United | 观望  | 待赛果 |  |
| 01/02 20:30 | Cagliari vs Genoa | 放弃  | 待赛果 |  |
| 01/02 05:00 | Leeds United vs Everton | 观望  | 待赛果 |  |
| 12/31 05:15 | Ipswich Town vs Chelsea | 放弃  | 待赛果 |  |
| 12/31 05:15 | Aston Villa vs Liverpool | 放弃  | 待赛果 |  |
| 12/31 04:30 | Coventry City vs Brentford | 放弃  | 待赛果 |  |
| 12/31 04:30 | Newcastle United vs Nottingham Forest | 放弃  | 待赛果 |  |
| 12/31 04:30 | Manchester United vs Sunderland | 放弃  | 待赛果 |  |
| 12/31 04:30 | Fulham vs Arsenal | 放弃  | 待赛果 |  |
| 12/31 04:30 | Crystal Palace vs AFC Bournemouth | 放弃  | 待赛果 |  |
| 12/30 05:15 | Everton vs Manchester City | 放弃  | 待赛果 |  |
| 12/30 04:30 | Tottenham Hotspur vs Brighton & Hove Albion | 放弃  | 待赛果 |  |
| 12/30 04:30 | Hull City vs Leeds United | 观望  | 待赛果 |  |
| 12/28 04:00 | Crystal Palace vs Arsenal | 放弃  | 待赛果 |  |
| 12/28 01:30 | Manchester United vs Nottingham Forest | 放弃  | 待赛果 |  |
| 12/27 23:00 | Coventry City vs Chelsea | 放弃  | 待赛果 |  |
| 12/27 05:00 | Newcastle United vs Manchester City | 放弃  | 待赛果 |  |
| 12/27 02:30 | Hull City vs Liverpool | 观望  | 1–1 |  |
| 12/27 00:00 | Tottenham Hotspur vs AFC Bournemouth | 放弃  | 1–0 |  |
| 12/27 00:00 | Fulham vs Brighton & Hove Albion | 放弃  | 0–4 |  |
| 12/27 00:00 | Ipswich Town vs Brentford | 放弃  | 0–0 |  |
| 12/27 00:00 | Everton vs Sunderland | 放弃  | 0–2 |  |
| 12/26 21:30 | Aston Villa vs Leeds United | 放弃  | 2–0 |  |
| 12/22 05:00 | Chelsea vs Aston Villa | 放弃  | 0–2 |  |
| 12/22 05:00 | Athletic Club vs Real Betis | 放弃  | 2–1 |  |
| 12/21 05:00 | Deportivo vs Real Madrid | 平局 6.0 | 0–3 | -1.000 |
| 12/21 04:45 | Atalanta vs Napoli | 平局 3.6 | 2–2 | +2.600 |
| 12/21 03:30 | Schalke 04 vs Borussia Mönchengladbach | 放弃  | 2–1 |  |
| 12/21 02:30 | Getafe vs Levante | 放弃  | 1–0 |  |
| 12/21 02:30 | Alavés vs Elche | 放弃  | 2–0 |  |
| 12/21 02:00 | Genoa vs Udinese | 放弃  | 0–2 |  |
| 12/21 01:30 | Arsenal vs Manchester United | 放弃  | 3–2 |  |
| 12/21 01:30 | 1. FC Union Berlin vs TSG Hoffenheim | 放弃  | 1–5 |  |
| 12/21 00:15 | Celta Vigo vs Atlético Madrid | 放弃  | 0–2 |  |
| 12/20 23:30 | SC Freiburg vs VfB Stuttgart | 放弃  | 2–1 |  |
| 12/20 23:00 | Torino vs Cagliari | 放弃  | 1–0 |  |
| 12/20 23:00 | Venezia vs Monza | 放弃  | 1–2 |  |
| 12/20 23:00 | Sunderland vs Crystal Palace | 放弃  | 2–2 |  |
| 12/20 23:00 | Brighton & Hove Albion vs Ipswich Town | 放弃  | 4–0 |  |
| 12/20 23:00 | Nottingham Forest vs Everton | 放弃  | 2–1 |  |
| 12/20 22:00 | Rayo Vallecano vs Málaga | 放弃  | 3–2 |  |
| 12/20 20:30 | Fiorentina vs Bologna | 放弃  | 1–3 |  |
| 12/20 05:00 | Barcelona vs Real Sociedad | 放弃  | 3–0 |  |
| 12/20 04:45 | AS Roma vs Juventus | 放弃  | 0–3 |  |
| 12/20 02:30 | Liverpool vs Tottenham Hotspur | 放弃  | 2–1 |  |
| 12/20 02:30 | Osasuna vs Villarreal | 客胜 2.4 | 1–3 | +1.400 |
| 12/20 02:30 | RB Leipzig vs Borussia Dortmund | 放弃  | 2–0 |  |
| 12/20 02:00 | AC Milan vs Como | 放弃  | 1–1 |  |
| 12/20 00:15 | Valencia vs Espanyol | 放弃  | 0–2 |  |
| 12/20 00:00 | AFC Bournemouth vs Coventry City | 放弃  | 1–1 |  |
| 12/20 00:00 | Manchester City vs Hull City | 平局 7.5 | 2–1 | -1.000 |
| 12/20 00:00 | Leeds United vs Fulham | 平局 3.7 | 3–0 | -1.000 |
| 12/19 23:30 | SV Elversberg vs Hamburg SV | 放弃  | 1–1 |  |
| 12/19 23:30 | Mainz vs FC Cologne | 放弃  | 2–2 |  |
| 12/19 23:30 | FC Augsburg vs SC Paderborn 07 | 放弃  | 3–2 |  |
| 12/19 23:30 | Bayer Leverkusen vs Eintracht Frankfurt | 放弃  | 4–1 |  |
| 12/19 23:00 | Sassuolo vs Parma | 放弃  | 4–1 |  |
| 12/19 22:00 | Sevilla vs Racing Santander | 放弃  | 4–0 |  |
| 12/19 21:30 | Brentford vs Newcastle United | 放弃  | 1–4 |  |
| 12/19 04:45 | Lecce vs Internazionale | 放弃  | 1–5 |  |
| 12/19 04:30 | Bayern Munich vs Werder Bremen | 放弃  | 2–0 |  |
| 12/19 02:30 | Frosinone vs Lazio | 放弃  | 2–6 |  |
| 12/15 05:00 | Hull City vs Tottenham Hotspur | 主胜 4.3 | 2–0 | +3.300 |
| 12/15 05:00 | Espanyol vs Celta Vigo | 放弃  | 1–1 |  |
| 12/15 04:45 | Juventus vs Monza | 放弃  | 1–2 |  |
| 12/15 02:30 | Atalanta vs Genoa | 放弃  | 3–0 |  |

## 竞彩模拟复盘

单关和二串一单独统计，与上方海外报价分开。每个版本首次展示时锁定同一组合的方向、时间与赔率，每组按 1 单位等额模拟。任一场作废则整组作废。

[查看全部锁定记录](cn_forecasts.json)

尚无已锁定的竞彩方案。
