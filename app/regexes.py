"""Centralized compiled regular expressions used across the application."""

import re

# ---------------------------------------------------------------------------
# User / Lead validation
# ---------------------------------------------------------------------------

MOBILE_NUMBER_PATTERN = r"^[6-9]\d{9}$"
MOBILE_NUMBER_RE = re.compile(MOBILE_NUMBER_PATTERN)

# ---------------------------------------------------------------------------
# Test / MCQ answer matching
# ---------------------------------------------------------------------------

MCQ_ANSWER_RE = re.compile(r"^\s*([A-Da-d])\.\s*(.+)$", re.DOTALL)
MCQ_LETTER_RE = re.compile(r"^\s*\(?([A-Da-d])\)?[.)]?\s*$")
