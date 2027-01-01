"""Tests for the multi-notch filter (release 0.3.0): design, verification, command line,
on-board self-test and compatibility with older generated headers.

The numbers that decide pass or fail were measured on the development machine first
(compiled C code against SciPy and against the closed-form gain, float and double).
"""
import re
import warnings
from pathlib import Path

import numpy as np
import pytest
from scipy import signal

import filter2c
from filter2c import (
    FilterDesign,
    generate_header,
    harmonic_series,
    multi_notch,
    notch,
    runtime_header,
)
from filter2c.cli import build_parser, main
from filter2c.design import MAX_NOTCHES
from filter2c.target import (
    META_FILE,
    check_board_log,
    create_sketch,
    parse_board_log,
    read_test_signal,
)
from filter2c.verify import (
    VerificationError,
    check_stability,
    compare_with_scipy,
    find_compiler,
    make_test_signal,
    measure_attenuations,
    run_c_filter,
)
from test_target import needs_cpp, run_sketch_on_pc

needs_compiler = pytest.mark.skipif(find_compiler() is None, reason="no C compiler available")
ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
SETS = [(50, 100, 150), (60, 120, 180)]
HUM8 = (50, 100, 150, 200, 250, 300, 350, 450)  # the HumNotchHarmonics example, at 1000 Hz
PRECISIONS = ["float", "double"]


def closed_form_gain(freqs, q, fs, probe_hz):
    """Gain of the cascade from first principles: one 2nd order notch per frequency.

    w0 = 2 pi f / fs, beta = tan(w0 / (2 Q)), g = 1 / (1 + beta),
    b = g [1, -2 cos w0, 1], a = [1, -2 g cos w0, 2 g - 1].
    """
    z = np.exp(1j * 2 * np.pi * np.asarray(probe_hz, dtype=float) / fs)
    total = np.ones(z.shape, dtype=complex)
    for f in freqs:
        w0 = 2 * np.pi * f / fs
        g = 1 / (1 + np.tan(w0 / (2 * q)))
        num = g * (1 - 2 * np.cos(w0) / z + 1 / z**2)
        den = 1 - 2 * g * np.cos(w0) / z + (2 * g - 1) / z**2
        total = total * num / den
    return np.abs(total)


# ------------------------------------------------------------------ design: normal cases

def test_shape_normalisation_and_description():
    design = multi_notch((50, 100, 150), 30, 1000)
    assert design.sos.shape == (3, 6)
    assert np.all(design.sos[:, 3] == 1.0)
    assert design.kind == "Multi-notch"
    assert design.order == 6
    assert design.sections == 3
    assert design.q == 30
    assert design.cutoff_hz == 50
    assert design.notches_hz == (50.0, 100.0, 150.0)
    assert design.tones_hz == (50.0, 100.0, 150.0)
    assert design.describe() == "Multi-notch, frequencies 50, 100, 150 Hz, Q 30, sampling 1000 Hz"


def test_sections_are_sorted_and_input_order_does_not_matter():
    a = multi_notch([150, 50, 100], 30, 1000)
    b = multi_notch([50, 100, 150], 30, 1000)
    assert a.notches_hz == (50.0, 100.0, 150.0)
    assert np.array_equal(a.sos, b.sos)
    for row, f in zip(a.sos, a.notches_hz):
        assert row == pytest.approx(notch(f, 30, 1000).sos[0], abs=0)


@pytest.mark.parametrize("freqs", SETS)
def test_sets_50_and_60_hz_mains(freqs):
    design = multi_notch(freqs, 30, 1000)
    assert design.tones_hz == tuple(float(f) for f in freqs)
    assert design.sos.shape == (3, 6)


def test_one_frequency_gives_exactly_the_notch_sections():
    one, single = multi_notch([50], 30, 1000), notch(50, 30, 1000)
    assert np.array_equal(one.sos, single.sos)
    assert one.order == 2 and one.cutoff_hz == 50 and one.q == 30


