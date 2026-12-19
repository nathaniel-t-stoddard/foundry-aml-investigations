"""Business date for deadline calculations.

The synthetic data ends at the monitoring run of 2026-12-15. So that SAR deadlines read the same
whenever the demo is opened, "today" defaults to four days after that run; set BUSINESS_DATE to pin
another date, or CLOCK=system to use the real date.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from aml_investigations.utils.calendar import AS_OF
from app.core.config import get_settings

DEMO_TODAY = AS_OF.date() + timedelta(days=4)


def business_today() -> date:
    settings = get_settings()
    if settings.business_date is not None:
        return settings.business_date
    return datetime.now(UTC).date() if settings.clock == "system" else DEMO_TODAY
