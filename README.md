# 足球研究数据仓库

第 **3** 批 · 2026-12-13 23:28 日本时间

**14,243** 场完赛 · **240** 个球队标识 · **4,629** 位有 ESPN 编号的球员 · **0** 份完整首发名单

以下数量为历史版本总数。同一场比赛的多次观察会分别计数。未接入或未返回的数据保留为空。

| 数据域 | SQLite 视图 | 历史版本 | 本轮新增 | 说明 |
|---|---|---:|---:|---|
| 比赛与联赛 | fq_league | 9 | 0 |  |
| 比赛与联赛 | fq_fixture | 14,329 | 0 |  |
| 比赛与联赛 | fq_event | 115 | 33 |  |
| 比赛与联赛 | fq_schedule | 172 | 86 |  |
| 球队与球员 | fq_team | 355 | 115 |  |
| 球队与球员 | fq_alias | 174 | 0 |  |
| 球队与球员 | fq_ranking | 356 | 8 |  |
| 球队与球员 | fq_squad | 230 | 66 |  |
| 球队与球员 | fq_player | 4,631 | 2,088 | 赛季累计数据的版本记录 |
| 首发与个人比赛记录 | fq_lineup | 0 | 0 |  |
| 首发与个人比赛记录 | fq_appearance | 0 | 0 | 名单中的球员，含未出场替补 |
| 赔率与成交 | fq_quote | 66,282 | 97 |  |
| 赔率与成交 | fq_extended | 42,770 | 11 |  |
| 赔率与成交 | fq_bookmaker | 0 | 0 | 仅在赔率 API 有返回时写入 |
| 赔率与成交 | fq_lottery | 40 | 15 | 包含让球与可用的总进球报价 |
| 赔率与成交 | fq_volume | 0 | 0 | 没有成交量数据源时留空 |
| 比赛环境与情报 | fq_environment | 0 | 0 |  |
| 比赛环境与情报 | fq_weather | 0 | 0 | 城市级预报，非球场实测 |
| 比赛环境与情报 | fq_injury | 402 | 81 |  |
| 比赛环境与情报 | fq_news | 48 | 12 |  |
| 预测与反馈 | fq_forecast | 24 | 12 | 每次看板预测单独保留 |
| 预测与反馈 | fq_assessment | 0 | 0 | 赛果入库后自动关联 |
| 预测与反馈 | fq_model | 1 | 0 |  |
| 预测与反馈 | fq_health | 2 | 1 |  |

## 本轮数据质量

采集警告　goals

赛事关联　0 / 0。未成功匹配的外部赛事保留原始 ID，不强行合并。

[检查本批次状态](status.json) · [数据字典与恢复方法](https://github.com/w9fhmh27/football-quant/blob/main/WAREHOUSE.md) · [运行记录](https://github.com/w9fhmh27/football-quant/actions)

天气与城市坐标来源　[Open-Meteo](https://open-meteo.com/) 和 [GeoNames](https://www.geonames.org/)。赛程和球员信息来自 ESPN 等数据源。仅供个人研究。
