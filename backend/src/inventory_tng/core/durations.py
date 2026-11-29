"""Units of time the app converts between: the one place each is
written, as frontend/src/shared/durations.ts is the frontend's."""

from typing import Final

# Milliseconds in a second: a request's duration is logged in ms, and the
# scan page reports LCP and INP in ms to histograms in seconds.
MS_PER_SECOND: Final = 1000
