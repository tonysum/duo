// OBSOLETE: This file is replaced by surge_short_engine.py. All logic migrated.
        """Run the signal-driven backtest.
        
        Returns:
            BacktestMetrics with performance summary
        """
        start = self.config.start_date or datetime(2025, 11, 1, tzinfo=timezone.utc)
        end = self.config.end_date or datetime(2026, 1, 20, tzinfo=timezone.utc)
        
        if self.verbose:
            self.console.print(f"\n[bold cyan]Signal Engine Backtest[/bold cyan]")
            self.console.print(f"Period: {format_date(start)} to {format_date(end)}")
            self.console.print(f"Initial capital: ${self.config.initial_capital:,.2f}")
            self.console.print(f"Max positions: {self.config.max_positions}")
            self.console.print(f"Max entries/day: {self.config.max_entries_per_day}")
            self.console.print()
        
        # Iterate through each day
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
        
        # Close remaining positions at end
        self._close_all_positions(end, "backtest_end")
        
        # Calculate metrics
        return self._calculate_metrics()

    def _process_day(self, day: datetime, progress: Progress, task) -> None:
        """Process a single day: scan signals and manage positions."""
        
        # Reset daily entry counter
        if self._current_date is None or day.date() != self._current_date.date():
            self._current_date = day
            self._entries_today = 0
        
        # 1. Scan for new signals
        date_str = day.strftime("%Y-%m-%d")
        scan_result = self.scanner.scan_date(date_str)
        signals = scan_result.signals  # Extract list from ScanResult
        
        progress.update(task, description=f"Day {date_str}: {len(signals)} signals, {len(self._positions)} positions")
        
        # 2. Process each hour of the day
        for hour in range(24):
            current_time = day.replace(hour=hour, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)
            
            # 2a. Check existing positions for exit
            self._check_positions(current_time)
            
            # 2b. Check for new entries from signals
            for sig in signals:
                if sig.signal_date.hour == hour:
                    self._try_entry(sig, current_time)
            
            # 2c. Record equity
            equity = self._calculate_equity(current_time)
            self._equity_curve.append((current_time, equity))

    def _try_entry(self, signal: ScannerSignal, current_time: datetime) -> None:
        """Try to enter a position from a signal."""
        symbol = signal.symbol
        
        # Check if already have position in this symbol
        if symbol in self._positions:
            return
        
        # Check max positions
        if len(self._positions) >= self.config.max_positions:
            return
        
        # Check daily entry limit
        if self._entries_today >= self.config.max_entries_per_day:
            return
        
        # Get actual entry price from market data (not signal price)
        signal_price = Decimal(str(signal.price))
        entry_price = self._get_price(symbol, current_time)
        if entry_price is None:
            # Fallback to signal price if no market data
            entry_price = signal_price
        
        # Apply risk filters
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
        
        # Calculate position size (use current capital balance)
        margin = self._capital * self.config.position_size_pct
        size = margin * self.config.leverage / entry_price
        
        # Check sufficient capital
        if margin > self._capital:
            return
        
        # Open position
        self._capital -= margin
        
        position = PositionState(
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
                f"[green]ENTRY[/green] {symbol} @ {entry_price:.6f} "
                f"(surge: {signal.surge_ratio:.1f}x)"
            )

    def _check_positions(self, current_time: datetime) -> None:
        """Check all positions for exit conditions."""
        positions_to_close: list[tuple[str, Decimal, str]] = []
        
        for symbol, pos in self._positions.items():
            # Get current price
            current_price = self._get_price(symbol, current_time)
            if current_price is None:
                continue
            
            # Update price tracking
            if current_price > pos.max_price:
                pos.max_price = current_price
            if current_price < pos.min_price:
                pos.min_price = current_price
            
            # Check exit conditions
            hold_hours = (current_time - pos.entry_time).total_seconds() / 3600
            
            # 1. Max hold time
            if hold_hours >= self.config.max_hold_hours:
                positions_to_close.append((symbol, current_price, "max_hold_time"))
                continue
            
            # 2. Stop loss (price went UP for short)
            stop_price = pos.stop_loss_price(self.config.stop_loss_pct)
            if current_price >= stop_price:
                positions_to_close.append((symbol, stop_price, "stop_loss"))
                continue
            
            # 3. Update dynamic TP
            self._update_dynamic_tp(pos, current_time, hold_hours)
            
            # 4. Take profit (price went DOWN for short)
            tp_price = pos.take_profit_price()
            if current_price <= tp_price:
                positions_to_close.append((symbol, tp_price, "take_profit"))
                continue
        
        # Close positions
        for symbol, exit_price, reason in positions_to_close:
            self._close_position(symbol, exit_price, current_time, reason)

    def _update_dynamic_tp(self, pos: PositionState, current_time: datetime, hold_hours: float) -> None:
        """Update dynamic take-profit based on price action."""
        
        # 2h evaluation
        if hold_hours >= 2 and not pos.evaluated_2h:
            pos.evaluated_2h = True
            # Simplified: check if price dropped enough
            price_change = (pos.min_price - pos.entry_price) / pos.entry_price
            if price_change > Decimal("-0.015"):  # Price didn't drop much
                pos.strength = "medium"
                pos.tp_pct = self.config.medium_tp_pct
        
        # 12h evaluation
        if hold_hours >= 12 and not pos.evaluated_12h:
            pos.evaluated_12h = True
            current_price = self._get_price(pos.symbol, current_time)
            if current_price:
                price_change = (current_price - pos.entry_price) / pos.entry_price
                if price_change > Decimal("0.025"):  # Price went up > 2.5%
                    pos.strength = "weak"
                    pos.tp_pct = self.config.weak_tp_pct

    def _close_position(
        self, 
        symbol: str, 
        exit_price: Decimal, 
        exit_time: datetime,
        reason: str
    ) -> None:
        """Close a position and record the trade."""
        pos = self._positions.pop(symbol)
        
        # Calculate PnL for SHORT
        # PnL = (entry - exit) * size (positive when price dropped)
        pnl = (pos.entry_price - exit_price) * pos.size
        pnl_pct = (pos.entry_price - exit_price) / pos.entry_price * 100
        
        # Apply commission
        commission = (pos.entry_price + exit_price) * pos.size * self.config.commission_rate
        pnl -= commission
        
        # Return margin + PnL to capital
        self._capital += pos.margin + pnl
        
        hold_hours = (exit_time - pos.entry_time).total_seconds() / 3600
        
        trade = TradeRecord(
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
            coin_strength=pos.strength,
        )
        self._trades.append(trade)
        
        if self.verbose:
            color = "green" if pnl > 0 else "red"
            self.console.print(
                f"[{color}]EXIT[/{color}] {symbol} @ {exit_price:.6f} "
                f"PnL: ${pnl:+.2f} ({pnl_pct:+.2f}%) [{reason}]"
            )

    def _close_all_positions(self, exit_time: datetime, reason: str) -> None:
        """Close all remaining positions."""
        for symbol in list(self._positions.keys()):
            # Try 5m K-line first for more precise price
            price = self._get_price_5m(symbol, exit_time)
            if price is None:
                # Fallback to 1h K-line
                price = self._get_price(symbol, exit_time)
            if price is None:
                # Last resort: use entry price (should rarely happen)
                price = self._positions[symbol].entry_price
                if self.verbose:
                    self.console.print(f"[yellow]WARNING[/yellow] No price data for {symbol}, using entry price")
            self._close_position(symbol, price, exit_time, reason)

    def _get_price(self, symbol: str, dt: datetime) -> Optional[Decimal]:
        """Get price for a symbol at a specific time (1h K-line)."""
        try:
            # Table format: K{timeframe}{symbol} e.g. K1hBTCUSDT
            table_name = f"K1h{symbol.upper()}"
            ts = int(dt.timestamp() * 1000)
            
            with self._db.conn.cursor() as cur:
                cur.execute(f'''
                    SELECT close
                    FROM "{table_name}"
                    WHERE open_time <= %s
                    ORDER BY open_time DESC
                    LIMIT 1
                ''', [ts])
                
                row = cur.fetchone()
                if row:
                    return Decimal(str(row[0]))
            return None
        except Exception as e:
            if self.verbose:
                self.console.print(f"[dim]_get_price error {symbol}: {e}[/dim]")
            return None

    def _get_price_5m(self, symbol: str, dt: datetime) -> Optional[Decimal]:
        """Get price for a symbol at a specific time (5m K-line, more precise)."""
        try:
            # Table format: K{timeframe}{symbol} e.g. K5mBTCUSDT
            table_name = f"K5m{symbol.upper()}"
            ts = int(dt.timestamp() * 1000)
            
            with self._db.conn.cursor() as cur:
                cur.execute(f'''
                    SELECT close
                    FROM "{table_name}"
                    WHERE open_time <= %s
                    ORDER BY open_time DESC
                    LIMIT 1
                ''', [ts])
                
                row = cur.fetchone()
                if row:
                    return Decimal(str(row[0]))
            return None
        except Exception as e:
            if self.verbose:
                self.console.print(f"[dim]_get_price_5m error {symbol}: {e}[/dim]")
            return None

    def _calculate_equity(self, current_time: datetime) -> Decimal:
        """Calculate total equity (cash + unrealized PnL)."""
        equity = self._capital
        
        for symbol, pos in self._positions.items():
            price = self._get_price(symbol, current_time)
            if price:
                # Unrealized PnL for SHORT
                unrealized = (pos.entry_price - price) * pos.size
                equity += pos.margin + unrealized
            else:
                equity += pos.margin
        
        return equity

    def _calculate_metrics(self) -> SignalEngineMetrics:
        """Calculate performance metrics from trades."""
        start = self.config.start_date or datetime.now(timezone.utc)
        end = self.config.end_date or datetime.now(timezone.utc)
        
        # Calculate final equity (should be same as _capital after all positions closed)
        final_equity = self._capital
        # If somehow positions still open, add their margin back
        for pos in self._positions.values():
            final_equity += pos.margin
        
        if not self._trades:
            return SignalEngineMetrics(
                total_trades=0,
                winning_trades=0,
                losing_trades=0,
                win_rate=0.0,
                total_pnl=Decimal("0"),
                total_return=0.0,
                max_drawdown=0.0,
                profit_factor=0.0,
                avg_trade_pnl=Decimal("0"),
                avg_win=Decimal("0"),
                avg_loss=Decimal("0"),
                best_trade=Decimal("0"),
                worst_trade=Decimal("0"),
                avg_hold_hours=0.0,
                initial_capital=self.config.initial_capital,
                final_capital=final_equity,
                start_date=start,
                end_date=end,
            )
        
        winners = [t for t in self._trades if t.pnl > 0]
        losers = [t for t in self._trades if t.pnl <= 0]
        
        total_pnl = sum((t.pnl for t in self._trades), Decimal("0"))
        gross_profit = sum((t.pnl for t in winners), Decimal("0"))
        gross_loss = abs(sum((t.pnl for t in losers), Decimal("0")))
        
        # Calculate max drawdown from equity curve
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
            win_rate=len(winners) / len(self._trades) * 100 if self._trades else 0.0,
            total_pnl=total_pnl,
            total_return=float(total_pnl / self.config.initial_capital * 100),
            max_drawdown=float(max_dd * 100),
            profit_factor=float(gross_profit / gross_loss) if gross_loss > 0 else 999.0,
            avg_trade_pnl=total_pnl / len(self._trades) if self._trades else Decimal("0"),
            avg_win=sum((t.pnl for t in winners), Decimal("0")) / len(winners) if winners else Decimal("0"),
            avg_loss=sum((t.pnl for t in losers), Decimal("0")) / len(losers) if losers else Decimal("0"),
            best_trade=max((t.pnl for t in self._trades), default=Decimal("0")),
            worst_trade=min((t.pnl for t in self._trades), default=Decimal("0")),
            avg_hold_hours=sum(t.hold_hours for t in self._trades) / len(self._trades) if self._trades else 0.0,
            initial_capital=self.config.initial_capital,
            final_capital=final_equity,
            start_date=start,
            end_date=end,
        )

    def print_summary(self) -> None:
        """Print detailed summary of backtest results."""
        metrics = self._calculate_metrics()
        
        self.console.print("\n" + "=" * 60)
        self.console.print("[bold cyan]BACKTEST SUMMARY[/bold cyan]")
        self.console.print("=" * 60)
        
        # Performance
        self.console.print(f"\n[bold]Performance[/bold]")
        self.console.print(f"  Initial Capital: ${self.config.initial_capital:,.2f}")
        self.console.print(f"  Final Capital:   ${metrics.final_capital:,.2f}")
        color = "green" if metrics.total_pnl > 0 else "red"
        self.console.print(f"  Total PnL:       [{color}]${metrics.total_pnl:+,.2f}[/{color}]")
        self.console.print(f"  Total Return:    [{color}]{metrics.total_return:+.2f}%[/{color}]")
        self.console.print(f"  Max Drawdown:    [red]{metrics.max_drawdown:.2f}%[/red]")
        
        # Trade Statistics
        self.console.print(f"\n[bold]Trade Statistics[/bold]")
        self.console.print(f"  Total Trades:    {metrics.total_trades}")
        self.console.print(f"  Win Rate:        {metrics.win_rate:.1f}%")
        self.console.print(f"  Profit Factor:   {metrics.profit_factor:.2f}")
        self.console.print(f"  Avg Trade PnL:   ${metrics.avg_trade_pnl:+.2f}")
        self.console.print(f"  Avg Win:         ${metrics.avg_win:+.2f}")
        self.console.print(f"  Avg Loss:        ${metrics.avg_loss:+.2f}")
        self.console.print(f"  Avg Hold Time:   {metrics.avg_hold_hours:.1f}h")
        
        # Exit reasons breakdown
        if self._trades:
            self.console.print(f"\n[bold]Exit Reasons[/bold]")
            reasons: dict[str, int] = {}
            for t in self._trades:
                reasons[t.exit_reason] = reasons.get(t.exit_reason, 0) + 1
            for reason, count in sorted(reasons.items(), key=lambda x: -x[1]):
                pct = count / len(self._trades) * 100
                self.console.print(f"  {reason}: {count} ({pct:.1f}%)")
        
        # Coin strength breakdown
        if self._trades:
            self.console.print(f"\n[bold]Coin Strength at Exit[/bold]")
            strengths: dict[str, list[TradeRecord]] = {"strong": [], "medium": [], "weak": []}
            for t in self._trades:
                strengths[t.coin_strength].append(t)
            for strength, trades in strengths.items():
                if trades:
                    wins = len([t for t in trades if t.pnl > 0])
                    wr = wins / len(trades) * 100
                    self.console.print(f"  {strength}: {len(trades)} trades, {wr:.1f}% win rate")
        
        # Filtered signals
        if self._filtered_signals:
            self.console.print(f"\n[bold]Filtered Signals[/bold]: {len(self._filtered_signals)} blocked")
            reasons_count: dict[str, int] = {}
            for sig in self._filtered_signals:
                reason = sig["reason"].split("(")[0].strip()
                reasons_count[reason] = reasons_count.get(reason, 0) + 1
            for reason, count in sorted(reasons_count.items(), key=lambda x: -x[1])[:5]:
                self.console.print(f"  {reason}: {count}")
        
        self.console.print("\n" + "=" * 60)

    def generate_report(self, output_dir: Path | None = None) -> Path:
        """Generate detailed CSV report.
        
        Args:
            output_dir: Directory for CSV file. Defaults to PROJECT/reports/.
            
        Returns:
            Path to generated CSV file
        """
        if output_dir is None:
            output_dir = Path(__file__).resolve().parent.parent.parent / "reports"
            output_dir.mkdir(parents=True, exist_ok=True)
        metrics = self._calculate_metrics()
        
        # Convert trades to TradeDetail objects
        trade_details: list[TradeDetail] = []
        cumulative_balance = self.config.initial_capital
        
        for i, t in enumerate(self._trades, 1):
            # Calculate cumulative balance
            cumulative_balance += t.pnl
            
            # Calculate entry rise %
            entry_rise_pct = 0.0
            if t.signal_price and t.signal_price > 0:
                entry_rise_pct = float((t.entry_price - t.signal_price) / t.signal_price * 100)
            
            detail = TradeDetail(
                sequence=i,
                symbol=t.symbol,
                side=t.side,
                signal_time=t.signal_time,
                signal_price=t.signal_price,
                surge_ratio=t.signal_surge_ratio,
                entry_date=t.entry_time.strftime('%Y-%m-%d %H:%M'),  # Include time
                entry_time=t.entry_time,
                entry_price=t.entry_price,
                entry_rise_pct=entry_rise_pct,
                leverage=self.config.leverage,
                position_size=t.size,  # 持仓数量
                position_value=t.size * t.entry_price,  # 持仓金额
                exit_date=t.exit_time.strftime('%Y-%m-%d %H:%M') if t.exit_time else None,
                exit_time=t.exit_time,
                exit_price=t.exit_price,
                exit_reason=t.exit_reason,
                pnl=t.pnl,
                pnl_pct=float(t.pnl_pct) if t.pnl_pct else 0.0,
                cumulative_balance=cumulative_balance,
                strength_2h=t.coin_strength,  # Simplified
                strength_12h=t.coin_strength,  # Simplified
                tp_pct_used=None,  # TODO: Store in TradeRecord
                hold_hours=t.hold_hours,
            )
            trade_details.append(detail)
        
        # Count exit reasons
        high_tp_count = len([t for t in self._trades if t.exit_reason == 'take_profit' and float(t.pnl_pct) > 10])
        normal_tp_count = len([t for t in self._trades if t.exit_reason == 'take_profit' and float(t.pnl_pct) <= 10])
        stop_loss_count = len([t for t in self._trades if t.exit_reason == 'stop_loss'])
        max_hold_count = len([t for t in self._trades if t.exit_reason == 'max_hold_time'])
        force_close_count = len([t for t in self._trades if t.exit_reason in ('backtest_end', 'force_close')])
        
        # Create report data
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
            high_tp_count=high_tp_count,
            normal_tp_count=normal_tp_count,
            stop_loss_count=stop_loss_count,
            max_hold_count=max_hold_count,
            force_close_count=force_close_count,
        )
        
        # Generate report
        reporter = BacktestReporter(report_data)
        return reporter.generate_full_report(output_dir)
