"""SOL Amplitude Predictor — pure strategy logic (weekly model).

SOL uses the same weekly model as ETH (ETHAmplitudeStrategy),
but with SOL-specific amplitude level parameters:
  - Higher consolidation threshold (2.2% vs ETH's 1.5%) — SOL is more volatile
  - Different amplitude/confirm/target/leverage per level

No database access here — all data is passed in as plain Python lists/dicts.

NOTE: This is a local copy for engine_v2 self-containment.
      The canonical source is backend/strategies/sol_amplitude.py.
"""

from __future__ import annotations

from ._btc_amplitude import AmplitudeLevel
from ._eth_amplitude import ETHAmplitudeStrategy  # reuse — identical logic


# ---------------------------------------------------------------------------
# SOL amplitude level definitions
# (migrated from Sol_Amplitude_Backtest.py — optimised version)
# ---------------------------------------------------------------------------

SOL_AMPLITUDE_LEVELS: list[AmplitudeLevel] = [
    AmplitudeLevel(
        key="micro", name="微幅",
        amplitude=12.0, confirm=3.0, target=7.5, leverage=15, stop_loss_pct=5.0,
        invest_ratio=0.2,
        daily_amp_threshold=None, hourly_amp_threshold=None,
    ),
    AmplitudeLevel(
        key="small", name="小幅",
        amplitude=18.0, confirm=5.0, target=8.0, leverage=4, stop_loss_pct=12.0,
        invest_ratio=0.2,
        daily_amp_threshold=None, hourly_amp_threshold=None,
        hourly_count_threshold={"count": 3, "amp": 3.5},
    ),
    AmplitudeLevel(
        key="medium", name="中幅",
        amplitude=25.0, confirm=12.0, target=5.0, leverage=6, stop_loss_pct=10.0,
        invest_ratio=0.2,
        daily_amp_threshold=None, hourly_amp_threshold=7.0,
    ),
    AmplitudeLevel(
        key="large", name="大幅",
        amplitude=35.0, confirm=21.0, target=13.0, leverage=2, stop_loss_pct=15.0,
        invest_ratio=0.2,
        daily_amp_threshold=20.0, hourly_amp_threshold=None,
    ),
    AmplitudeLevel(
        key="huge", name="巨幅",
        amplitude=36.0, confirm=25.0, target=18.0, leverage=3, stop_loss_pct=25.0,
        invest_ratio=0.2,
        daily_amp_threshold=None, hourly_amp_threshold=None,
    ),
]

# SOL uses the same strategy logic as ETH — just different level parameters
# and a higher consolidation_threshold (2.2% default vs ETH's 1.5%).
SOLAmplitudeStrategy = ETHAmplitudeStrategy
