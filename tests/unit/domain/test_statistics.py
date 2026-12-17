import math

from pytest import approx, mark, raises

from llm_eval_control_plane.domain.statistics import (
    paired_mean_interval,
    t_critical_975,
)


@mark.parametrize(
    ("degrees_of_freedom", "expected"),
    [(1, 12.706), (7, 2.365), (30, 2.042), (60, 2.0), (1000, 1.962)],
)
def test_t_table_returns_tabulated_values(
    degrees_of_freedom: int, expected: float
) -> None:
    assert t_critical_975(degrees_of_freedom) == expected


def test_t_table_interpolates_in_reciprocal_degrees_of_freedom() -> None:
    # Exact quantiles from scipy.stats.t.ppf(0.975, df).
    assert t_critical_975(39) == approx(2.022691, abs=5e-4)
    assert t_critical_975(150) == approx(1.975905, abs=5e-4)
    assert t_critical_975(999) == approx(1.962344, abs=5e-4)
    assert 2.042 > t_critical_975(35) > 2.021


def test_t_table_clamps_large_and_rejects_invalid_degrees_of_freedom() -> None:
    assert t_critical_975(5000) == 1.962
    with raises(ValueError, match="positive"):
        t_critical_975(0)


def test_paired_interval_needs_two_deltas() -> None:
    assert paired_mean_interval(()) is None
    assert paired_mean_interval((-1.0,)) is None


def test_paired_interval_matches_the_small_refusal_gate() -> None:
    interval = paired_mean_interval((-1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0))

    assert interval is not None
    margin = 2.365 * math.sqrt(0.125) / math.sqrt(8)
    assert interval == approx((-0.125 - margin, -0.125 + margin))
    assert interval[0] < 0 < interval[1]


def test_paired_interval_collapses_when_every_case_agrees() -> None:
    assert paired_mean_interval((0.25, 0.25, 0.25)) == (0.25, 0.25)


def test_paired_interval_does_not_depend_on_delta_order() -> None:
    deltas = (0.1, -0.7, 0.2, 0.0, 0.3, -0.2)

    assert paired_mean_interval(deltas) == paired_mean_interval(deltas[::-1])
