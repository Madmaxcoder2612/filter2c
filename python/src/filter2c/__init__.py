"""filter2c: design digital filters with SciPy and generate verified C code."""

__version__ = "0.2.0"

from .codegen import generate_header, runtime_header  # noqa: E402
from .design import (  # noqa: E402
    FilterDesign,
    butterworth_bandpass,
    butterworth_highpass,
    butterworth_lowpass,
    harmonic_series,
    multi_notch,
    notch,
)

__all__ = [
    "FilterDesign",
    "butterworth_bandpass",
    "butterworth_highpass",
    "butterworth_lowpass",
    "notch",
    "multi_notch",
    "harmonic_series",
    "generate_header",
    "runtime_header",
    "__version__",
]
