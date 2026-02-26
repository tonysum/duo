```
{
  "_comment": "在此文件中添加新币种，无需修改任何 Python 代码。系统启动时自动加载。",
  "_comment2": "必填: model, strategy, cooling_period_hours, consolidation_threshold",
  "_comment3": "model: 'weekly' | 'btc'   strategy: 'eth' | 'sol' | 'btc'   amplitude_levels: 'eth' | 'sol' | 'btc'",
  "EXAMPLE_USDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 20,
    "consolidation_threshold": 1.5,
    "weekly_lookback_days": 7,
    "amplitude_levels": "eth",
    "note": "示例：删除此条目或替换为真实币种",
    "last_optimized": "",
    "activate": false
  },
 
  
  "doge_comment": " DOGE: balanced and strong — test+744% (train-85% but test dominant)",
  "DOGEUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 12,
    "consolidation_threshold": 2.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:12h consol:2.0% (train+40% WR:65%, test+18% WR:60%, score:8.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "uni_comment": " UNI: moderate — test+235% (train-25%)",
  "UNIUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 36,
    "consolidation_threshold": 1.0,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=36h consol=1.0% lookback=10d (train+654% WR=73%, test+61% WR=73%)",
    "last_optimized": "2026-02-20",
    "activate": false,
    "weekly_lookback_days": 10
  },
  "hype_comment": " HYPE: test+295% (train+42%) — balanced",
  "HYPEUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 0.5,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:5h consol:0.5% (train+0% WR:0%, test+0% WR:0%, score:3.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "aave_comment": " AAVE: train great (+761%) but test negative — overfitting signal.  Using ETH defaults as conservative fallback.",
  "AAVEUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 1.2,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=24h consol=1.2% lookback=7d (train+231% WR=70%, test+316% WR=74%)",
    "last_optimized": "2026-02-20",
    "activate": false,
    "weekly_lookback_days": 7
  },
  "wld_comment": " WLD: all combos test-negative → market regime mismatch",
  "WLDUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 48,
    "consolidation_threshold": 1.5,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:48h consol:1.5% (train+343% WR:7780%, test-46% WR:5417%, score:2.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "trx_comment": " TRXUSDT: test+318% (train-29%)",
  "TRXUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 15,
    "consolidation_threshold": 1.8,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:15h consol:1.8% (train+1217% WR:6700%, test+205% WR:6207%, score:2.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "bch_comment": " BCHUSDT: test negative — overfitting; use conservative default",
  "BCHUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 48,
    "consolidation_threshold": 0.5,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:48h consol:0.5% (train+89% WR:7080%, test-3% WR:6250%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "ada_comment": " ADAUSDT: test+131% (train+211%)",
  "ADAUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 30,
    "consolidation_threshold": 2.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:30h consol:2.0% (train+20% WR:60%, test+15% WR:55%, score:7.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "link_comment": " LINKUSDT: test+47% (train+198%)",
  "LINKUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 36,
    "consolidation_threshold": 1.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:36h consol:1.0% (train+486% WR:7440%, test+280% WR:8500%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "ltc_comment": " LTCUSDT — Full-cycle WF (train 2022~2024): best:cooling:24h consol:1.0% (combo rank:1.5)",
  "ltc_comment2": " ⚠️ 2025 test 所有组合均负收益 (best:-0.1%)，振幅策略对 LTC 效果有限",
  "LTCUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 1.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:24h consol:1.0% (train+906% WR:64%, test:-13.8% WR:67%)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "avax_comment": " AVAXUSDT: test+348% (train-17%)",
  "AVAXUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 0.5,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:24h consol:0.5% (train+296% WR:7860%, test+23% WR:7143%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "sui_comment": " SUIUSDT: test+387% (train-4%)",
  "SUIUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 10,
    "consolidation_threshold": 1.8,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:10h consol:1.8% (train+1711% WR:7970%, test+175% WR:7547%, score:1.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "ton_comment": " TONUSDT: combo negative — test and train both weak",
  "TONUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 1.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:5h consol:1.0% (train+142% WR:6920%, test-27% WR:6316%, score:2.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "xlm_comment": " XLMUSDT: test-12% (train+437%) — test-negative",
  "XLMUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 1.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:24h consol:1.0% (train+2130% WR:7220%, test+195% WR:6739%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "dot_comment": " DOTUSDT: test-7% (train+347%) — test-negative",
  "DOTUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 48,
    "consolidation_threshold": 2.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:48h consol:2.0% (train+798% WR:6700%, test-23% WR:6531%, score:1.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "TAOUSDT_comment": "TAOUSDT: test+64% (train+277%)",
  "TAOUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 10,
    "consolidation_threshold": 1.8,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:10h consol:1.8% (train+441% WR:7620%, test-11% WR:6410%, score:1.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "1000PEPEUSDT_comment": "1000PEPEUSDT: test≈0% (train+235%) — marginal",
  "1000PEPEUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 36,
    "consolidation_threshold": 1.8,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:36h consol:1.8% (train+306% WR:7110%, test-45% WR:5862%, score:1.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "ETCUSDT_comment": "ETCUSDT: test+455% (train-72%)",
  "ETCUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 36,
    "consolidation_threshold": 1.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:36h consol:1.0% (train+911% WR:7000%, test+178% WR:7000%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "NEARUSDT_comment": "NEARUSDT: test+196% (train-57%)",
  "NEARUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 20,
    "consolidation_threshold": 1.2,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:20h consol:1.2% (train+290% WR:7140%, test-71% WR:6216%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "ONDOUSDT_comment": "ONDOUSDT: test+249% (train+5%)",
  "ONDOUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 36,
    "consolidation_threshold": 1.5,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:36h consol:1.5% (train+13% WR:5450%, test-22% WR:6250%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  " ICPUSDT_comment": "ICPUSDT: test+360% (train-63%)",
  "ICPUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 10,
    "consolidation_threshold": 1.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:10h consol:1.0% (train+191% WR:6520%, test-42% WR:5385%, score:2.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  " ATOMUSDT_comment": "ATOMUSDT: test+466% (train-93%)",
  "ATOMUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 1.8,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:24h consol:1.8% (train+146% WR:7250%, test-63% WR:6140%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "POLUSDT_comment": "POLUSDT: test+785% (train+40%) — best balance in batch!",
  "POLUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 15,
    "consolidation_threshold": 0.8,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:15h consol:0.8% (train+190% WR:8570%, test+60% WR:7333%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "ENAUSDT_comment": "ENAUSDT: test+239% (train+61%)",
  "ENAUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 1.8,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:5h consol:1.8% (train+197% WR:7080%, test+343% WR:7619%, score:2.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "RENDERUSDT_comment": "RENDERUSDT: test+198% (train-34%)",
  "RENDERUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 1.5,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:24h consol:1.5% (train+134% WR:7690%, test-5% WR:6667%, score:2.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "ARBUSDT_comment": "ARBUSDT: test+131% (train+210%) — balanced",
  "ARBUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 10,
    "consolidation_threshold": 1.5,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:10h consol:1.5% (train+698% WR:7260%, test-60% WR:5946%, score:2.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "FILUSDT_comment": "FILUSDT: test+146% (train+164%) — balanced",
  "FILUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 10,
    "consolidation_threshold": 2.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:10h consol:2.0% (train+605% WR:6850%, test+174% WR:7000%, score:1.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "APTUSDT_comment": "APTUSDT: test+303% (train-58%)",
  "APTUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 48,
    "consolidation_threshold": 0.8,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:48h consol:0.8% (train+546% WR:8500%, test-49% WR:5333%, score:1.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "VETUSDT_comment": "VETUSDT: test+600% (train-94%)",
  "VETUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 48,
    "consolidation_threshold": 2.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:48h consol:2.0% (train+64% WR:6730%, test-16% WR:6341%, score:1.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "JUPUSDT_comment": "JUPUSDT: test-52% (train+972%) — test-negative",
  "JUPUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 1.5,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:24h consol:1.5% (train+108% WR:6920%, test+38% WR:7000%, score:2.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  " SEIUSDT_comment": "SEIUSDT: test+180% (train+13%)",
  "SEIUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 15,
    "consolidation_threshold": 1.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:15h consol:1.0% (train+144% WR:7500%, test+4% WR:6842%, score:1.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "ALGOUSDT_comment": "ALGOUSDT: test+374% (train+15%)",
  "ALGOUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 1.2,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:5h consol:1.2% (train+1092% WR:7270%, test-62% WR:6053%, score:1.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "KASUSDT_comment": "KASUSDT: test-50% (train+485%) — test-negative",
  "KASUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 10,
    "consolidation_threshold": 1.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:10h consol:1.0% (train+766% WR:8500%, test+222% WR:7600%, score:2.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "TRUMPUSDT_comment": "TRUMPUSDT: test+297% (train+161%) — balanced!",
  "TRUMPUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 0.8,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:5h consol:0.8% (train+0% WR:0%, test+64% WR:6923%, score:2.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "XMRUSDT_comment": "XMRUSDT: test+201% (train-79%)",
  "XMRUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 10,
    "consolidation_threshold": 1.2,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:10h consol:1.2% (train+438% WR:6480%, test-88% WR:4565%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "ZECUSDT_comment": "ZECUSDT: test+121% (train-39%)",
  "ZECUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 15,
    "consolidation_threshold": 1.5,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:15h consol:1.5% (train+789% WR:6950%, test-10% WR:7000%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "QNTUSDT_comment": "QNTUSDT: test+5% (train+395%) — marginal test-period",
  "QNTUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 48,
    "consolidation_threshold": 1.0,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:48h consol:1.0% (train+495% WR:6950%, test-6% WR:7407%, score:2.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "HBARUSDT_comment": "HBARUSDT: test+121% (train+358%) — balanced!",
  "HBARUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 1.5,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:5h consol:1.5% (train+8142% WR:7780%, test-91% WR:5273%, score:2.0)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "EGLDUSDT_comment": "EGLDUSDT: test-40% (train+108%) — test-negative",
  "EGLDUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 20,
    "consolidation_threshold": 1.8,
    "amplitude_levels": "eth",
    "note": "Full-cycle WF: cooling:20h consol:1.8% (train+865% WR:6890%, test+34% WR:6607%, score:1.5)",
    "last_optimized": "2026-02-19",
    "activate": false
  },
  "ASTERUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 1.8,
    "weekly_lookback_days": 5,
    "amplitude_levels": "eth",
    "note": "Added via CLI. Pending WF optimization.",
    "last_optimized": "",
    "activate": false
  },
  "PUMPUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 15,
    "consolidation_threshold": 2.0,
    "weekly_lookback_days": 5,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=15h consol=2.0% lookback=5d (train+23% WR=75%, test+16% WR=67%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },

  "ETHUSDT 2021-11-01至2026-02-19 27万 比较均衡": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 20,
    "consolidation_threshold": 1.2,
    "weekly_lookback_days": 7,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=20h consol=1.2% lookback=7d (train+980% WR=65%, test+715% WR=77%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },

  "ETHUSDT 2025-01-01至2026-02-19 34万 比较激进": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 20,
    "consolidation_threshold": 1.5,
    "weekly_lookback_days": 5,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=20h consol=1.2% lookback=7d (train+980% WR=65%, test+715% WR=77%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },

  "BTCUSDT 2021-11-01至2024-12-31 25万 比较均衡": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 2.0,
    "weekly_lookback_days": 5,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=24h consol=2.0% lookback=5d (train+2265% WR=64%, test+182% WR=66%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },

  "BTCUSDT 2025-01-01至2026-02-19 63万 比较激进": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 0.8,
    "weekly_lookback_days": 7,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=24h consol=0.8% lookback=7d (train+660% WR=72%, test+342% WR=81%)",
    "last_optimized": "2026-02-20",
    "activate": false
  }


  "xrp_comment": " XRP: test+992% (train+31%) — strong out-of-sample generalization",
  "XRPUSDT 2021-11-01至2026-02-19 100万 比较激进": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 15,
    "consolidation_threshold": 1.8,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=15h consol=1.8% lookback=7d (train+611% WR=65%, test+1417% WR=77%)",
    "last_optimized": "2026-02-20",
    "activate": false,
    "weekly_lookback_days": 7
  },
  
  "XRPUSDT 2025-01-01至2026-02-19 14万 比较均衡": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 15,
    "consolidation_threshold": 1.8,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=15h consol=1.8% lookback=7d (train+611% WR=65%, test+1417% WR=77%)",
    "last_optimized": "2026-02-20",
    "activate": false,
    "weekly_lookback_days": 7
  },

  "XRPUSDT 2025-01-01至2026-02-19 21万 比较激进": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 1.5,
    "weekly_lookback_days": 7,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=5h consol=1.5% lookback=7d (train+611% WR=65%, test+1417% WR=77%)",
    "last_optimized": "2026-02-20",
    "activate": false
    
  },
   
  "XRPUSDT 2021-01-01至2026-02-19 -9730 激进过火": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 1.5,
    "weekly_lookback_days": 7,
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=5h consol=1.5% lookback=7d (train+611% WR=65%, test+1417% WR=77%)",
    "last_optimized": "2026-02-20",
    "activate": false
    
  },

  "BNBUSDT 2025-01-01至2026-02-19 8.7万 比较均衡": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 1.2,
    "weekly_lookback_days": 14,    
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=24h consol=1.2% lookback=14d (train+1140% WR=79%, test+727% WR=78%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },

  "BNBUSDT 2025-01-01至2026-02-19 8.2万 比较均衡": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 0.8,
    "weekly_lookback_days": 5,    
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=24h consol=0.8% lookback=5d (train+1140% WR=79%, test+727% WR=78%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },

  "BNBUSDT 2022-01-01至2024-12-31 4.9万 比较均衡": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 24,
    "consolidation_threshold": 0.8,
    "weekly_lookback_days": 5,    
    "amplitude_levels": "eth",
    "note": "WF 2026-02-20: cooling=24h consol=0.8% lookback=5d (train+1140% WR=79%, test+727% WR=78%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },

   "SOLUSDT 2021-01-01至2026-02-19 34万 比较激进": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 20,
    "consolidation_threshold": 1.8,
    "weekly_lookback_days": 7,
    "amplitude_levels": "sol",
    "note": "WF 2026-02-20: cooling=20h consol=1.8% lookback=7d (train+3343% WR=66%, test+2% WR=49%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },

   "SOLUSDT 2021-01-01至2024-12-31 15万 比较均衡": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 1.8,
    "weekly_lookback_days": 7,
    "amplitude_levels": "sol",
    "note": "WF 2026-02-20: cooling=20h consol=1.8% lookback=7d (train+3343% WR=66%, test+2% WR=49%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },


   "SOLUSDT 2025-01-01至2026-02-19 4.8万 比较均衡": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 5,
    "consolidation_threshold": 1.8,
    "weekly_lookback_days": 7,
    "amplitude_levels": "sol",
    "note": "WF 2026-02-20: cooling=20h consol=1.8% lookback=7d (train+3343% WR=66%, test+2% WR=49%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },


   "SOLUSDT 2025-01-01至2026-02-19 7千 相当差": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 48,
    "consolidation_threshold": 1.5,
    "weekly_lookback_days": 7,
    "amplitude_levels": "sol",
    "note": "WF 2026-02-20: cooling=20h consol=1.8% lookback=7d (train+3343% WR=66%, test+2% WR=49%)",
    "last_optimized": "2026-02-20",
    "activate": false
  },
}

```