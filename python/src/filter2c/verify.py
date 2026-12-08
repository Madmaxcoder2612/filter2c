"""Checks that the generated C code does what the design says.

Two independent checks:

* ``check_stability``: after rounding the coefficients to float32, are all
  poles still inside the unit circle?
* ``compare_with_scipy``: compile the generated header with a C compiler, run a
  test signal through it, and compare with SciPy's float64 reference filter.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal

from .design import FilterDesign, check_precision

DEFAULT_TOLERANCE = 1e-4  # largest allowed error, as a fraction of the output peak (float)
DEFAULT_TOLERANCE_DOUBLE = 1e-9  # the same for double precision output


def default_tolerance(precision: str = "float") -> float:
    """The default allowed error for the given output precision."""
    return DEFAULT_TOLERANCE_DOUBLE if check_precision(precision) == "double" else DEFAULT_TOLERANCE


class VerificationError(RuntimeError):
    """Raised when the verification could not be run (for example no compiler)."""


@dataclass(frozen=True)
class Stability:
    max_pole_radius: float
    margin: float  # 1 - max_pole_radius
    stable: bool


@dataclass(frozen=True)
class Comparison:
    samples: int
    max_abs_error: float
    peak_output: float
    relative_error: float
    tolerance: float
    passed: bool


def find_compiler() -> str | None:
    """Return the path of a C compiler on this machine, or None."""
    for candidate in ("gcc", "clang", "cc"):
        path = shutil.which(candidate)
        if path:
            return path
    return None


def check_stability(design: FilterDesign, precision: str = "float") -> Stability:
    """Check that the filter is still stable after rounding to the output precision.

    For "double" the coefficients are not rounded at all (they are already doubles).
    """
    check_precision(precision)
    radius = 0.0
    for _b0, _b1, _b2, _a0, a1, a2 in design.sos:
        if precision == "double":
            rounded = [1.0, float(a1), float(a2)]
        else:
            rounded = [1.0, float(np.float32(a1)), float(np.float32(a2))]
        radius = max(radius, float(np.max(np.abs(np.roots(rounded)))))
    return Stability(max_pole_radius=radius, margin=1.0 - radius, stable=radius < 1.0)


def make_test_signal(
    fs_hz: float, samples: int = 4096, seed: int = 20261125, tones_hz: tuple[float, ...] = ()
) -> np.ndarray:
    """Three sine waves plus noise, as float32. Frequencies scale with the sampling rate.

    ``tones_hz`` adds a further sine wave (amplitude 0.5) at each given frequency,
    for example the frequency that a notch filter is meant to remove.
    """
    t = np.arange(samples) / fs_hz
    rng = np.random.default_rng(seed)
    x = (
        np.sin(2 * np.pi * 0.005 * fs_hz * t)
        + 0.5 * np.sin(2 * np.pi * 0.04 * fs_hz * t)
        + 0.25 * np.sin(2 * np.pi * 0.2 * fs_hz * t)
        + 0.1 * rng.standard_normal(samples)
    )
    for tone in tones_hz:
        x = x + 0.5 * np.sin(2 * np.pi * tone * t)
    return x.astype(np.float32)


_HARNESS = """#include <stdio.h>
#include "{name}.h"

