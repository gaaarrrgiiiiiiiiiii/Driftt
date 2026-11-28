"""
Dual-source reconciliation.
When Yahoo and NSE disagree beyond tolerance, expose it — don't hide it.
This is a system-correctness decision, not UI decoration.

Design: ReconcileResult carries both prices so the caller (ingestion.py)
can persist them directly on the Event row (Bug 3 fix).
"""
from dataclasses import dataclass
from typing import Optional
from app.config import settings


@dataclass
class ReconcileResult:
    price: float
    conflict: bool
    yahoo_price: Optional[float] = None
    nse_price: Optional[float] = None
    divergence_pct: Optional[float] = None
    preferred_source: Optional[str] = None
    data_age_seconds: Optional[int] = None


def reconcile(
    yahoo_price: Optional[float],
    yahoo_age_s: Optional[int],
    nse_price: Optional[float],
    nse_age_s: Optional[int],
) -> ReconcileResult:
    """
    Returns a ReconcileResult with conflict=True and both prices populated
    when sources disagree beyond settings.conflict_threshold (default 0.5%).
    Falls back gracefully when NSE is unavailable.
    """
    if yahoo_price is None and nse_price is None:
        raise ValueError("Reconciliation requires a quote")
    yahoo_age = max(0, yahoo_age_s) if yahoo_age_s is not None else float("inf")
    nse_age = max(0, nse_age_s) if nse_age_s is not None else float("inf")
    prefer_nse = nse_price is not None and (yahoo_price is None or nse_age < yahoo_age)
    divergence = (
        abs(yahoo_price - nse_price) / max(yahoo_price, nse_price)
        if yahoo_price is not None and nse_price is not None else None
    )
    return ReconcileResult(
        price=nse_price if prefer_nse else yahoo_price,
        conflict=divergence is not None and divergence > settings.conflict_threshold,
        yahoo_price=yahoo_price,
        nse_price=nse_price,
        divergence_pct=round(divergence * 100, 3) if divergence is not None else None,
        preferred_source="nse" if prefer_nse else "yahoo",
        data_age_seconds=nse_age_s if prefer_nse else yahoo_age_s,
    )
