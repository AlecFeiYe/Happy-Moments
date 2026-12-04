"""Display language shared by the journal and its PDF exports."""

import re

DEFAULT_FEELING_RANGES = (
    (3, "微微欢喜"),
    (6, "暖在心里"),
    (9, "由衷幸福"),
    (None, "格外珍贵"),
)


def feeling_label(score, ranges=DEFAULT_FEELING_RANGES):
    """Give a saved feeling a short label without displaying its stored value."""
    if isinstance(score, str) and not re.fullmatch(r"\+?[0-9]{1,19}", score):
        return ""
    try:
        value = int(score)
    except (ValueError, TypeError):
        return ""
    if value <= 0:
        return ""
    for ceiling, label in ranges:
        if ceiling is None or value <= ceiling:
            return label
