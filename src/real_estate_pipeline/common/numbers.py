"""Small number helpers shared by the analysis, insight and dashboard code."""

from typing import Any

import pandas as pd


def optional_float(value: Any) -> float | None:
    """`value` as a plain float, or None when it is missing (None, NaN, pandas NA or NaT)."""
    return None if value is None or pd.isna(value) else float(value)