def test_harmonic_series_counts_the_base():
    assert harmonic_series(50, 3, 1000) == (50.0, 100.0, 150.0)
    assert harmonic_series(60, 1, 1000) == (60.0,)
    assert harmonic_series(50, np.int64(2), 1000) == (50.0, 100.0)
    assert multi_notch(harmonic_series(50, 3, 1000), 30, 1000).notches_hz == (50.0, 100.0, 150.0)


@pytest.mark.parametrize("freqs", SETS)
def test_gain_is_one_at_dc_and_nyquist_and_zero_at_the_tones(freqs):
    design = multi_notch(freqs, 30, 1000)
    probes = [0.0, *freqs, 500.0]
    _, h = signal.sosfreqz(design.sos, worN=2 * np.pi * np.array(probes) / 1000)
    assert abs(h[0]) == pytest.approx(1.0, abs=1e-9)
    assert abs(h[-1]) == pytest.approx(1.0, abs=1e-9)
    assert np.all(np.abs(h[1:-1]) < 1e-9)


@pytest.mark.parametrize("freqs", SETS)
def test_closed_form_gain_matches_the_cascade(freqs):
    design = multi_notch(freqs, 30, 1000)
    probes = np.linspace(0.0, 500.0, 997)
    _, h = signal.sosfreqz(design.sos, worN=2 * np.pi * probes / 1000)
    assert np.max(np.abs(np.abs(h) - closed_form_gain(freqs, 30, 1000, probes))) < 1e-9


def test_old_notch_description_is_unchanged():
    assert notch(50, 30, 1000).describe() == "Notch, frequency 50 Hz, Q 30, sampling 1000 Hz"
    assert notch(50, 30, 1000).tones_hz == (50.0,)
    assert notch(50, 30, 1000).notches_hz is None


def test_filters_without_a_tone_have_no_tones():
    from filter2c import butterworth_lowpass
    assert butterworth_lowpass(4, 40, 1000).tones_hz == ()


def test_new_names_are_exported_and_old_imports_still_work():
    assert {"multi_notch", "harmonic_series"} <= set(filter2c.__all__)
    from filter2c import notch as n, generate_header as g  # noqa: F401
    assert filter2c.__version__ == "0.2.0"


def test_old_positional_construction_still_works():
    sos = np.array([[1.0, 0.0, 0.0, 1.0, -0.5, 0.1]])
    old_style = FilterDesign("Notch", 2, 1000.0, 50.0, sos, 30.0)
    assert old_style.notches_hz is None and old_style.tones_hz == (50.0,)
    assert old_style.describe() == "Notch, frequency 50 Hz, Q 30, sampling 1000 Hz"
    band = FilterDesign("Butterworth band-pass", 2, 250.0, 0.5, sos, None, 40.0)
    assert band.tones_hz == () and "passband" in band.describe()


# ------------------------------------------------------------------ design: edge and failure

@pytest.mark.parametrize(
    "freqs",
    [[], [0], [-5], [50, 0], [float("nan")], [float("inf")], [500], [50, 500], [50, 600],
     [50, 50], [50, 100, 50.0000001], [50, 100, 100], list(range(10, 100, 10))],
    ids=["empty", "zero", "negative", "zero in list", "nan", "inf", "exactly fs/2", "fs/2 in list",
         "above", "duplicate", "duplicate 1e-7 apart", "duplicate later", "nine tones"],
)
def test_bad_frequency_lists_are_rejected(freqs):
    with pytest.raises(ValueError):
        multi_notch(freqs, 30, 1000)


@pytest.mark.parametrize("q", [0, 0.1, 1000, float("nan"), float("inf"), -3])
def test_bad_q_is_rejected(q):
    with pytest.raises(ValueError):
        multi_notch([50, 100], q, 1000)


@pytest.mark.parametrize("fs", [0, -1, float("inf"), float("nan")])
def test_bad_sampling_rate_is_rejected(fs):
    with pytest.raises(ValueError):
        multi_notch([50, 100], 30, fs)


@pytest.mark.parametrize("freqs", [["a"], [None], "50,100", "50", b"50", 50, [[50, 100]]],
                         ids=["letter", "None", "string", "short string", "bytes", "number",
                              "nested list"])
