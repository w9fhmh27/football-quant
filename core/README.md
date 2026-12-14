# 足球预测核心

源版本 w9fhmh27/football-quant @ 0cefd3ba3ddd7074b3e85292f358d60cd524b366。Python 3.11 标准库。所有命令在 core 目录执行。

    python -m unittest discover -s tests -v
    python -c "from predict import predict; print(predict([], 'A', 'B', '2026-12-14', (2.1, 3.2, 3.5))['final_probs'])"

predict(history, 主队ID, 客队ID, 比赛日期, 市场赔率) 返回按主胜、平、客胜排序的 final_probs。赔率也按这个顺序输入。示例只演示输入格式。

history 使用同一联赛的已完赛字典列表，包含 match_date（YYYY-MM-DD）、home_team_id、away_team_id、fthg、ftag 和 ftr（H、D 或 A）。仅使用比赛日前的记录。少于 30 场时需要赔率。可选关键字为 ah_line、ou25_over、ou25_under、intel。

沿用原先的 Dixon-Coles、Elo、代理 xG、赔率去水、加权融合和离线情报修正。数据齐全时按原日扫描逻辑加载 14 特征模型。17 特征模型单独保留，显式调用 extract_feature_vector 时传入 include_steam=True 和三项 steam_deltas。两个权重文件均未经重新训练。

layer2_model.train_meta 的训练入口改收按联赛代码分组的完赛字典列表映射，使用独立输出目录保存新权重。保留时间顺序回测及 Brier、对数损失函数。无需数据库、网络或密钥。测试只验证算法行为，不代表预测准确率。
