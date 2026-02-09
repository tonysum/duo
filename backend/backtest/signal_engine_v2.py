// OBSOLETE: This file is replaced by surge_short_engine.py. All logic migrated.
        self,
        config: SignalEngineV2Config,
        verbose: bool = True,
    ):
        self.config = config
        self.verbose = verbose
        self.console = Console()

        # Database
        self._db = get_postgres_db()
        self._db.connect()

        # Risk filters
        self.risk_filters: Optional[RiskFilters] = None
        if config.enable_risk_filters:
            rf_config = config.risk_filter_config or RiskFilterConfig()
            self.risk_filters = RiskFilters(conn=self._db.conn, config=rf_config)

        # Scanner
        self.scanner = SurgeScanner(
            threshold=config.surge_threshold,
            max_multiple=config.surge_max_multiple,
        )

        # State
        self._capital = config.initial_capital
        self._positions: dict[str, PositionStateV2] = {}
        self._trades: list[TradeRecordV2] = []
        self._equity_curve: list[tuple[datetime, Decimal]] = []
        self._entries_today: int = 0
        self._current_date: Optional[datetime] = None
        self._filtered_signals: list[dict] = []
        self._daily_capital: list[tuple[str, Decimal]] = []
        self._pending_virtual_compensations: int = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(self) -> SignalEngineMetrics:
        """Run the V2 signal-driven backtest."""
        start = self.config.start_date or datetime(2025, 11, 1, tzinfo=timezone.utc)
        end = self.config.end_date or datetime(2026, 1, 20, tzinfo=timezone.utc)

        if self.verbose:
            self.console.print("\n[bold cyan]Signal Engine V2 Backtest[/bold cyan]")
            self.console.print(f"Period: {format_date(start)} to {format_date(end)}")
            self.console.print(f"Initial capital: ${self.config.initial_capital:,.2f}")
            self.console.print(f"Leverage: {self.config.leverage}x")
            self.console.print(f"Position size: {self.config.position_size_pct:.1%}")
            self.console.print(f"Max positions: {self.config.max_positions}")
            self.console.print(f"TP: {self.config.strong_tp_pct}/{self.config.medium_tp_pct}/{self.config.weak_tp_pct}%")
            self.console.print(f"SL: {self.config.stop_loss_pct}%")
            self.console.print(f"12h early stop: {'ON' if self.config.enable_12h_early_stop else 'OFF'}")
            self.console.print()

        current_day = start.replace(hour=0, minute=0, second=0, microsecond=0)
        total_days = (end - start).days + 1

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=self.console,
            disable=not self.verbose,
        ) as progress:
            task = progress.add_task("Processing days...", total=total_days)
            while current_day <= end:
                self._process_day(current_day, progress, task)
                current_day += timedelta(days=1)
                progress.advance(task)

        # Close remaining
        self._close_all_positions(end, "backtest_end")
        return self._calculate_metrics()

    # ------------------------------------------------------------------
    # Day Processing
    # ------------------------------------------------------------------

    def _process_day(self, day: datetime, progress: Progress, task) -> None:
        if self._current_date is None or day.date() != self._current_date.date():
            self._current_date = day
            self._entries_today = 0
            # Record daily capital
            self._daily_capital.append((day.strftime("%Y-%m-%d"), self._capital))

        # Capital protection
        if self._capital < self.config.initial_capital * Decimal(str(self.config.min_capital_ratio)):
            progress.update(task, description=f"Day {day.strftime('%Y-%m-%d')}: capital exhausted")
            return

        date_str = day.strftime("%Y-%m-%d")
        scan_result = self.scanner.scan_date(date_str)
        signals = scan_result.signals

        progress.update(
            task,
            description=f"Day {date_str}: {len(signals)} signals, {len(self._positions)} pos",
        )

        for hour in range(24):
            current_time = day.replace(hour=hour, tzinfo=timezone.utc)

            # 1. Check existing positions
            self._check_positions(current_time)

            # 2. Try entries
            for sig in signals:
                if sig.signal_date.hour == hour:
                    self._try_entry(sig, current_time)

            # 3. Equity snapshot
            equity = self._calculate_equity(current_time)
            self._equity_curve.append((current_time, equity))

    # ------------------------------------------------------------------
    # Entry Logic
    # ------------------------------------------------------------------

    def _try_entry(self, signal: ScannerSignal, current_time: datetime) -> None:
        symbol = signal.symbol

        if symbol in self._positions:
            return
        if len(self._positions) >= self.config.max_positions:
            return
        if self._entries_today >= self.config.max_entries_per_day:
            return

        signal_price = Decimal(str(signal.price))

        # Get entry price — try 5-min first, fallback to 1h
        entry_price = self._get_price_5m(symbol, current_time)
        if entry_price is None:
            entry_price = self._get_price(symbol, current_time)
        if entry_price is None:
            entry_price = signal_price

        # Entry gain filter (quick check before heavier DB filters)
        if signal_price > 0:
            entry_gain_pct = float((entry_price - signal_price) / signal_price * 100)
        else:
            entry_gain_pct = 0.0

        # Risk filters
        if self.risk_filters:
            result = self.risk_filters.check_all(
                symbol=symbol,
                entry_datetime=current_time,
                entry_price=entry_price,
                signal_price=signal_price,
            )
            if not result.should_trade:
                self._filtered_signals.append({
                    "symbol": symbol,
                    "time": current_time,
                    "reason": result.reason,
                    "metrics": result.metrics,
                })
                return

        # Position sizing
        margin = self._capital * self.config.position_size_pct
        # Check max position value ratio
        max_value = self._capital * Decimal(str(self.config.max_position_value_ratio))
        if margin > max_value:
            margin = max_value
        if margin > self._capital:
            return

        size = margin * self.config.leverage / entry_price
        self._capital -= margin

        position = PositionStateV2(
            symbol=symbol,
            side=PositionSide.SHORT,
            entry_price=entry_price,
            entry_time=current_time,
            size=size,
            margin=margin,
            leverage=self.config.leverage,
            signal=signal,
            signal_price=signal_price,
            signal_time=signal.signal_date,
            tp_pct=self.config.strong_tp_pct,
            max_price=entry_price,
            min_price=entry_price,
        )

        self._positions[symbol] = position
        self._entries_today += 1

        if self.verbose:
            self.console.print(
                f"  [green]ENTRY[/green] {symbol} @ {entry_price:.6f} "
                f"(surge: {signal.surge_ratio:.1f}x, "
                f"gain: {entry_gain_pct:+.2f}%)"
            )

    # ------------------------------------------------------------------
    # Position Monitoring
    # ------------------------------------------------------------------

    def _check_positions(self, current_time: datetime) -> None:
        to_close: list[tuple[str, Decimal, str]] = []

        for symbol, pos in list(self._positions.items()):
            # Get current price
            current_price = self._get_price(symbol, current_time)
            if current_price is None:
                continue

            # Update price tracking
            if current_price > pos.max_price:
                pos.max_price = current_price
            if current_price < pos.min_price:
                pos.min_price = current_price

            hold_hours = (current_time - pos.entry_time).total_seconds() / 3600

            # ── Observing-mode state machine ──
            if pos.status == PositionStatus.OBSERVING:
                self._handle_observing(pos, current_price, current_time, hold_hours, to_close)
                continue

            # ── 24h weak-exit check (enter observing) ──
            if (
                self.config.enable_weak_24h_exit
                and pos.status == PositionStatus.NORMAL
                and 24 <= hold_hours < 25
            ):
                return_24h = (current_price - pos.entry_price) / pos.entry_price
                if return_24h < Decimal(str(self.config.weak_24h_threshold)):
                    pos.status = PositionStatus.OBSERVING
                    pos.observing_since = current_time
                    pos.observing_entry_price = pos.entry_price
                    pos.weak_24h_pnl = (
                        (current_price - pos.entry_price)
                        / pos.entry_price
                        * self.config.leverage
                        * pos.margin
                    )
                    # Return capital but keep the slot
                    if not pos.capital_already_returned:
                        self._capital += pos.margin
                        pos.capital_already_returned = True
                    if self.verbose:
                        self.console.print(
                            f"  [yellow]OBSERVE[/yellow] {symbol} "
                            f"24h return {float(return_24h)*100:.2f}%"
                        )
                    continue

            # ── Max hold time ──
            if hold_hours >= self.config.max_hold_hours:
                to_close.append((symbol, current_price, "max_hold_time"))
                continue

            # ── Stop loss ──
            sl_price = pos.stop_loss_price(self.config.stop_loss_pct)
            if current_price >= sl_price:
                to_close.append((symbol, sl_price, "stop_loss"))
                continue

            # ── 2h early stop ──
            if (
                self.config.enable_2h_early_stop
                and not pos.checked_2h_early_stop
                and hold_hours >= 2.0
            ):
                pos.checked_2h_early_stop = True
                price_5m = self._get_price_5m(symbol, pos.entry_time + timedelta(hours=2))
                if price_5m is not None:
                    change = (price_5m - pos.entry_price) / pos.entry_price
                    if change > Decimal(str(self.config.early_stop_2h_threshold)):
                        to_close.append((symbol, price_5m, "early_stop_loss"))
                        continue

            # ── 12h early stop ──
            if (
                self.config.enable_12h_early_stop
                and not pos.checked_12h_early_stop
                and hold_hours >= 12.0
            ):
                pos.checked_12h_early_stop = True
                price_5m = self._get_price_5m(symbol, pos.entry_time + timedelta(hours=12))
                if price_5m is not None:
                    change = (price_5m - pos.entry_price) / pos.entry_price
                    if change > Decimal(str(self.config.early_stop_12h_threshold)):
                        to_close.append((symbol, price_5m, "early_stop_loss_12h"))
                        continue

            # ── Dynamic TP update ──
            self._update_dynamic_tp_v2(pos, current_time, hold_hours)

            # ── Take profit ──
            tp_price = pos.take_profit_price()
            if current_price <= tp_price:
                to_close.append((symbol, tp_price, "take_profit"))
                continue

            # ── 24h max-gain exit ──
            if (
                self.config.enable_max_gain_24h_exit
                and 24 <= hold_hours < 25
                and pos.status == PositionStatus.NORMAL
            ):
                gain = (current_price - pos.entry_price) / pos.entry_price
                if gain > Decimal(str(self.config.max_gain_24h_threshold)):
                    to_close.append((symbol, current_price, "max_gain_24h_exit"))
                    continue

        # Close positions
        for symbol, exit_price, reason in to_close:
            if symbol in self._positions:
                self._close_position(symbol, exit_price, current_time, reason)

    def _handle_observing(
        self,
        pos: PositionStateV2,
        current_price: Decimal,
        current_time: datetime,
        total_hold_hours: float,
        to_close: list,
    ) -> None:
        """Handle a position in observing state."""
        if pos.observing_entry_price is None:
            pos.observing_entry_price = pos.entry_price

        price_change = (current_price - pos.observing_entry_price) / pos.observing_entry_price
        lev_return = price_change * self.config.leverage

        # Total hold timeout
        if total_hold_hours >= self.config.max_hold_hours:
            to_close.append((pos.symbol, current_price, "observing_timeout"))
            return

        # Path A: drops -18% → virtual tracking
        if lev_return <= Decimal("-0.18"):
            pos.status = PositionStatus.VIRTUAL_TRACKING
            pos.is_virtual_tracking = True
            pos.virtual_entry_price = current_price
            self._pending_virtual_compensations += 1
            if self.verbose:
                self.console.print(
                    f"  [magenta]VIRTUAL[/magenta] {pos.symbol} "
                    f"obs drop {float(lev_return)*100:.1f}%"
                )
            return

        # Path B: gains +11% → take profit
        if lev_return >= Decimal("0.11"):
            to_close.append((pos.symbol, current_price, "observing_take_profit"))
            return

        # Otherwise: keep observing
        if pos.observing_since:
            obs_hours = (current_time - pos.observing_since).total_seconds() / 3600
            if obs_hours >= self.config.max_hold_hours:
                to_close.append((pos.symbol, current_price, "observing_timeout"))

    # ------------------------------------------------------------------
    # Dynamic TP (V2 — uses 5-min data)
    # ------------------------------------------------------------------

    def _update_dynamic_tp_v2(
        self,
        pos: PositionStateV2,
        current_time: datetime,
        hold_hours: float,
    ) -> None:
        """Update dynamic take-profit based on 5-min price action.

        Stage 1 (2h): If < 60% of 5m candles dropped > 5.5% → medium (21%)
        Stage 2 (12h): If < 60% of 5m candles dropped > 7.5% → weak (10%)
        """
        # 0–2h: always strong
        if hold_hours < 2.0:
            return

        # 2h evaluation (run once)
        if not pos.evaluated_2h and hold_hours >= 2.0:
            pos.evaluated_2h = True
            pct_drop = self._calc_5m_drop_ratio(
                pos.symbol,
                pos.entry_time,
                pos.entry_time + timedelta(hours=2),
                pos.entry_price,
                self.config.strength_eval_2h_growth,
            )
            if pct_drop is not None and pct_drop >= self.config.strength_eval_2h_ratio:
                pos.strength = CoinStrength.STRONG
                pos.tp_pct = self.config.strong_tp_pct
            else:
                pos.strength = CoinStrength.MEDIUM
                pos.tp_pct = self.config.medium_tp_pct

        # 12h evaluation (run once)
        if not pos.evaluated_12h and hold_hours >= 12.0:
            pos.evaluated_12h = True
            pct_drop = self._calc_5m_drop_ratio(
                pos.symbol,
                pos.entry_time,
                pos.entry_time + timedelta(hours=12),
                pos.entry_price,
                self.config.strength_eval_12h_growth,
            )
            if pct_drop is not None and pct_drop >= self.config.strength_eval_12h_ratio:
                pos.strength = CoinStrength.STRONG
                pos.tp_pct = self.config.strong_tp_pct
            else:
                pos.strength = CoinStrength.WEAK
                pos.tp_pct = self.config.weak_tp_pct

    def _calc_5m_drop_ratio(
        self,
        symbol: str,
        start: datetime,
        end: datetime,
        entry_price: Decimal,
        threshold: float,
    ) -> Optional[float]:
        """Compute fraction of 5m candles whose close dropped > threshold from entry."""
        try:
            table = f"K5m{symbol.upper()}"
            start_ts = int(start.timestamp() * 1000)
            end_ts = int(end.timestamp() * 1000)

            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT close FROM "{table}" '
                    f"WHERE open_time >= %s AND open_time < %s ORDER BY open_time",
                    [start_ts, end_ts],
                )
                rows = cur.fetchall()

            if not rows or len(rows) < 2:
                return None

            ep = float(entry_price)
            drops = sum(1 for (c,) in rows if (float(c) - ep) / ep < -threshold)
            return drops / len(rows)
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Position Close
    # ------------------------------------------------------------------

    def _close_position(
        self,
        symbol: str,
        exit_price: Decimal,
        exit_time: datetime,
        reason: str,
    ) -> None:
        pos = self._positions.pop(symbol, None)
        if pos is None:
            return

        # PnL for SHORT
        pnl = (pos.entry_price - exit_price) * pos.size
        pnl_pct = (pos.entry_price - exit_price) / pos.entry_price * 100

        # Commission
        commission = (pos.entry_price + exit_price) * pos.size * self.config.commission_rate
        pnl -= commission

        # Return margin + PnL (unless capital was returned in observing)
        if not pos.capital_already_returned:
            self._capital += pos.margin + pnl
        else:
            # Observing: capital already returned, only add the PnL delta
            self._capital += pnl

        hold_hours = (exit_time - pos.entry_time).total_seconds() / 3600

        trade = TradeRecordV2(
            symbol=symbol,
            side="short",
            signal_time=pos.signal_time,
            signal_price=pos.signal_price,
            entry_time=pos.entry_time,
            exit_time=exit_time,
            entry_price=pos.entry_price,
            exit_price=exit_price,
            size=pos.size,
            pnl=pnl,
            pnl_pct=pnl_pct,
            exit_reason=reason,
            hold_hours=hold_hours,
            signal_surge_ratio=pos.signal.surge_ratio,
            coin_strength=pos.strength.value,
            status_at_exit=pos.status.value,
            tp_pct_used=pos.tp_pct,
            intraday_buy_ratio=pos.intraday_buy_ratio,
            intraday_sell_ratio=pos.intraday_sell_ratio,
            buy_acceleration=pos.buy_acceleration,
            entry_premium=pos.entry_premium,
        )
        self._trades.append(trade)

        if self.verbose:
            color = "green" if pnl > 0 else "red"
            self.console.print(
                f"  [{color}]EXIT[/{color}] {symbol} @ {exit_price:.6f} "
                f"PnL: ${pnl:+.2f} ({pnl_pct:+.2f}%) [{reason}] "
                f"[{pos.strength.value}]"
            )

    def _close_all_positions(self, exit_time: datetime, reason: str) -> None:
        for symbol in list(self._positions.keys()):
            price = self._get_price_5m(symbol, exit_time)
            if price is None:
                price = self._get_price(symbol, exit_time)
            if price is None:
                price = self._positions[symbol].entry_price
            self._close_position(symbol, price, exit_time, reason)

    # ------------------------------------------------------------------
    # Price Helpers
    # ------------------------------------------------------------------

    def _get_price(self, symbol: str, dt: datetime) -> Optional[Decimal]:
        try:
            table = f"K1h{symbol.upper()}"
            ts = int(dt.timestamp() * 1000)
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT close FROM "{table}" '
                    f"WHERE open_time <= %s ORDER BY open_time DESC LIMIT 1",
                    [ts],
                )
                row = cur.fetchone()
                return Decimal(str(row[0])) if row else None
        except Exception:
            return None

    def _get_price_5m(self, symbol: str, dt: datetime) -> Optional[Decimal]:
        try:
            table = f"K5m{symbol.upper()}"
            ts = int(dt.timestamp() * 1000)
            with self._db.conn.cursor() as cur:
                cur.execute(
                    f'SELECT close FROM "{table}" '
                    f"WHERE open_time <= %s ORDER BY open_time DESC LIMIT 1",
                    [ts],
                )
                row = cur.fetchone()
                return Decimal(str(row[0])) if row else None
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Equity
    # ------------------------------------------------------------------

    def _calculate_equity(self, current_time: datetime) -> Decimal:
        equity = self._capital
        for pos in self._positions.values():
            price = self._get_price(pos.symbol, current_time)
            if price:
                unrealized = (pos.entry_price - price) * pos.size
                equity += pos.margin + unrealized
            else:
                equity += pos.margin
        return equity

    # ------------------------------------------------------------------
    # Metrics
    # ------------------------------------------------------------------

    def _calculate_metrics(self) -> SignalEngineMetrics:
        start = self.config.start_date or datetime.now(timezone.utc)
        end = self.config.end_date or datetime.now(timezone.utc)

        final_equity = self._capital
        for pos in self._positions.values():
            final_equity += pos.margin

        if not self._trades:
            return SignalEngineMetrics(
                total_trades=0, winning_trades=0, losing_trades=0,
                win_rate=0.0, total_pnl=Decimal("0"), total_return=0.0,
                max_drawdown=0.0, profit_factor=0.0,
                avg_trade_pnl=Decimal("0"), avg_win=Decimal("0"),
                avg_loss=Decimal("0"), best_trade=Decimal("0"),
                worst_trade=Decimal("0"), avg_hold_hours=0.0,
                initial_capital=self.config.initial_capital,
                final_capital=final_equity,
                start_date=start, end_date=end,
            )

        winners = [t for t in self._trades if t.pnl > 0]
        losers = [t for t in self._trades if t.pnl <= 0]
        total_pnl = sum((t.pnl for t in self._trades), Decimal("0"))
        gross_profit = sum((t.pnl for t in winners), Decimal("0"))
        gross_loss = abs(sum((t.pnl for t in losers), Decimal("0")))

        # Max drawdown
        max_dd = Decimal("0")
        peak = self.config.initial_capital
        for _, equity in self._equity_curve:
            if equity > peak:
                peak = equity
            dd = (peak - equity) / peak if peak > 0 else Decimal("0")
            if dd > max_dd:
                max_dd = dd

        return SignalEngineMetrics(
            total_trades=len(self._trades),
            winning_trades=len(winners),
            losing_trades=len(losers),
            win_rate=len(winners) / len(self._trades) * 100,
            total_pnl=total_pnl,
            total_return=float(total_pnl / self.config.initial_capital * 100),
            max_drawdown=float(max_dd * 100),
            profit_factor=float(gross_profit / gross_loss) if gross_loss > 0 else 999.0,
            avg_trade_pnl=total_pnl / len(self._trades),
            avg_win=gross_profit / len(winners) if winners else Decimal("0"),
            avg_loss=sum((t.pnl for t in losers), Decimal("0")) / len(losers) if losers else Decimal("0"),
            best_trade=max(t.pnl for t in self._trades),
            worst_trade=min(t.pnl for t in self._trades),
            avg_hold_hours=sum(t.hold_hours for t in self._trades) / len(self._trades),
            initial_capital=self.config.initial_capital,
            final_capital=final_equity,
            start_date=start,
            end_date=end,
        )

    # ------------------------------------------------------------------
    # Display & Reports
    # ------------------------------------------------------------------

    def print_summary(self) -> None:
        """Print backtest summary to console."""
        metrics = self._calculate_metrics()

        self.console.print("\n" + "=" * 60)
        self.console.print("[bold cyan]BACKTEST SUMMARY (V2)[/bold cyan]")
        self.console.print("=" * 60)

        self.console.print(f"\n[bold]Performance[/bold]")
        self.console.print(f"  Initial Capital: ${self.config.initial_capital:,.2f}")
        self.console.print(f"  Final Capital:   ${metrics.final_capital:,.2f}")
        color = "green" if metrics.total_pnl > 0 else "red"
        self.console.print(f"  Total PnL:       [{color}]${metrics.total_pnl:+,.2f}[/{color}]")
        self.console.print(f"  Total Return:    [{color}]{metrics.total_return:+.2f}%[/{color}]")
        self.console.print(f"  Max Drawdown:    [red]{metrics.max_drawdown:.2f}%[/red]")

        self.console.print(f"\n[bold]Trade Statistics[/bold]")
        self.console.print(f"  Total Trades:    {metrics.total_trades}")
        self.console.print(f"  Win Rate:        {metrics.win_rate:.1f}%")
        self.console.print(f"  Profit Factor:   {metrics.profit_factor:.2f}")
        self.console.print(f"  Avg Trade PnL:   ${metrics.avg_trade_pnl:+.2f}")
        self.console.print(f"  Avg Win:         ${metrics.avg_win:+.2f}")
        self.console.print(f"  Avg Loss:        ${metrics.avg_loss:+.2f}")
        self.console.print(f"  Avg Hold Time:   {metrics.avg_hold_hours:.1f}h")

        # Exit reasons
        if self._trades:
            self.console.print(f"\n[bold]Exit Reasons[/bold]")
            reasons: dict[str, int] = {}
            for t in self._trades:
                reasons[t.exit_reason] = reasons.get(t.exit_reason, 0) + 1
            for reason, count in sorted(reasons.items(), key=lambda x: -x[1]):
                pct = count / len(self._trades) * 100
                self.console.print(f"  {reason}: {count} ({pct:.1f}%)")

        # Strength breakdown
        if self._trades:
            self.console.print(f"\n[bold]Coin Strength at Exit[/bold]")
            for s in ("strong", "medium", "weak"):
                st = [t for t in self._trades if t.coin_strength == s]
                if st:
                    wins = len([t for t in st if t.pnl > 0])
                    wr = wins / len(st) * 100
                    self.console.print(f"  {s}: {len(st)} trades, {wr:.1f}% win rate")

        # Filtered signals
        if self._filtered_signals:
            self.console.print(f"\n[bold]Filtered Signals[/bold]: {len(self._filtered_signals)} blocked")
            rc: dict[str, int] = {}
            for sig in self._filtered_signals:
                r = sig["reason"].split("(")[0].strip()
                rc[r] = rc.get(r, 0) + 1
            for r, c in sorted(rc.items(), key=lambda x: -x[1])[:5]:
                self.console.print(f"  {r}: {c}")

        self.console.print("\n" + "=" * 60)

    def generate_report(self, output_dir: Optional[Path] = None) -> Path:
        """Generate detailed CSV report."""
        if output_dir is None:
            output_dir = Path(__file__).resolve().parent.parent.parent / "reports"
            output_dir.mkdir(parents=True, exist_ok=True)

        metrics = self._calculate_metrics()

        trade_details: list[TradeDetail] = []
        cumulative_balance = self.config.initial_capital

        for i, t in enumerate(self._trades, 1):
            cumulative_balance += t.pnl
            entry_rise_pct = 0.0
            if t.signal_price and t.signal_price > 0:
                entry_rise_pct = float(
                    (t.entry_price - t.signal_price) / t.signal_price * 100
                )

            detail = TradeDetail(
                sequence=i,
                symbol=t.symbol,
                side=t.side,
                signal_time=t.signal_time,
                signal_price=t.signal_price,
                surge_ratio=t.signal_surge_ratio,
                entry_date=t.entry_time.strftime("%Y-%m-%d %H:%M"),
                entry_time=t.entry_time,
                entry_price=t.entry_price,
                entry_rise_pct=entry_rise_pct,
                leverage=self.config.leverage,
                position_size=t.size,
                position_value=t.size * t.entry_price,
                exit_date=t.exit_time.strftime("%Y-%m-%d %H:%M") if t.exit_time else None,
                exit_time=t.exit_time,
                exit_price=t.exit_price,
                exit_reason=t.exit_reason,
                pnl=t.pnl,
                pnl_pct=float(t.pnl_pct) if t.pnl_pct else 0.0,
                cumulative_balance=cumulative_balance,
                strength_2h=t.coin_strength,
                strength_12h=t.coin_strength,
                tp_pct_used=t.tp_pct_used,
                hold_hours=t.hold_hours,
            )
            trade_details.append(detail)

        high_tp = len([t for t in self._trades if t.exit_reason == "take_profit" and float(t.pnl_pct) > 10])
        normal_tp = len([t for t in self._trades if t.exit_reason == "take_profit" and float(t.pnl_pct) <= 10])
        sl = len([t for t in self._trades if t.exit_reason == "stop_loss"])
        mh = len([t for t in self._trades if t.exit_reason == "max_hold_time"])
        fc = len([t for t in self._trades if t.exit_reason in ("backtest_end", "force_close")])

        report_data = BacktestReportData(
            start_date=metrics.start_date,
            end_date=metrics.end_date,
            initial_capital=metrics.initial_capital,
            final_capital=metrics.final_capital,
            total_trades=metrics.total_trades,
            winning_trades=metrics.winning_trades,
            losing_trades=metrics.losing_trades,
            win_rate=metrics.win_rate,
            total_pnl=metrics.total_pnl,
            total_return_pct=metrics.total_return,
            max_drawdown_pct=metrics.max_drawdown,
            profit_factor=metrics.profit_factor,
            avg_trade_pnl=metrics.avg_trade_pnl,
            avg_win=metrics.avg_win,
            avg_loss=metrics.avg_loss,
            best_trade=metrics.best_trade,
            worst_trade=metrics.worst_trade,
            avg_hold_hours=metrics.avg_hold_hours,
            trades=trade_details,
            high_tp_count=high_tp,
            normal_tp_count=normal_tp,
            stop_loss_count=sl,
            max_hold_count=mh,
            force_close_count=fc,
        )

        reporter = BacktestReporter(report_data)
        return reporter.generate_full_report(output_dir)