def test_non_numeric_frequencies_are_rejected(freqs):
    with pytest.raises(ValueError):
        multi_notch(freqs, 30, 1000)


def test_the_message_names_the_offending_tone():
    with pytest.raises(ValueError, match=r"600"):
        multi_notch([50, 600], 30, 1000)
    with pytest.raises(ValueError, match=r"frequency 2"):
        multi_notch([50, 600], 30, 1000)


@pytest.mark.parametrize("count", [0, -1, 1.5, True, "3", None, 9])
def test_harmonic_series_rejects_bad_counts(count):
    with pytest.raises(ValueError):
        harmonic_series(50, count, 1000)


def test_a_harmonic_at_or_above_nyquist_is_named():
    with pytest.raises(ValueError, match=r"harmonic 2 \(500 Hz\)"):
        harmonic_series(250, 2, 1000)
    with pytest.raises(ValueError, match=r"harmonic 3 \(600 Hz\)"):
        harmonic_series(200, 3, 1000)


@pytest.mark.parametrize("base, fs", [(0, 1000), (-50, 1000), (float("nan"), 1000),
                                      (500, 1000), (50, 0), (50, float("inf"))])
def test_harmonic_series_rejects_bad_base_or_rate(base, fs):
    with pytest.raises(ValueError):
        harmonic_series(base, 2, fs)


def test_overlapping_bands_warn_and_still_design():
    with pytest.warns(UserWarning, match="overlap"):
        design = multi_notch([50, 51], 30, 1000)
    assert design.sections == 2
    with pytest.warns(UserWarning, match="overlap"):
        multi_notch([50, 100, 150], 2, 1000)  # a very low Q makes wide, overlapping bands


def test_overlap_warning_names_half_widths_not_widths():
    with pytest.warns(UserWarning, match="half-widths") as record:
        multi_notch([50, 51], 30, 1000)
    assert "widths add up" not in str(record[0].message).replace("half-widths", "")


@pytest.mark.parametrize("freqs", [[True], [50, True], [False, 100], (50, np.bool_(True))])
def test_multi_notch_rejects_boolean_frequencies(freqs):
    with pytest.raises(ValueError):
        multi_notch(freqs, 30, 1000)


@pytest.mark.parametrize("freqs", [(50, 100, 150), (60, 120, 180), (50, 53)])
def test_separated_tones_do_not_warn(freqs):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        multi_notch(freqs, 30, 1000)


def test_eight_tones_pass_and_nine_do_not():
    design = multi_notch([40 * k for k in range(1, MAX_NOTCHES + 1)], 30, 1000)
    assert design.sections == MAX_NOTCHES == 8 and design.order == 16
    with pytest.raises(ValueError, match="at most 8"):
        multi_notch([40 * k for k in range(1, MAX_NOTCHES + 2)], 30, 1000)


def test_lowest_frequency_and_lowest_q_edge():
    design = multi_notch([1.0], 0.5, 1000)
    assert design.notches_hz == (1.0,)
    assert np.all(np.isfinite(design.sos))
    assert check_stability(design).stable


def test_high_q_at_low_frequency_is_stable_in_float_and_double():
    design = multi_notch([1, 2, 3], 100, 1000)
    for precision in PRECISIONS:
        assert check_stability(design, precision).stable


# ------------------------------------------------------------------ verification (compiled C)

@needs_compiler
@pytest.mark.parametrize("freqs", SETS)
@pytest.mark.parametrize("precision", PRECISIONS)
def test_c_code_matches_scipy(freqs, precision):
    design = multi_notch(freqs, 30, 1000)
    header = generate_header(design, "hum3", precision)
    result = compare_with_scipy(design, header, runtime_header(), "hum3",
                                tones_hz=design.tones_hz, precision=precision)
    assert result.passed
    # measured here: float 5.6e-06 and 6.0e-06, double 0.0
    assert result.relative_error < (2e-5 if precision == "float" else 1e-12)


