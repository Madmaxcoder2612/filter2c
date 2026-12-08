"""Filter design: a small, validated layer on top of SciPy.

A filter is stored as second-order sections (biquads), which stay numerically
well behaved at higher orders. A single high-order polynomial does not.
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
from scipy import signal

MAX_ORDER = 16
MIN_Q = 0.5
MAX_Q = 100.0
MAX_NOTCHES = 8


@dataclass(frozen=True)
class FilterDesign:
    """A designed filter.

    ``sos`` has one row per biquad section: ``[b0, b1, b2, a0, a1, a2]``,
    normalised so that ``a0 == 1``.

    ``cutoff_hz`` is the -3 dB frequency of a low-pass or high-pass filter, the
    lower -3 dB edge of a band-pass filter, or the centre frequency of a notch
    filter. ``high_hz`` is the upper edge of a band-pass filter. ``q`` is only
    set for a notch.
    """

    kind: str
    order: int
    fs_hz: float
    cutoff_hz: float
    sos: np.ndarray
    q: float | None = None
    high_hz: float | None = None
    notches_hz: tuple[float, ...] | None = None

    @property
    def sections(self) -> int:
        return int(self.sos.shape[0])

    @property
    def tones_hz(self) -> tuple[float, ...]:
        """The frequencies this filter is meant to remove (empty for low-pass, high-pass, band-pass)."""
        if self.notches_hz is not None:
            return tuple(self.notches_hz)
        if self.q is not None:
            return (self.cutoff_hz,)
        return ()

    def describe(self) -> str:
        if self.notches_hz is not None:
            listed = ", ".join(f"{f:g}" for f in self.notches_hz)
            return (
                f"{self.kind}, frequencies {listed} Hz, Q {self.q:g}, "
                f"sampling {self.fs_hz:g} Hz"
            )
        if self.q is not None:
            return (
                f"{self.kind}, frequency {self.cutoff_hz:g} Hz, Q {self.q:g}, "
                f"sampling {self.fs_hz:g} Hz"
            )
        if self.high_hz is not None:
            return (
                f"{self.kind}, order {self.order} per edge, passband "
                f"{self.cutoff_hz:g} to {self.high_hz:g} Hz, sampling {self.fs_hz:g} Hz"
            )
        return (
            f"{self.kind}, order {self.order}, cutoff {self.cutoff_hz:g} Hz, "
            f"sampling {self.fs_hz:g} Hz"
        )


PRECISIONS = ("float", "double")


def check_precision(precision: str) -> str:
    """Return ``precision`` if it is "float" or "double", else raise ValueError."""
    if precision not in PRECISIONS:
        raise ValueError(f"precision must be one of {PRECISIONS}, not {precision!r}")
    return precision


def _check_order(order: int) -> int:
    if isinstance(order, bool) or not isinstance(order, (int, np.integer)):
        raise ValueError(f"order must be an integer, got {order!r}")
    if not 1 <= order <= MAX_ORDER:
        raise ValueError(f"order must be between 1 and {MAX_ORDER}, got {order}")
    return int(order)


def _check_fs(fs_hz: float) -> float:
    if not np.isfinite(fs_hz) or fs_hz <= 0:
        raise ValueError(f"fs_hz must be a positive number, got {fs_hz!r}")
    return float(fs_hz)


def _check_frequency(name: str, frequency_hz: float, fs_hz: float) -> float:
    if not np.isfinite(frequency_hz) or not 0 < frequency_hz < fs_hz / 2:
        raise ValueError(
            f"{name} must be between 0 and fs_hz / 2 = {fs_hz / 2:g}, got {frequency_hz!r}"
        )
    return float(frequency_hz)


def butterworth_lowpass(order: int, cutoff_hz: float, fs_hz: float) -> FilterDesign:
    """Design a digital Butterworth low-pass filter.

    Args:
        order: filter order, 1 to 16.
        cutoff_hz: -3 dB frequency in Hz. Must lie between 0 and fs_hz / 2.
        fs_hz: sampling rate in Hz.
    """
    order = _check_order(order)
    fs_hz = _check_fs(fs_hz)
    cutoff_hz = _check_frequency("cutoff_hz", cutoff_hz, fs_hz)

    sos = signal.butter(order, cutoff_hz, btype="low", fs=fs_hz, output="sos")
    return FilterDesign(
        kind="Butterworth low-pass",
        order=order,
        fs_hz=fs_hz,
        cutoff_hz=cutoff_hz,
        sos=np.asarray(sos, dtype=np.float64),
    )


def butterworth_highpass(order: int, cutoff_hz: float, fs_hz: float) -> FilterDesign:
    """Design a digital Butterworth high-pass filter.

    A high-pass removes slow drift (such as the wandering baseline of an ECG)
    and lets faster changes through.

    Args:
        order: filter order, 1 to 16.
        cutoff_hz: -3 dB frequency in Hz. Must lie between 0 and fs_hz / 2.
        fs_hz: sampling rate in Hz.
    """
    order = _check_order(order)
    fs_hz = _check_fs(fs_hz)
    cutoff_hz = _check_frequency("cutoff_hz", cutoff_hz, fs_hz)

    sos = signal.butter(order, cutoff_hz, btype="high", fs=fs_hz, output="sos")
    return FilterDesign(
        kind="Butterworth high-pass",
        order=order,
        fs_hz=fs_hz,
        cutoff_hz=cutoff_hz,
        sos=np.asarray(sos, dtype=np.float64),
    )


def butterworth_bandpass(order: int, low_hz: float, high_hz: float, fs_hz: float) -> FilterDesign:
    """Design a digital Butterworth band-pass filter.

    A band-pass keeps the frequencies between ``low_hz`` and ``high_hz``. For
    example 0.5 to 40 Hz is a common band for an ECG.

    ``order`` is the order of each band edge, as in SciPy: the filter as a whole
    has twice this order and ``order`` biquad sections.

    Args:
        order: order of each band edge, 1 to 16.
        low_hz: lower -3 dB edge in Hz.
        high_hz: upper -3 dB edge in Hz. Must be above ``low_hz`` and below fs_hz / 2.
        fs_hz: sampling rate in Hz.
    """
    order = _check_order(order)
    fs_hz = _check_fs(fs_hz)
    low_hz = _check_frequency("low_hz", low_hz, fs_hz)
    high_hz = _check_frequency("high_hz", high_hz, fs_hz)
    if not low_hz < high_hz:
        raise ValueError(f"low_hz must be below high_hz, got {low_hz:g} and {high_hz:g}")

    sos = signal.butter(order, [low_hz, high_hz], btype="band", fs=fs_hz, output="sos")
    return FilterDesign(
        kind="Butterworth band-pass",
        order=order,
        fs_hz=fs_hz,
        cutoff_hz=low_hz,
        sos=np.asarray(sos, dtype=np.float64),
        high_hz=high_hz,
    )


def notch(freq_hz: float, q: float, fs_hz: float) -> FilterDesign:
    """Design a digital notch filter that removes one frequency, such as 50 Hz mains hum.

    A notch passes everything except a narrow band around ``freq_hz``. The
    higher the quality factor ``q``, the narrower the band that is removed
    (its width at -3 dB is about ``freq_hz / q``).

    Args:
        freq_hz: centre frequency to remove. Must lie between 0 and fs_hz / 2.
        q: quality factor, 0.5 to 100.
        fs_hz: sampling rate in Hz.
    """
    fs_hz = _check_fs(fs_hz)
    freq_hz = _check_frequency("freq_hz", freq_hz, fs_hz)
    if not np.isfinite(q) or not MIN_Q <= q <= MAX_Q:
        raise ValueError(f"q must be between {MIN_Q:g} and {MAX_Q:g}, got {q!r}")

    b, a = signal.iirnotch(freq_hz, q, fs=fs_hz)
    sos = signal.tf2sos(b, a)
    return FilterDesign(
        kind="Notch",
        order=2,
        fs_hz=fs_hz,
        cutoff_hz=freq_hz,
        sos=np.asarray(sos, dtype=np.float64),
        q=float(q),
    )


def _check_q(q: float) -> float:
    if not np.isfinite(q) or not MIN_Q <= q <= MAX_Q:
        raise ValueError(f"q must be between {MIN_Q:g} and {MAX_Q:g}, got {q!r}")
    return float(q)


def harmonic_series(base_hz: float, count: int, fs_hz: float) -> tuple[float, ...]:
    """The frequencies ``base_hz, 2 * base_hz, ...`` up to ``count`` of them (the base counts).

    ``harmonic_series(50, 3, 1000)`` is ``(50.0, 100.0, 150.0)``: mains hum and its
    first two harmonics. Every harmonic must lie below fs_hz / 2.
    """
    if isinstance(count, bool) or not isinstance(count, (int, np.integer)):
        raise ValueError(f"count must be an integer, got {count!r}")
    if not 1 <= count <= MAX_NOTCHES:
        raise ValueError(f"count must be between 1 and {MAX_NOTCHES}, got {count}")
    fs_hz = _check_fs(fs_hz)
    base_hz = _check_frequency("base_hz", base_hz, fs_hz)
    series = []
    for k in range(1, int(count) + 1):
        harmonic = k * base_hz
        if harmonic >= fs_hz / 2:
            raise ValueError(
                f"harmonic {k} ({harmonic:g} Hz) must be below fs_hz / 2 = {fs_hz / 2:g}"
            )
        series.append(float(harmonic))
    return tuple(series)


def multi_notch(freqs_hz, q: float, fs_hz: float) -> FilterDesign:
    """Design a cascade of notch filters that removes several frequencies at once.

    One notch section is designed per frequency, all with the same quality
    factor ``q``, and the sections are put in ascending order of frequency.
    A notch with a higher frequency is wider (about ``f / q``), so it removes a
    wider band. Only the listed frequencies are removed, not anything in between.

    Args:
        freqs_hz: 1 to 8 centre frequencies in Hz, each between 0 and fs_hz / 2,
            no two the same. Two tones closer than 1e-6 Hz count as the same
            frequency and raise ValueError; tones that are closer than the
            notch widths but further apart than that are accepted and only
            trigger the overlap warning below.
        q: quality factor, 0.5 to 100, used for every notch.
        fs_hz: sampling rate in Hz.

    Warns:
        UserWarning if the bands of two notches overlap, because then the notches
        also remove a little of each other's neighbourhood.
    """
    if isinstance(freqs_hz, (str, bytes)):
        raise ValueError(f"freqs_hz must be a list of numbers, got {freqs_hz!r}")
    try:
        if any(isinstance(f, (bool, np.bool_)) for f in freqs_hz):
            raise ValueError("booleans are not frequencies")
        freqs = [float(f) for f in freqs_hz]
    except (TypeError, ValueError) as error:
        raise ValueError(f"freqs_hz must be a list of numbers, got {freqs_hz!r}") from error
    fs_hz = _check_fs(fs_hz)
    q = _check_q(q)
    if not freqs:
        raise ValueError("freqs_hz must contain at least one frequency")
    if len(freqs) > MAX_NOTCHES:
        raise ValueError(f"at most {MAX_NOTCHES} notch frequencies are supported, got {len(freqs)}")
    for index, f in enumerate(freqs, start=1):
        _check_frequency(f"frequency {index} ({f:g} Hz)", f, fs_hz)
    freqs.sort()
    for low, high in zip(freqs, freqs[1:]):
        if high - low < 1e-6:
            raise ValueError(f"the frequency {low:g} Hz is listed twice")
    for low, high in zip(freqs, freqs[1:]):
        if high - low < (low + high) / (2 * q):
            warnings.warn(
                f"the notches at {low:g} Hz and {high:g} Hz overlap at Q {q:g} "
                f"(spacing {high - low:g} Hz, the half-widths of the two notches add up to "
                f"about {(low + high) / (2 * q):g} Hz, so each reaches about that far "
                f"from its centre); use a higher Q to separate them",
                UserWarning, stacklevel=2,
            )

    rows = []
    for f in freqs:
        b, a = signal.iirnotch(f, q, fs=fs_hz)
        rows.append(signal.tf2sos(b, a))
    return FilterDesign(
        kind="Multi-notch",
        order=2 * len(freqs),
        fs_hz=fs_hz,
        cutoff_hz=freqs[0],
        sos=np.asarray(np.concatenate(rows, axis=0), dtype=np.float64),
        q=q,
        notches_hz=tuple(freqs),
    )
