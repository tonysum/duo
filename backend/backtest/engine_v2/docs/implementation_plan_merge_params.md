# Merge amplitude_levels.json + coins_extra.json → coins.json

Flatten all config into a single `coins.json` where each coin has levels embedded inline.

## Proposed Changes

### Phase 1 — Generate merged `coins.json`

#### [NEW] [coins.json](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/coins.json)

Python migration script: for each entry in [coins_extra.json](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/coins_extra.json), resolve its `amplitude_levels` template from [amplitude_levels.json](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/amplitude_levels.json) and embed as `"levels": [...]`. Remove `amplitude_levels` key.

```json
{
  "ETHUSDT": {
    "model": "weekly",
    "strategy": "eth",
    "cooling_period_hours": 20,
    "consolidation_threshold": 1.5,
    "weekly_lookback_days": 5,
    "levels": [
      {"key": "micro", "name": "微幅", "amplitude": 8.0, "confirm": 0.8, ...},
      {"key": "small", ...},
      ...
    ],
    "note": "...",
    "last_optimized": "2026-02-20",
    "active": true
  }
}
```

---

### Phase 2 — Update [load_levels()](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71) core function

#### [MODIFY] [_amplitude_strategy.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py)

- `_LEVELS_JSON` → `_COINS_JSON` (new file path)
- [load_levels(group)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71) → [load_levels(symbol)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71): reads `coins.json[symbol]["levels"]`
- Keep backward compat: if [symbol](file:///Users/tony/Documents/crypto/duo/backend/data/postgres.py#215-235) is a template name ("eth"/"sol"/"btc"), look in `_templates` subsection

---

### Phase 3 — Update [coin_config.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/coin_config.py)

#### [MODIFY] [coin_config.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/coin_config.py)

- [_load_extra_coins()](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/coin_config.py#93-122) → reads from `coins.json` instead of [coins_extra.json](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/coins_extra.json)
- [resolve_strategy()](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/coin_config.py#144-165) → [load_levels(symbol)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71) instead of [load_levels(group)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71)
- CLI commands (`add`, `remove`, [set](file:///Users/tony/Documents/crypto/duo/backend/backtest/tests/test_core.py#167-170)) → operate on `coins.json`

---

### Phase 4 — Update [level_optimizer.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/level_optimizer.py)

#### [MODIFY] [level_optimizer.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/level_optimizer.py)

Merge [_save_levels()](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/level_optimizer.py#521-547) + [_save_env_params()](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/level_optimizer.py#559-588) into single `_save_config()`:
- Writes both levels and env params to `coins.json[symbol]`
- [load_levels(cfg.amplitude_levels or cfg.strategy)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71) → [load_levels(symbol)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71)

---

### Phase 5 — Update remaining callers

| File | Change |
|------|--------|
| [strategies.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/strategies.py) | [load_levels("btc")](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71) → keep as template lookup |
| [hourly_backtest.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/hourly_backtest.py) | [load_levels(levels_group)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71) → [load_levels(symbol)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71) |
| [bulk_scan.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/bulk_scan.py) | [load_levels("eth")](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71) → [load_levels(symbol)](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/_amplitude_strategy.py#46-71) |
| [walk_forward.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/walk_forward.py) | String references only |
| [bulk_walk_forward.py](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/bulk_walk_forward.py) | String references only |

---

### Phase 6 — Cleanup

- Keep [amplitude_levels.json](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/amplitude_levels.json) as backup (rename to `amplitude_levels.json.bak`)
- Keep [coins_extra.json](file:///Users/tony/Documents/crypto/duo/backend/backtest/engine_v2/coins_extra.json) as backup (rename to `coins_extra.json.bak`)

## Verification Plan

### Automated Tests
```bash
# Import test
python -c "from backend.backtest.engine_v2.coin_config import get_config, resolve_strategy; s = resolve_strategy(get_config('ETHUSDT')); print(f'levels={len(s.levels)}')"

# Quick backtest
python -m backend.backtest.engine_v2.weekly_backtest ETHUSDT --start 2025-06-01 2>&1 | head -20

# Level optimizer
python -m backend.backtest.engine_v2.level_optimizer -s ETHUSDT --params tp,sl --trials 5 --start 2025-06-01
```
