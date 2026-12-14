# 足球预测与研究

## [五大联赛可视化看板（前端页面）](https://w9fhmh27.github.io/football-quant/) · [本地打开](docs/index.html)

展示欧洲五大联赛 **Pinnacle / Polymarket / Unibet / Bet365 / DraftKings** 五机构实时比价、每 30 分钟打点走势图、跨庄资金趋势雷达、中国竞彩 SP 对照与 CLV 分版本复盘（需在仓库 Settings → Pages 开启 `main` 分支 `/docs` 目录，或直接双击本地 [docs/index.html](docs/index.html) 打开）。

## [今日建议 · 免登录手机页](https://pitchscan-nine.vrk26r97p8.chatgpt.site)

按北京时间和竞彩销售日，只展示五大联赛中不让球胜平负单关的模拟结论。国内数据为彩票宝公开参考，状态和奖金以体彩终端为准。过期、仅过关或无法核实的场次不列为建议。

## [五大联赛海外盘口与模型明细](monitor/README.md)

跟踪英超、西甲、意甲、德甲、法甲未来 7 天的比赛，每 30 分钟计划更新。点击比赛查看初盘、当前价格、多家机构对比、资金趋势与模拟选择的理由。时间为日本时间，超过页面标注的有效期请查看[采集记录](https://github.com/w9fhmh27/football-quant/actions/workflows/odds.yml)。

[五大联赛数据对比](foundation/coverage.md) · [赛后复盘](monitor/review.md) · [算法与验证](MODEL.md) · [决策明细](monitor/decisions.csv) · [多庄趋势](monitor/multibook.csv)

[全部报价](monitor/prices.csv) · [历史快照](monitor/history) · [变动记录](monitor/changes.json)

## 基础数据与模型

[基础数据与覆盖情况](foundation/README.md) · [近期赛果与首发人数](foundation/recent.csv) · [球队赛季统计](foundation/team_seasons.csv) · [预测核心](core/README.md)

赛前分析和复盘覆盖欧洲五大联赛（英超、西甲、意甲、德甲、法甲）。后台模拟账本基于海外报价，不能视为国内单关成绩。

基础数据覆盖英超、西甲、德甲、法甲、意甲，从 2021/22 赛季开始。各联赛实际完赛日期、未确认场次及字段覆盖量以基础数据页为准。

- **训练和预测**　使用 foundation/matches.jsonl.gz 中的已完赛记录，按联赛和比赛日期筛选。赛后统计仅可用于之后的比赛。
- **人工复盘**　近期赛果按日期倒序排列，球队统计列出胜平负、进失球及最近五场表现。未确认的比赛单独存放。
- **维护**　[手动更新与运行记录](https://github.com/w9fhmh27/football-quant/actions/workflows/foundation.yml) · [数据来源与校验值](foundation/manifest.json) · [构建程序](build_base.py)。每日日本时间 09:23 计划更新历史赛果。独立的半小时任务跟踪赛前变化、生成模拟建议、核对比分并更新复盘。所有结果保留在私有仓库内。

## 原始归档

以下是 2026 年 12 月 13 日的旧批次快照。保留作原始记录，最新汇总见[基础数据页](foundation/README.md)。

<details>
<summary>查看旧批次明细</summary>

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

### 旧批次数据质量

采集警告　goals

赛事关联　0 / 0。未成功匹配的外部赛事保留原始 ID，不强行合并。

[查看旧批次状态](status.json)

天气与城市坐标来源　[Open-Meteo](https://open-meteo.com/) 和 [GeoNames](https://www.geonames.org/)。赛程和球员信息来自 ESPN 等数据源。仅供个人研究。

</details>