@needs_compiler
@pytest.mark.parametrize("freqs", SETS)
@pytest.mark.parametrize("precision", PRECISIONS)
def test_every_tone_is_removed_by_the_c_code(freqs, precision):
    design = multi_notch(freqs, 30, 1000)
    header = generate_header(design, "hum3", precision)
    results = measure_attenuations(design, header, runtime_header(), "hum3", precision=precision)
    assert [r.frequency_hz for r in results] == [float(f) for f in freqs]
    assert len(results) == 3 and all(r.passed for r in results)
    # measured here: float 98 to 127 dB, double 232 to 240 dB (the measurement floor)
    assert min(r.attenuation_db for r in results) > (90 if precision == "float" else 200)


@needs_compiler
@pytest.mark.parametrize("precision", PRECISIONS)
def test_the_eight_example_tones_verify_in_c(precision):
    design = multi_notch(HUM8, 30, 1000)
    header = generate_header(design, "hum8", precision)
    result = compare_with_scipy(design, header, runtime_header(), "hum8",
                                tones_hz=design.tones_hz, precision=precision)
    assert result.passed
    results = measure_attenuations(design, header, runtime_header(), "hum8", precision=precision)
    assert [r.frequency_hz for r in results] == [float(f) for f in HUM8]
    assert all(r.passed for r in results)


@needs_compiler
@pytest.mark.parametrize("precision, tolerance", [("float", 1e-5), ("double", 1e-9)])
def test_compiled_passband_gain_equals_the_closed_form(precision, tolerance):
    """Measured here: largest difference 2e-6 in float and 4e-13 in double."""
    design = multi_notch((50, 100, 150), 30, 1000)
    header = generate_header(design, "hum3", precision)
    for probe in (25, 40, 200, 250):
        n = np.arange(6000)
        x = np.sin(2 * np.pi * probe * n / 1000)
        if precision == "float":
            x = x.astype(np.float32)
        y = run_c_filter(header, runtime_header(), "hum3", x, precision=precision)[4000:]
        w = 2 * np.pi * probe * n[4000:] / 1000
        gain = 2 / y.size * np.hypot(np.sum(y * np.cos(w)), np.sum(y * np.sin(w)))
        expected = float(closed_form_gain((50, 100, 150), 30, 1000, probe))
        assert abs(gain - expected) < tolerance, probe
        assert 0.95 < gain < 1.0


@needs_compiler
def test_a_wrong_coefficient_in_one_section_fails_only_that_tone():
    design = multi_notch((50, 100, 150), 30, 1000)
    broken = design.sos.copy()
    broken[1, 1] *= 1.05  # b1 of the 100 Hz section, 5 % off
    wrong = FilterDesign("Multi-notch", 6, 1000.0, 50.0, broken, q=30.0,
                         notches_hz=design.notches_hz)
    results = measure_attenuations(design, generate_header(wrong, "hum3"), runtime_header(), "hum3")
    assert [r.passed for r in results] == [True, False, True]  # measured: 101, -16, 139 dB


def test_unstable_design_is_refused():
    bad = FilterDesign("bad", 4, 1000.0, 50.0,
                       np.array([[1.0, 0.0, 0.0, 1.0, -2.5, 1.2]] * 2), q=30.0,
                       notches_hz=(50.0, 100.0))
    with pytest.raises(VerificationError):
        measure_attenuations(bad, "", "", "n")


def test_a_design_without_tones_raises():
    from filter2c import butterworth_lowpass
    with pytest.raises(VerificationError, match="no frequency"):
        measure_attenuations(butterworth_lowpass(4, 40, 1000), "", "", "n")


# ------------------------------------------------------------------ command line

def run(argv):
    """Run the command line and return its exit code (argparse errors also become codes)."""
    try:
        return main(argv)
    except SystemExit as exit_:
        return exit_.code


def base_args(out, *extra):
    return ["multi-notch", "--q", "30", "--fs", "1000", "--name", "hum3", "-o", str(out), *extra]