int main(int argc, char **argv)
{{
    FILE *in;
    {c_type} x;
    if (argc != 2) return 2;
    in = fopen(argv[1], "r");
    if (!in) return 3;
    filter2c_reset{suffix}(&{name});
    while (fscanf(in, "{scan}", &x) == 1) {{
        printf("{show}\\n", filter2c_process{suffix}(&{name}, x));
    }}
    fclose(in);
    return 0;
}}
"""

# What differs between the two precisions in the test program: the C type, the function
# names, and how many digits are needed to write a value so that it reads back exactly.
_HARNESS_PARTS = {
    "float": {"c_type": "float", "suffix": "", "scan": "%f", "show": "%.9g", "digits": 9},
    "double": {"c_type": "double", "suffix": "_d", "scan": "%lf", "show": "%.17g", "digits": 17},
}


def run_c_filter(
    header: str,
    runtime: str,
    name: str,
    x: np.ndarray,
    compiler: str | None = None,
    precision: str = "float",
) -> np.ndarray:
    """Compile the generated header into a tiny program and filter ``x`` with it.

    The input is passed as text with 9 significant digits (17 for "double"), so the
    C program reads back exactly the same values that Python holds.
    """
    parts = _HARNESS_PARTS[check_precision(precision)]
    compiler = compiler or find_compiler()
    if compiler is None:
        raise VerificationError("no C compiler found (looked for gcc, clang, cc)")

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / f"{name}.h").write_text(header, encoding="utf-8", newline="\n")
        (folder / "filter2c.h").write_text(runtime, encoding="utf-8", newline="\n")
        (folder / "main.c").write_text(
            _HARNESS.format(name=name, **{k: v for k, v in parts.items() if k != "digits"}),
            encoding="utf-8", newline="\n",
        )
        digits = parts["digits"]
        (folder / "input.txt").write_text(
            "\n".join(f"{float(v):.{digits}g}" for v in x), encoding="utf-8", newline="\n"
        )
        exe = folder / "run.exe"
        try:
            build = subprocess.run(
                [compiler, "-std=c99", "-O2", "-Wall", "-Wextra", "-pedantic", "-Werror",
                 "-I", str(folder), str(folder / "main.c"), "-o", str(exe)],
                capture_output=True, text=True, timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise VerificationError(f"could not run the C compiler {compiler!r}: {error}") from error
        if build.returncode != 0:
            raise VerificationError(f"the generated code did not compile:\n{build.stderr}")
        run = subprocess.run(
            [str(exe), str(folder / "input.txt")], capture_output=True, text=True, timeout=60
        )
        if run.returncode != 0:
            raise VerificationError(f"the test program failed with code {run.returncode}")
    return np.array([float(line) for line in run.stdout.split()], dtype=np.float64)


def compare_with_scipy(
    design: FilterDesign,
    header: str,
    runtime: str,
    name: str,
    tolerance: float | None = None,
    compiler: str | None = None,
    tones_hz: tuple[float, ...] = (),
    precision: str = "float",
) -> Comparison:
    """Run the test signal through the C code and through SciPy and compare.

    ``tolerance`` defaults to 1e-4 for float and 1e-9 for double output.
    """
    if tolerance is None:
        tolerance = default_tolerance(precision)
    x = make_test_signal(design.fs_hz, tones_hz=tones_hz)
    from_c = run_c_filter(header, runtime, name, x, compiler, precision)
    reference = signal.sosfilt(design.sos, x.astype(np.float64))
    if from_c.shape != reference.shape:
        raise VerificationError(
            f"the C program returned {from_c.size} samples, expected {reference.size}"
        )
    max_abs = float(np.max(np.abs(from_c - reference)))
    peak = float(np.max(np.abs(reference)))
    relative = max_abs / peak
    return Comparison(
        samples=int(x.size),
        max_abs_error=max_abs,
        peak_output=peak,
        relative_error=relative,
        tolerance=tolerance,
        passed=bool(relative <= tolerance),
    )


DEFAULT_MIN_ATTENUATION_DB = 40.0


@dataclass(frozen=True)
class Attenuation:
    frequency_hz: float
    attenuation_db: float
    minimum_db: float
    samples: int
    passed: bool


def _tone_amplitude(y: np.ndarray, fs_hz: float, frequency_hz: float) -> float:
    """Amplitude of the sine wave at ``frequency_hz`` inside ``y`` (least squares projection)."""
    n = np.arange(y.size)
    w = 2 * np.pi * frequency_hz / fs_hz
    return float(2.0 / y.size * np.hypot(np.sum(y * np.cos(w * n)), np.sum(y * np.sin(w * n))))


def measure_attenuation(
    design: FilterDesign,
    header: str,
    runtime: str,
    name: str,
    frequency_hz: float | None = None,
    minimum_db: float = DEFAULT_MIN_ATTENUATION_DB,
    compiler: str | None = None,
    precision: str = "float",
) -> Attenuation:
    """Feed a sine wave of amplitude 1 through the compiled C code and measure what is left.

    The filter needs time to settle, so the first part of the output is
    ignored. How long depends on how close the poles are to the unit circle.
    """
    frequency = design.cutoff_hz if frequency_hz is None else frequency_hz
    radius = check_stability(design, precision).max_pole_radius
    if radius >= 1.0:
        raise VerificationError("the filter is not stable, so its attenuation is meaningless")
    settle = int(min(max(25.0 / (1.0 - radius), 2000.0), 100_000.0))
    window = int(round(50 * design.fs_hz / frequency))  # about 50 periods
    window = min(max(window, 100), 100_000)
    n = np.arange(settle + window)
    x = np.sin(2 * np.pi * frequency * n / design.fs_hz)
    if precision == "float":
        x = x.astype(np.float32)
    y = run_c_filter(header, runtime, name, x, compiler, precision)
    residual = _tone_amplitude(y[settle:], design.fs_hz, frequency)
    attenuation_db = -20.0 * float(np.log10(max(residual, 1e-12)))
    return Attenuation(
        frequency_hz=float(frequency),
        attenuation_db=attenuation_db,
        minimum_db=minimum_db,
        samples=int(x.size),
        passed=bool(attenuation_db >= minimum_db),
    )


def measure_attenuations(
    design: FilterDesign,
    header: str,
    runtime: str,
    name: str,
    minimum_db: float = DEFAULT_MIN_ATTENUATION_DB,
    compiler: str | None = None,
    precision: str = "float",
) -> list[Attenuation]:
    """Measure the attenuation of the compiled C code at every tone the design removes.

    One result per frequency in ``design.tones_hz``, in the same order. A design that has
    no tone (a low-pass, for example) cannot be measured this way.
    """
    tones = design.tones_hz
    if not tones:
        raise VerificationError("this filter has no frequency to remove, so there is nothing to measure")
    return [
        measure_attenuation(design, header, runtime, name, frequency_hz=tone,
                            minimum_db=minimum_db, compiler=compiler, precision=precision)
        for tone in tones
    ]
