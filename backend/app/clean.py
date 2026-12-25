"""Takes out characters that no real message needs and the database or a PDF cannot hold.

Zero-width joiners stay: Malayalam needs them."""

import re

BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ufeff\ud800-\udfff]")


def clean(value):
    if isinstance(value, str):
        return BAD.sub("", value)
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    return [clean(v) for v in value] if isinstance(value, list) else value
