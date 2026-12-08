"""Command line interface.

filter2c butter-lowpass ...        write C code for a Butterworth low-pass filter
filter2c butter-highpass ...       write C code for a Butterworth high-pass filter
filter2c butter-bandpass ...       write C code for a Butterworth band-pass filter
filter2c notch ...                 write C code for a notch filter
filter2c multi-notch ...           write C code for a notch filter with several frequencies
filter2c target-sketch <filter>    write an ESP32 self-test sketch
filter2c check-board-log ...       check what the board printed
filter2c check-live-log ...        check a live run with the board's analog input
"""
from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

from . import __version__
from .codegen import check_name, generate_header, runtime_header
from .design import (
    PRECISIONS,
    FilterDesign,
    butterworth_bandpass,
    butterworth_highpass,
    butterworth_lowpass,
    harmonic_series,
    multi_notch,
    notch,
)
from .live import (
    DEFAULT_MAX_PERIOD_ERROR,
    DEFAULT_MIN_SWING,
    check_live_log,
    create_live_sketch,
)
from .target import check_board_log, create_sketch
from .verify import (
    DEFAULT_MIN_ATTENUATION_DB,
    DEFAULT_TOLERANCE,
    DEFAULT_TOLERANCE_DOUBLE,
    VerificationError,
    check_stability,
    compare_with_scipy,
    measure_attenuations,
)

_FLOAT_HINT = (
    "hint: 32-bit float loses precision when the cutoff is a very small fraction "
    "of the sampling rate. Lower the sampling rate (filter fewer samples per "
    "second), raise the cutoff, accept a larger --tolerance if your "
    "application allows it, or generate double precision code with --precision double."
)


def _add_lowpass_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--order", type=int, required=True, help="filter order (1 to 16)")
    parser.add_argument("--cutoff", type=float, required=True, help="-3 dB frequency in Hz")
    parser.add_argument("--fs", type=float, required=True, help="sampling rate in Hz")
    parser.add_argument("--name", default="filter", help="C name of the filter (default: filter)")
    parser.set_defaults(filter="butter-lowpass")


def _add_highpass_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--order", type=int, required=True, help="filter order (1 to 16)")
    parser.add_argument("--cutoff", type=float, required=True, help="-3 dB frequency in Hz")
    parser.add_argument("--fs", type=float, required=True, help="sampling rate in Hz")
    parser.add_argument("--name", default="filter", help="C name of the filter (default: filter)")
    parser.set_defaults(filter="butter-highpass")


def _add_bandpass_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--order", type=int, required=True,
        help="order of each band edge (1 to 16); the filter as a whole has twice this order",
    )
    parser.add_argument("--low", type=float, required=True, help="lower -3 dB edge in Hz")
    parser.add_argument("--high", type=float, required=True, help="upper -3 dB edge in Hz")
    parser.add_argument("--fs", type=float, required=True, help="sampling rate in Hz")
    parser.add_argument("--name", default="filter", help="C name of the filter (default: filter)")
    parser.set_defaults(filter="butter-bandpass")


def _add_notch_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--freq", type=float, required=True, help="frequency to remove, in Hz")
    parser.add_argument("--q", type=float, required=True, help="quality factor, 0.5 to 100")
    parser.add_argument("--fs", type=float, required=True, help="sampling rate in Hz")
    parser.add_argument("--name", default="filter", help="C name of the filter (default: filter)")
    parser.set_defaults(filter="notch")


def _add_multi_notch_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--freqs", type=float, nargs="+", metavar="F",
        help="the frequencies to remove, in Hz (1 to 8 of them, for example 50 100 150)",
    )
    parser.add_argument(
        "--freq", type=float,
        help="with --harmonics: the base frequency in Hz (the fundamental, for example 50)",
    )
    parser.add_argument(
        "--harmonics", type=int,
        help="with --freq: how many frequencies to remove, counting the base itself "
             "(3 gives F, 2F and 3F)",
    )
    parser.add_argument(
        "--q", type=float, required=True,
        help="quality factor, 0.5 to 100, the same for every frequency",
    )
    parser.add_argument("--fs", type=float, required=True, help="sampling rate in Hz")
    parser.add_argument("--name", default="filter", help="C name of the filter (default: filter)")
    parser.set_defaults(filter="multi-notch")