@needs_compiler
@pytest.mark.parametrize("precision", PRECISIONS)
def test_cli_verify_prints_one_line_per_tone(tmp_path, capsys, precision):
    out = tmp_path / "hum3.h"
    code = run(base_args(out, "--freqs", "50", "100", "150", "--verify", "--precision", precision))
    text = capsys.readouterr().out
    assert code == 0, text
    assert "PASS" in text and "FAIL" not in text
    for tone in (50, 100, 150):
        assert re.search(
            rf"Attenuation of a {tone} Hz tone by the C code: \d+ dB PASS \(required: at least 40 dB\)",
            text), text
    assert text.count("Attenuation of a") == 3
    assert ("filter2c_sos_d" in out.read_text(encoding="utf-8")) == (precision == "double")


@needs_compiler
def test_cli_impossible_attenuation_fails(tmp_path):
    code = run(base_args(tmp_path / "h.h", "--freqs", "50", "100", "150", "--verify",
                         "--min-attenuation-db", "400"))
    assert code == 1


def test_cli_freq_with_harmonics_equals_freqs(tmp_path):
    a, b = tmp_path / "a.h", tmp_path / "b.h"
    assert run(base_args(a, "--freqs", "50", "100", "150")) == 0
    assert run(base_args(b, "--freq", "50", "--harmonics", "3")) == 0
    assert a.read_text(encoding="utf-8") == b.read_text(encoding="utf-8")
    assert a.read_text(encoding="utf-8") == generate_header(
        multi_notch((50, 100, 150), 30, 1000), "hum3")


def test_cli_write_runtime_is_identical_to_the_arduino_copy(tmp_path):
    assert run(base_args(tmp_path / "hum3.h", "--freqs", "50", "100", "150",
                         "--write-runtime")) == 0
    assert (tmp_path / "filter2c.h").read_bytes() == (ROOT / "src" / "filter2c.h").read_bytes()


@pytest.mark.parametrize(
    "extra",
    [[], ["--freq", "50"], ["--harmonics", "3"],
     ["--freqs", "50", "100", "--freq", "50", "--harmonics", "2"],
     ["--freqs", "50", "100", "--harmonics", "2"], ["--freqs", "50", "100", "--freq", "50"],
     ["--freqs"], ["--freqs", "0"], ["--freqs", "-5"], ["--freqs", "500"], ["--freqs", "50", "600"],
     ["--freqs", "50", "50"], ["--freqs", "nan"], ["--freqs", "inf"],
     ["--freqs", *[str(10 * k) for k in range(1, 10)]],
     ["--freq", "50", "--harmonics", "0"], ["--freq", "50", "--harmonics", "1.5"],
     ["--freq", "50", "--harmonics", "9"], ["--freq", "400", "--harmonics", "2"],
     ["--freq", "500", "--harmonics", "1"], ["--freqs", "50", "100", "--name", "int"]],
)
def test_cli_failures_exit_2_and_write_no_file(tmp_path, extra):
    out = tmp_path / "x.h"
    argv = base_args(out, *extra)
    if "--name" in extra:
        argv = argv[:argv.index("--name")] + argv[argv.index("-o"):] + extra
    assert run(argv) == 2
    assert not out.exists()
    assert not (tmp_path / "filter2c.h").exists()


@pytest.mark.parametrize("flag, value", [("--q", "0"), ("--q", "1000"), ("--fs", "0")])
def test_cli_bad_q_or_rate_exit_2(tmp_path, flag, value):
    args = {"--q": "30", "--fs": "1000", flag: value}
    argv = ["multi-notch", "--freqs", "50", "100", "-o", str(tmp_path / "x.h")] + [
        part for kv in args.items() for part in kv]
    assert run(argv) == 2
    assert not (tmp_path / "x.h").exists()


def test_cli_overlap_warns_on_stderr_and_still_succeeds(tmp_path, capsys):
    out = tmp_path / "w.h"
    code = run(base_args(out, "--freqs", "50", "51"))
    captured = capsys.readouterr()
    assert code == 0 and out.exists()
    assert captured.err.startswith("warning:") and "overlap" in captured.err


def test_cli_separated_tones_print_no_warning(tmp_path, capsys):
    assert run(base_args(tmp_path / "w.h", "--freqs", "50", "100", "150")) == 0
    assert capsys.readouterr().err == ""


