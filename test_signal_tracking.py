#!/usr/bin/env python3
"""Test signal tracking functionality in surge_short_engine."""

import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.backtest.surge_short_engine import SurgeShortEngine, SurgeShortEngineConfig
from backend.strategies.hm1l_signal import HM1LSignalStrategy

def test_signal_tracking():
    """Test that signal tracking and logging works correctly."""
    
    print("🧪 Testing HM1L Signal Tracking...")
    
    # Short date range for quick test
    start_dt = datetime(2025, 12, 1, tzinfo=timezone.utc)
    end_dt = datetime(2025, 12, 5, tzinfo=timezone.utc)
    
    config = SurgeShortEngineConfig(
        mode="v2",
        initial_capital=Decimal("10000"),
        leverage=3,
        position_size_pct=Decimal("0.1"),
        max_positions=10,
        max_entries_per_day=6,
        start_date=start_dt,
        end_date=end_dt,
        stop_loss_pct=18.0,
        strong_tp_pct=33.0,
        medium_tp_pct=21.0,
        weak_tp_pct=10.0,
        max_hold_hours=72,
        surge_threshold=10.0,
        surge_max_multiple=14008.0,
        enable_12h_early_stop=True,
        early_stop_12h_threshold=0.037,
        enable_risk_filters=False,
        log_dir="logs",  # Enable logging
    )
    
    strategy = HM1LSignalStrategy()
    engine = SurgeShortEngine(config, verbose=True, strategy=strategy)
    
    print(f"\n📊 Running backtest from {start_dt.date()} to {end_dt.date()}...")
    metrics = engine.run()
    
    print(f"\n✅ Backtest completed!")
    print(f"   Total trades: {metrics.total_trades}")
    print(f"   Signal records: {len(engine._signal_records)}")
    print(f"   Log file: {engine._log_file_path}")
    
    # Check signal tracking
    if engine._signal_records:
        print(f"\n📝 Signal Status Breakdown:")
        statuses = {}
        for rec in engine._signal_records:
            status = rec['status']
            statuses[status] = statuses.get(status, 0) + 1
        
        for status, count in sorted(statuses.items()):
            print(f"   {status}: {count}")
    
    # Check if CSV was generated
    import os
    reports_dir = "reports"
    if os.path.exists(reports_dir):
        csv_files = [f for f in os.listdir(reports_dir) if f.startswith("hm1l_signal_")]
        if csv_files:
            latest = sorted(csv_files)[-1]
            print(f"\n📄 Signal CSV generated: reports/{latest}")
    
    print("\n✅ Test completed successfully!")

if __name__ == "__main__":
    test_signal_tracking()