def _add_tolerance_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--tolerance", type=float, default=None,
        help="allowed error as a fraction of the output peak "
             f"(default: {DEFAULT_TOLERANCE:g} for float, {DEFAULT_TOLERANCE_DOUBLE:g} for double)",
    )


def _add_generate_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-o", "--output", type=Path, required=True, help="header file to write")
    parser.add_argument(
        "--write-runtime", action="store_true",
        help="also write filter2c.h next to the output file",
    )
    parser.add_argument(
        "--verify", action="store_true",
        help="compile the result and compare it with SciPy (needs a C compiler)",
    )
    _add_tolerance_argument(parser)
    parser.add_argument(
        "--precision", choices=PRECISIONS, default="float",
        help="number type of the generated code: float (32 bit, default) or double (64 bit; "
             "needed when the cutoff is a very small fraction of the sampling rate, slower on "
             "chips without a 64 bit floating point unit)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="filter2c",
        description="Design a digital filter with SciPy and generate C code for it.",
    )
    parser.add_argument("--version", action="version", version=f"filter2c {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    low = sub.add_parser("butter-lowpass", help="Butterworth low-pass filter")
    _add_lowpass_arguments(low)
    _add_generate_arguments(low)

    high = sub.add_parser("butter-highpass", help="Butterworth high-pass filter")
    _add_highpass_arguments(high)
    _add_generate_arguments(high)

    band = sub.add_parser("butter-bandpass", help="Butterworth band-pass filter")
    _add_bandpass_arguments(band)
    _add_generate_arguments(band)

    notch_parser = sub.add_parser("notch", help="notch filter that removes one frequency")
    _add_notch_arguments(notch_parser)
    _add_generate_arguments(notch_parser)
    notch_parser.add_argument(
        "--min-attenuation-db", type=float, default=DEFAULT_MIN_ATTENUATION_DB,
        help=f"with --verify: required attenuation at the notch frequency "
             f"(default: {DEFAULT_MIN_ATTENUATION_DB:g} dB)",
    )

    multi_parser = sub.add_parser(
        "multi-notch",
        help="notch filter that removes several frequencies, for example mains hum and its harmonics",
    )
    _add_multi_notch_arguments(multi_parser)
    _add_generate_arguments(multi_parser)
    multi_parser.add_argument(
        "--min-attenuation-db", type=float, default=DEFAULT_MIN_ATTENUATION_DB,
        help=f"with --verify: required attenuation at every notch frequency "
             f"(default: {DEFAULT_MIN_ATTENUATION_DB:g} dB)",
    )

    sketch = sub.add_parser(
        "target-sketch",
        help="write an ESP32 sketch that runs the filter on the board and prints the result",
    )
    sketch_sub = sketch.add_subparsers(dest="sketch_filter", required=True)
    for filter_name, add_arguments, help_text in (
        ("butter-lowpass", _add_lowpass_arguments, "Butterworth low-pass filter"),
        ("butter-highpass", _add_highpass_arguments, "Butterworth high-pass filter"),
        ("butter-bandpass", _add_bandpass_arguments, "Butterworth band-pass filter"),
        ("notch", _add_notch_arguments, "notch filter"),
        ("multi-notch", _add_multi_notch_arguments, "notch filter with several frequencies"),
    ):
        p = sketch_sub.add_parser(filter_name, help=help_text)
        add_arguments(p)
        p.add_argument(
            "-o", "--output", type=Path, required=True,
            help="sketch folder to create (its name becomes the sketch name)",
        )
        p.add_argument(
            "--precision", choices=PRECISIONS, default="float",
            help="number type of the filter on the board: float (default) or double "
                 "(not available together with --live)",
        )
        p.add_argument(
            "--live", action="store_true",
            help="write a live-check sketch that uses the board's analog input, with one "
                 "jumper wire between two pins, instead of the stored-signal self-test",
        )

    log = sub.add_parser(
        "check-board-log",
        help="compare the text the board printed with SciPy and the PC build",
    )
    log.add_argument("sketch", type=Path, help="the sketch folder made by target-sketch")
    log.add_argument("log", type=Path, help="text file with the copied serial output")
    _add_tolerance_argument(log)

    live = sub.add_parser(
        "check-live-log",
        help="check the output of a live-check sketch: sampling rate, input activity, filter",
    )
    live.add_argument("sketch", type=Path, help="the live-check sketch folder")
    live.add_argument("log", type=Path, help="text file with the copied serial output")
    _add_tolerance_argument(live)
    live.add_argument(
        "--max-period-error", type=float, default=DEFAULT_MAX_PERIOD_ERROR,
        help="allowed error of the mean sample period, as a fraction "
             f"(default: {DEFAULT_MAX_PERIOD_ERROR:g})",
    )
    live.add_argument(
        "--min-swing", type=float, default=DEFAULT_MIN_SWING,
        help="the raw reading must change by at least this many counts "
             f"(default: {DEFAULT_MIN_SWING:g})",
    )
    return parser


def _multi_notch_from_args(args: argparse.Namespace) -> FilterDesign:
    """Build the multi-notch design from either --freqs or --freq with --harmonics."""
    if args.freqs is not None and (args.freq is not None or args.harmonics is not None):
        raise ValueError("use either --freqs, or --freq together with --harmonics, not both")
    if args.freqs is not None:
        freqs = args.freqs
    elif args.freq is not None and args.harmonics is not None:
        freqs = harmonic_series(args.freq, args.harmonics, args.fs)
    elif args.freq is not None:
        raise ValueError("--freq needs --harmonics (how many frequencies to remove)")
    elif args.harmonics is not None:
        raise ValueError("--harmonics needs --freq (the base frequency)")
    else:
        raise ValueError("give the frequencies with --freqs, or --freq together with --harmonics")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        design = multi_notch(freqs, args.q, args.fs)
    for item in caught:
        print(f"warning: {item.message}", file=sys.stderr)
    return design


def _design_from_args(args: argparse.Namespace) -> FilterDesign:
    if args.filter == "multi-notch":
        return _multi_notch_from_args(args)
    if args.filter == "notch":
        return notch(args.freq, args.q, args.fs)
    if args.filter == "butter-highpass":
        return butterworth_highpass(args.order, args.cutoff, args.fs)
    if args.filter == "butter-bandpass":
        return butterworth_bandpass(args.order, args.low, args.high, args.fs)
    return butterworth_lowpass(args.order, args.cutoff, args.fs)


def _run_generate(args: argparse.Namespace) -> int:
    check_name(args.name)
    design = _design_from_args(args)

    precision = args.precision
    header = generate_header(design, args.name, precision)
    runtime = runtime_header()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(header, encoding="utf-8", newline="\n")
    print(f"Wrote {args.output} ({design.describe()}, {design.sections} section(s))")

    if args.write_runtime:
        target = args.output.parent / "filter2c.h"
        target.write_text(runtime, encoding="utf-8", newline="\n")
        print(f"Wrote {target}")

    stability = check_stability(design, precision)
    verdict = "stable" if stability.stable else "UNSTABLE"
    print(
        f"Stability after rounding to {precision}: {verdict} "
        f"(largest pole radius {stability.max_pole_radius:.9f})"
    )
    if not stability.stable:
        return 1

    if args.verify:
        tones = design.tones_hz  # empty for filters that are not notches
        result = compare_with_scipy(
            design, header, runtime, args.name, args.tolerance, tones_hz=tones,
            precision=precision,
        )
        status = "PASS" if result.passed else "FAIL"
        print(
            f"C code against SciPy: {status} "
            f"(max error {result.max_abs_error:.2e} = {result.relative_error:.2e} of the peak, "
            f"tolerance {result.tolerance:.0e}, {result.samples} samples)"
        )
        failed = not result.passed
        if tones:
            for att in measure_attenuations(
                design, header, runtime, args.name, minimum_db=args.min_attenuation_db,
                precision=precision,
            ):
                att_status = "PASS" if att.passed else "FAIL"
                print(
                    f"Attenuation of a {att.frequency_hz:g} Hz tone by the C code: "
                    f"{att.attenuation_db:.0f} dB {att_status} (required: at least {att.minimum_db:g} dB)"
                )
                failed = failed or not att.passed
        if failed:
            if precision == "float":
                print(_FLOAT_HINT, file=sys.stderr)
            return 1
    return 0


def _run_target_sketch(args: argparse.Namespace) -> int:
    if args.live and args.filter == "multi-notch":
        raise ValueError("--live is not available for multi-notch, use the stored-signal self-test")
    design = _design_from_args(args)
    if args.live:
        if args.precision != "float":
            raise ValueError("--live is only available with float precision")
        files = create_live_sketch(design, args.name, args.output)
        print(f"Wrote live-check sketch folder {args.output} ({design.describe()}):")
        for path in files:
            print(f"  {path.name}")
        print(
            "Next: connect pin 2 and the analog pin (GPIO2 and GPIO1 on ESP32-S3) with one jumper "
            f"wire, open {args.output / (args.output.name + '.ino')} in the Arduino IDE, upload, "
            "open the Serial Monitor at 921600 baud, copy all of its text into a file and run: "
            f"filter2c check-live-log {args.output} <that file>"
        )
        return 0
    files = create_sketch(design, args.name, args.output, precision=args.precision)
    print(f"Wrote sketch folder {args.output} ({design.describe()}):")
    for path in files:
        print(f"  {path.name}")
    print(
        f"Next: open {args.output / (args.output.name + '.ino')} in the Arduino IDE, select your "
        "ESP32 board, upload, open the Serial Monitor at 115200 baud, then copy all of its text "
        f"into a file and run: filter2c check-board-log {args.output} <that file>"
    )
    return 0


def _run_check_board_log(args: argparse.Namespace) -> int:
    report = check_board_log(args.sketch, args.log.read_text(encoding="utf-8", errors="replace"),
                             args.tolerance)
    status = "PASS" if report.passed else "FAIL"
    print(
        f"Board output against SciPy: {status} "
        f"(max error {report.max_abs_error:.2e} = {report.relative_error:.2e} of the peak, "
        f"tolerance {report.tolerance:.0e}, {report.samples} samples)"
    )
    if report.identical_to_pc_build is None:
        print("Board against the PC build: not compared (no C compiler found)")
    elif report.identical_to_pc_build:
        print("Board against the PC build: identical, every sample matches exactly")
    else:
        print(
            "Board against the PC build: tiny differences, "
            f"largest {report.max_diff_to_pc_build:.2e} (different compilers round differently)"
        )
    print(
        f"Speed: {report.cpu_mhz:g} MHz, {report.cycles_per_sample:.1f} cycles per sample = "
        f"{report.microseconds_per_sample:.2f} us per sample "
        f"(this filter alone could keep up with up to {report.max_sample_rate_hz / 1000:.0f} kHz)"
    )
    if not report.passed:
        if report.precision == "float":
            print(_FLOAT_HINT, file=sys.stderr)
        return 1
    return 0


def _run_check_live_log(args: argparse.Namespace) -> int:
    tolerance = DEFAULT_TOLERANCE if args.tolerance is None else args.tolerance
    report = check_live_log(
        args.sketch, args.log.read_text(encoding="utf-8", errors="replace"),
        tolerance, args.max_period_error, args.min_swing,
    )

    def word(ok: bool) -> str:
        return "PASS" if ok else "FAIL"

    print(f"Live readings: {report.samples}")
    print(
        f"Timing: mean sample period {report.mean_period_us:.1f} us (expected "
        f"{report.expected_period_us:.1f}), shortest {report.min_period_us:.0f}, longest "
        f"{report.max_period_us:.0f}, spread (std) {report.std_period_us:.1f} us, "
        f"{report.late_fraction * 100:.1f} % of intervals late: {word(report.timing_ok)}"
    )
    print(
        f"Input activity: raw reading from {report.raw_min:.0f} to {report.raw_max:.0f} counts "
        f"(swing {report.raw_max - report.raw_min:.0f}): {word(report.signal_ok)}"
    )
    print(
        "Filter output against SciPy applied to the same raw readings: "
        f"{word(report.accuracy_ok)} (max error {report.max_abs_error:.2e} = "
        f"{report.relative_error:.2e} of the peak, tolerance {report.tolerance:.0e})"
    )
    if not report.signal_ok:
        print("hint: the input barely changed. Check the jumper wire between the two pins.",
              file=sys.stderr)
    if not report.timing_ok:
        print("hint: the board did not sample at the expected rate. Is the loop too slow "
              "for this sampling rate?", file=sys.stderr)
    if not report.accuracy_ok:
        print(_FLOAT_HINT, file=sys.stderr)
    return 0 if report.passed else 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command in ("butter-lowpass", "butter-highpass", "butter-bandpass", "notch",
                            "multi-notch"):
            return _run_generate(args)
        if args.command == "target-sketch":
            return _run_target_sketch(args)
        if args.command == "check-live-log":
            return _run_check_live_log(args)
        return _run_check_board_log(args)
    except (ValueError, VerificationError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
