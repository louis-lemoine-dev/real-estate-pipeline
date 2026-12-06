"""Tests for src/real_estate_pipeline/common/numbers.py."""

import math

import numpy as np
import pandas as pd
import pytest

from real_estate_pipeline.common.numbers import optional_float


@pytest.mark.parametrize("missing", [None, float("nan"), np.nan, pd.NA, pd.NaT])
def test_missing_values_become_none(missing):
    assert optional_float(missing) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [(3, 3.0), (2.5, 2.5), (np.int64(7), 7.0), (np.float64(1.25), 1.25), (0, 0.0)],
)
def test_numbers_become_plain_floats(value, expected):
    result = optional_float(value)
    assert type(result) is float
    assert math.isclose(result, expected)
