# 足球研究数据仓库

第 **2** 批 · 2026-12-13 10:40 日本时间

**14,243** 场完赛 · **240** 个球队标识 · **2,542** 位有 ESPN 编号的球员 · **0** 份完整首发名单

以下数量为历史版本总数。同一场比赛的多次观察会分别计数。未接入或未返回的数据保留为空。

| 数据域 | SQLite 视图 | 历史版本 | 本轮新增 | 说明 |
|---|---|---:|---:|---|
| 比赛与联赛 | fq_league | 9 | 0 |  |
| 比赛与联赛 | fq_fixture | 14,329 | 0 |  |
| 比赛与联赛 | fq_event | 82 | 41 |  |
| 比赛与联赛 | fq_schedule | 86 | 86 |  |
| 球队与球员 | fq_team | 240 | 0 |  |
| 球队与球员 | fq_alias | 174 | 0 |  |
| 球队与球员 | fq_ranking | 348 | 174 |  |
| 球队与球员 | fq_squad | 164 | 82 |  |
| 球队与球员 | fq_player | 2,543 | 2,543 | 赛季累计数据的版本记录 |
| 首发与个人比赛记录 | fq_lineup | 0 | 0 |  |
| 首发与个人比赛记录 | fq_appearance | 0 | 0 | 名单中的球员，含未出场替补 |
| 赔率与成交 | fq_quote | 66,185 | 101 |  |
| 赔率与成交 | fq_extended | 42,759 | 15 |  |
| 赔率与成交 | fq_bookmaker | 0 | 0 | 仅在赔率 API 有返回时写入 |
| 赔率与成交 | fq_lottery | 25 | 25 | 包含让球与可用的总进球报价 |
| 赔率与成交 | fq_volume | 0 | 0 | 没有成交量数据源时留空 |
| 比赛环境与情报 | fq_environment | 0 | 0 |  |
| 比赛环境与情报 | fq_weather | 0 | 0 | 城市级预报，非球场实测 |
| 比赛环境与情报 | fq_injury | 321 | 72 |  |
| 比赛环境与情报 | fq_news | 36 | 18 |  |
| 预测与反馈 | fq_forecast | 12 | 12 | 每次看板预测单独保留 |
| 预测与反馈 | fq_assessment | 0 | 0 | 赛果入库后自动关联 |
| 预测与反馈 | fq_model | 1 | 1 |  |
| 预测与反馈 | fq_health | 1 | 1 |  |

## 本轮数据质量

采集警告　goals

赛事关联　0 / 0。未成功匹配的外部赛事保留原始 ID，不强行合并。

[检查本批次状态](status.json) · [数据字典与恢复方法](https://github.com/w9fhmh27/football-quant/blob/main/WAREHOUSE.md) · [运行记录](https://github.com/w9fhmh27/football-quant/actions)

天气与城市坐标来源　[Open-Meteo](https://open-meteo.com/) 和 [GeoNames](https://www.geonames.org/)。赛程和球员信息来自 ESPN 等数据源。仅供个人研究。