def test_cli_help_lists_multi_notch(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["--help"])
    assert stop.value.code == 0
    assert "multi-notch" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["multi-notch", "--help"])
    assert "--harmonics" in capsys.readouterr().out
    assert "multi-notch" in build_parser().format_help()


def test_notch_command_output_is_unchanged(tmp_path, capsys):
    """Golden test: the single notch command still writes the committed example byte for byte
    (line endings aside) and prints the same words."""
    out = tmp_path / "notch50.h"
    assert main(["notch", "--freq", "50", "--q", "30", "--fs", "1000", "--name", "notch50",
                 "-o", str(out), "--write-runtime"]) == 0
    committed = ROOT / "examples" / "HumNotch50Hz" / "notch50.h"
    assert out.read_bytes() == committed.read_bytes().replace(b"\r\n", b"\n")
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == (f"Wrote {out} (Notch, frequency 50 Hz, Q 30, sampling 1000 Hz, "
                        "1 section(s))")
    assert lines[1] == f"Wrote {tmp_path / 'filter2c.h'}"
    assert lines[2].startswith("Stability after rounding to float: stable (largest pole radius ")


@needs_compiler
def test_notch_verify_output_is_unchanged(tmp_path, capsys):
    assert main(["notch", "--freq", "50", "--q", "30", "--fs", "1000", "--name", "n",
                 "-o", str(tmp_path / "n.h"), "--verify"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 4
    assert re.fullmatch(r"C code against SciPy: PASS \(max error .* tolerance 1e-04, 4096 samples\)",
                        lines[2])
    assert re.fullmatch(
        r"Attenuation of a 50 Hz tone by the C code: \d+ dB PASS \(required: at least 40 dB\)",
        lines[3])


# ------------------------------------------------------------------ target-sketch and board log

def test_target_sketch_multi_notch_writes_a_folder(tmp_path, capsys):
    folder = tmp_path / "Hum3Test"
    assert run(["target-sketch", "multi-notch", "--freqs", "50", "100", "150", "--q", "30",
                "--fs", "1000", "--name", "hum3", "-o", str(folder)]) == 0
    assert sorted(p.name for p in folder.iterdir()) == sorted(
        ["Hum3Test.ino", "hum3.h", "testsignal.h", "filter2c.h", META_FILE])
    assert "Multi-notch, frequencies 50, 100, 150 Hz" in capsys.readouterr().out


def test_target_sketch_multi_notch_harmonics_form_and_double(tmp_path):
    folder = tmp_path / "Hum3Double"
    assert run(["target-sketch", "multi-notch", "--freq", "50", "--harmonics", "3", "--q", "30",
                "--fs", "1000", "--name", "hum3", "-o", str(folder), "--precision", "double"]) == 0
    assert "filter2c_sos_d" in (folder / "hum3.h").read_text(encoding="utf-8")
    assert '"precision": "double"' in (folder / META_FILE).read_text(encoding="utf-8")


def test_target_sketch_multi_notch_rejects_live(tmp_path, capsys):
    folder = tmp_path / "LiveHum"
    code = run(["target-sketch", "multi-notch", "--freqs", "50", "100", "--q", "30", "--fs",
                "1000", "--name", "hum3", "-o", str(folder), "--live"])
    assert code == 2
    assert "--live" in capsys.readouterr().err
    assert not folder.exists()


def test_target_sketch_multi_notch_bad_input_writes_nothing(tmp_path):
    folder = tmp_path / "BadHum"
    assert run(["target-sketch", "multi-notch", "--freqs", "50", "500", "--q", "30", "--fs",
                "1000", "--name", "hum3", "-o", str(folder)]) == 2
    assert not folder.exists()


def test_metadata_round_trip_and_old_metadata_still_read(tmp_path):
    import json
    from filter2c.target import _design_from_meta
    design = multi_notch([150, 50, 100], 30, 1000)
    folder = tmp_path / "Meta1"
    create_sketch(design, "hum3", folder)
    meta = json.loads((folder / META_FILE).read_text(encoding="utf-8"))
    assert meta["filter"] == "multi-notch"
    assert meta["freqs_hz"] == [50.0, 100.0, 150.0] and meta["q"] == 30.0
    rebuilt = _design_from_meta(meta)
    assert np.array_equal(rebuilt.sos, design.sos) and rebuilt.notches_hz == design.notches_hz
    old = {"filter": "notch", "freq_hz": 50.0, "q": 30.0, "fs_hz": 1000.0}
    assert np.array_equal(_design_from_meta(old).sos, notch(50, 30, 1000).sos)


def test_test_signal_holds_the_three_tones_at_about_half_amplitude(tmp_path):
    folder = tmp_path / "Tones1"
    create_sketch(multi_notch([50, 100, 150], 30, 1000), "hum3", folder)
    x = read_test_signal(folder)
    assert np.array_equal(x, make_test_signal(1000, 1024, tones_hz=(50.0, 100.0, 150.0)))
    n = np.arange(x.size)
    for tone in (50, 100, 150):
        w = 2 * np.pi * tone / 1000
        amplitude = 2 / x.size * np.hypot(np.sum(x * np.cos(w * n)), np.sum(x * np.sin(w * n)))
        assert amplitude == pytest.approx(0.5, abs=0.05), tone


@needs_cpp
@pytest.mark.parametrize("precision, limit", [("float", 1e-4), ("double", 1e-9)])
def test_pc_run_of_the_multi_notch_sketch_passes_the_board_check(tmp_path, precision, limit):
    folder = tmp_path / "Hum3Pc"
    create_sketch(multi_notch([50, 100, 150], 30, 1000), "hum3", folder, precision=precision)
    report = check_board_log(folder, run_sketch_on_pc(folder, tmp_path))
    assert report.passed and report.precision == precision
    assert report.relative_error < limit
    assert report.samples == 1024


@needs_cpp
def test_log_with_windows_line_endings_parses_and_a_missing_sample_is_rejected(tmp_path):
    folder = tmp_path / "Hum3Log"
    create_sketch(multi_notch([50, 100, 150], 30, 1000), "hum3", folder)
    log = run_sketch_on_pc(folder, tmp_path)
    assert check_board_log(folder, log.replace("\n", "\r\n")).passed
    lines = log.splitlines()
    with pytest.raises(VerificationError):
        check_board_log(folder, "\n".join(lines[:300] + lines[301:]))
    with pytest.raises(VerificationError):
        parse_board_log("\n".join(lines[:300] + lines[301:]), 1024)


# ------------------------------------------------------------------ compatibility

@needs_compiler
def test_the_frozen_0_1_0_runtime_runs_a_fresh_float_multi_notch_header():
    old_runtime = (FIXTURES / "filter2c_v0_1_0.h").read_text(encoding="utf-8")
    design = multi_notch((50, 100, 150), 30, 1000)
    result = compare_with_scipy(design, generate_header(design, "hum3"), old_runtime, "hum3",
                                tones_hz=design.tones_hz)
    assert result.passed and result.relative_error < 2e-5


def test_the_float_header_only_uses_names_the_0_1_0_runtime_defines():
    old = (FIXTURES / "filter2c_v0_1_0.h").read_text(encoding="utf-8")
    header = generate_header(multi_notch((50, 100, 150), 30, 1000), "hum3")
    used = set(re.findall(r"\b(filter2c_[a-z_]+)\b", header))
    defined = set(re.findall(r"\b(filter2c_[a-z_]+)\b", old))
    assert used <= defined
    assert "_d" not in "".join(sorted(used))


def test_the_runtime_header_was_not_changed_for_multi_notch():
    text = runtime_header()
    assert "filter2c_sos_d" in text and "multi" not in text.lower()
    assert (ROOT / "src" / "filter2c.h").read_bytes() == (
        Path(filter2c.__file__).parent / "runtime" / "filter2c.h").read_bytes()


# ------------------------------------------------------------------ committed examples

def test_committed_example_headers_are_up_to_date():
    """Numbers are compared, not bytes: SciPy's last digits can differ between platforms."""
    folder = ROOT / "examples" / "HumNotchHarmonics"
    number = re.compile(r"-?\d+\.\d+(?:e[-+]?\d+)?f")
    for name, design in (("hum3", multi_notch([50, 100, 150], 30, 1000)),
                         ("hum8", multi_notch(HUM8, 30, 1000))):
        mine = (folder / f"{name}.h").read_text(encoding="utf-8").replace("\r\n", "\n")
        fresh = generate_header(design, name)
        assert number.sub("N", mine) == number.sub("N", fresh), name
        for x, y in zip(number.findall(mine), number.findall(fresh)):
            assert float(x[:-1]) == pytest.approx(float(y[:-1]), rel=1e-6, abs=1e-9)
    assert (folder / "filter2c.h").read_bytes() == (ROOT / "src" / "filter2c.h").read_bytes()
    assert sorted(p.name for p in folder.glob("*.h")) == ["filter2c.h", "hum3.h", "hum8.h"]


def test_the_harmonics_example_contains_the_commands_and_the_three_lines():
    text = (ROOT / "examples" / "HumNotchHarmonics" / "HumNotchHarmonics.ino").read_text(
        encoding="utf-8").replace("\r\n", "\n")
    assert ("filter2c multi-notch --freq 50 --harmonics 3 --q 30 --fs 1000 --name hum3 "
            "-o hum3.h --write-runtime") in text
    assert ("filter2c multi-notch --freqs 50 100 150 200 250 300 350 450 --q 30 --fs 1000 "
            "--name hum8 -o hum8.h --write-runtime") in text
    # The sketch must say, in plain words, what has and has not been run on a board.
    assert "this raw/hum3/hum8 version has not been run on a board yet" in text
    assert "That variant was checked on the PC only and has not been run on a board." in text
    assert "60, 120 and 180" in text
    assert "clipped into a near-square wave" in text.replace("\n * ", " ")
    assert '"raw:"' in text and '",hum3:"' in text and '",hum8:"' in text
    assert "notch50" not in text
    assert "921600" in text


@needs_cpp
def test_harmonics_sketch_runs_one_sample_and_prints_the_plotter_format(tmp_path):
    import shutil
    import subprocess
    from test_target import ARDUINO_STUB
    folder = ROOT / "examples" / "HumNotchHarmonics"
    gpp = shutil.which("g++") or shutil.which("clang++")
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "Arduino.h").write_text(ARDUINO_STUB, newline="\n")
    main_cpp = tmp_path / "main.cpp"
    main_cpp.write_text(
        f'#include "{(folder / "HumNotchHarmonics.ino").as_posix()}"\n'
        "int main() { setup(); loop(); return 0; }\n", newline="\n")
    exe = tmp_path / "hum.exe"
    build = subprocess.run(
        [gpp, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", str(stub), "-I", str(folder),
         str(main_cpp), "-o", str(exe)], capture_output=True, text=True)
    assert build.returncode == 0, build.stderr
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout
    assert re.fullmatch(r"raw:-?[0-9.]+,hum3:-?[0-9.]+,hum8:-?[0-9.]+\n", out), out


def test_the_multi_notch_selftest_example_matches_the_tool(tmp_path):
    fresh = tmp_path / "ESP32SelfTestMultiNotch"
    create_sketch(multi_notch([50, 100, 150], 30, 1000), "hum3", fresh)
    committed = ROOT / "examples" / "ESP32SelfTestMultiNotch"
    assert sorted(p.name for p in committed.iterdir()) == sorted(p.name for p in fresh.iterdir())
    number = re.compile(r"-?\d+\.\d+(?:e[-+]?\d+)?f?")
    for path in fresh.iterdir():
        mine = (committed / path.name).read_text(encoding="utf-8").replace("\r\n", "\n")
        theirs = path.read_text(encoding="utf-8")
        if path.name == "hum3.h":
            assert number.sub("N", mine) == number.sub("N", theirs)
            for x, y in zip(number.findall(mine), number.findall(theirs)):
                assert float(x.rstrip("f")) == pytest.approx(float(y.rstrip("f")), rel=1e-6, abs=1e-9)
        else:
            assert mine == theirs, path.name
    assert (committed / "filter2c.h").read_bytes() == (ROOT / "src" / "filter2c.h").read_bytes()
