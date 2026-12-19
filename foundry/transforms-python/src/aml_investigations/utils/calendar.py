"""Monitoring calendar: transaction monitoring reviews activity in fixed 30-day periods.

The calendar is configuration, like a bank's monitoring schedule. Period 0 starts on
MONITORING_START; the last period is the one currently in the alert queue.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import polars as pl

MONITORING_START = datetime(2026, 6, 18, 6, 0, 0)
PERIOD_DAYS = 30
N_PERIODS = 6
AS_OF = MONITORING_START + timedelta(days=PERIOD_DAYS * N_PERIODS)
CURRENT_PERIOD = N_PERIODS - 1


def period_of(ts: pl.Expr) -> pl.Expr:
    return ((ts - pl.lit(MONITORING_START)).dt.total_seconds() // (86400 * PERIOD_DAYS)).cast(pl.Int32)


def period_start(period: int) -> date:
    return (MONITORING_START + timedelta(days=PERIOD_DAYS * period)).date()


def period_start_expr(period: pl.Expr) -> pl.Expr:
    return pl.lit(MONITORING_START.date()) + pl.duration(days=period * PERIOD_DAYS)


def period_start_ts_expr(period: pl.Expr) -> pl.Expr:
    """Start of a period as a timestamp (periods begin at the monitoring run time, 06:00)."""
    return pl.lit(MONITORING_START) + pl.duration(days=period * PERIOD_DAYS)
