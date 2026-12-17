"""Platform-independent descriptive statistics for release evidence.

Values computed here enter decision digests, so they must be bit-identical on
every supported platform. Only IEEE arithmetic, the correctly rounded square
root, and ``math.fsum`` are used; no transcendental library function is.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

CONFIDENCE_LEVEL = 0.95

# Two-sided 95% Student-t critical values, t(0.975, df), rounded to three
# decimals. Degrees of freedom between entries interpolate linearly in 1 / df.
# The 1,000-case dataset bound keeps every lookup at or below df = 999; larger
# values use the last entry, which is within 0.002 of the normal limit.
_T_975: tuple[tuple[int, float], ...] = (
    (1, 12.706),
    (2, 4.303),
    (3, 3.182),
    (4, 2.776),
    (5, 2.571),
    (6, 2.447),
    (7, 2.365),
    (8, 2.306),
    (9, 2.262),
    (10, 2.228),
    (11, 2.201),
    (12, 2.179),
    (13, 2.160),
    (14, 2.145),
    (15, 2.131),
    (16, 2.120),
    (17, 2.110),
    (18, 2.101),
    (19, 2.093),
    (20, 2.086),
    (21, 2.080),
    (22, 2.074),
    (23, 2.069),
    (24, 2.064),
    (25, 2.060),
    (26, 2.056),
    (27, 2.052),
    (28, 2.048),
    (29, 2.045),
    (30, 2.042),
    (40, 2.021),
    (50, 2.009),
    (60, 2.000),
    (80, 1.990),
    (100, 1.984),
    (120, 1.980),
    (200, 1.972),
    (500, 1.965),
    (1000, 1.962),
)
_MAX_TABLE_DF = _T_975[-1][0]


def t_critical_975(degrees_of_freedom: int) -> float:
    """Return the tabulated or interpolated two-sided 95% t critical value."""
    if degrees_of_freedom < 1:
        raise ValueError("degrees of freedom must be positive")
    if degrees_of_freedom >= _MAX_TABLE_DF:
        return _T_975[-1][1]
    lower_df, lower_value = _T_975[0]
    for upper_df, upper_value in _T_975:
        if upper_df == degrees_of_freedom:
            return upper_value
        if upper_df > degrees_of_freedom:
            weight = (1 / lower_df - 1 / degrees_of_freedom) / (
                1 / lower_df - 1 / upper_df
            )
            return lower_value + (upper_value - lower_value) * weight
        lower_df, lower_value = upper_df, upper_value
    raise AssertionError("unreachable t table lookup")  # pragma: no cover


def paired_mean_interval(deltas: Sequence[float]) -> tuple[float, float] | None:
    """Return the approximate 95% Student-t interval for a mean of paired deltas.

    Returns ``None`` when fewer than two deltas exist, because one observation
    gives no estimate of variation.
    """
    count = len(deltas)
    if count < 2:
        return None
    mean = math.fsum(deltas) / count
    variance = math.fsum((delta - mean) * (delta - mean) for delta in deltas) / (
        count - 1
    )
    margin = t_critical_975(count - 1) * math.sqrt(variance) / math.sqrt(count)
    return (mean - margin, mean + margin)
