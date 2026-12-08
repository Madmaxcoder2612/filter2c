"""Extra tests for release 0.3.0 (multi-notch), written by the tester to close gaps in
test_multi_notch.py: compatibility with 0.2.0 files, unchanged output of the old commands,
wider design ranges verified on compiled C code, the command line end to end, paths with
spaces, repeatability and clean failure.
"""
import re
import warnings

import numpy as np
import pytest

from filter2c import (
    FilterDesign,
    butterworth_bandpass,
    generate_header,
    harmonic_series,
    multi_notch,
    notch,
    runtime_header,
)
from filter2c.cli import main
from filter2c.target import META_FILE, create_sketch
from filter2c.verify import (
    check_stability,
    compare_with_scipy,
    find_compiler,
    measure_attenuations,
)
from test_multi_notch import FIXTURES, PRECISIONS, closed_form_gain, run
from test_target import needs_cpp, run_sketch_on_pc

needs_compiler = pytest.mark.skipif(find_compiler() is None, reason="no C compiler available")


# ------------------------------------------------------------------ 0.2.0 files keep working

@needs_compiler
def test_headers_made_by_0_2_0_still_work_with_the_current_runtime():
    """A float notch header and a double band-pass header from the 0.2.0 release (frozen
    copies in fixtures/) must compile and match SciPy against today's runtime."""
    runtime = runtime_header()
    old_notch = (FIXTURES / "notch50_v0_2_0.h").read_text(encoding="utf-8")
    r1 = compare_with_scipy(notch(50, 30, 1000), old_notch, runtime, "notch50",
                            tones_hz=(50.0,))
    assert r1.passed and r1.relative_error < 2e-5
    old_double = (FIXTURES / "ecg1k_v0_2_0.h").read_text(encoding="utf-8")
    r2 = compare_with_scipy(butterworth_bandpass(2, 0.5, 40, 1000), old_double, runtime, "ecg1k",
                            precision="double")
    assert r2.passed and r2.relative_error < 1e-12


@needs_compiler
@pytest.mark.parametrize("precision", PRECISIONS)
def test_new_multi_notch_headers_work_with_the_frozen_0_2_0_runtime(precision):
    old_runtime = (FIXTURES / "filter2c_v0_2_0.h").read_text(encoding="utf-8")
    design = multi_notch((50, 100, 150), 30, 1000)
    header = generate_header(design, "hum3", precision)
    result = compare_with_scipy(design, header, old_runtime, "hum3",
                                tones_hz=design.tones_hz, precision=precision)
    assert result.passed
    assert all(r.passed for r in measure_attenuations(design, header, old_runtime, "hum3",
                                                      precision=precision))


def test_the_runtime_is_byte_identical_to_the_0_2_0_release():
    assert runtime_header().encode() == (FIXTURES / "filter2c_v0_2_0.h").read_bytes()


def test_old_single_notch_header_text_is_unchanged_apart_from_the_version():
    """generate_header for an old design type gives the same text as 0.2.0 did."""
    fresh = generate_header(notch(50, 30, 1000), "notch50")
    old = (FIXTURES / "notch50_v0_2_0.h").read_text(encoding="utf-8")
    number = re.compile(r"-?\d+\.\d+(?:e[-+]?\d+)?f")
    assert number.sub("N", fresh) == number.sub("N", old)
    for x, y in zip(number.findall(fresh), number.findall(old)):
        assert float(x[:-1]) == pytest.approx(float(y[:-1]), rel=1e-6, abs=1e-9)


# ------------------------------------------------------------------ old commands unchanged

def test_old_commands_print_what_0_2_0_printed(tmp_path, capsys):
    """Line formats were captured from the main branch (0.2.0) by running the same commands."""
    assert main(["butter-lowpass", "--order", "4", "--cutoff", "40", "--fs", "1000", "--name",
                 "lp", "-o", str(tmp_path / "lp.h")]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == (f"Wrote {tmp_path / 'lp.h'} "
                        "(Butterworth low-pass, order 4, cutoff 40 Hz, sampling 1000 Hz, "
                        "2 section(s))")
    assert len(lines) == 2 and lines[1].startswith("Stability after rounding to float: stable")
    assert main(["butter-lowpass", "--order", "4", "--cutoff", "40", "--fs", "1000", "--name",
                 "lp", "-o", str(tmp_path / "lp.h"), "--verify"]) == 0
    out = capsys.readouterr().out
    assert "Attenuation" not in out and "C code against SciPy: PASS" in out


@needs_compiler
def test_old_notch_double_verify_output_has_exactly_one_attenuation_line(tmp_path, capsys):
    assert main(["notch", "--freq", "50", "--q", "30", "--fs", "1000", "--name", "n", "-o",
                 str(tmp_path / "n.h"), "--precision", "double", "--verify"]) == 0
    out = capsys.readouterr().out
    assert out.count("Attenuation of a") == 1
    assert "Attenuation of a 50 Hz tone by the C code:" in out


def test_old_notch_bad_input_still_exits_2_and_writes_nothing(tmp_path, capsys):
    assert run(["notch", "--freq", "600", "--q", "30", "--fs", "1000", "--name", "n", "-o",
                str(tmp_path / "n.h")]) == 2
    assert not (tmp_path / "n.h").exists()
    assert "error" in capsys.readouterr().err.lower()


def test_old_target_sketch_notch_metadata_is_unchanged(tmp_path):
    import json
    assert main(["target-sketch", "notch", "--freq", "50", "--q", "30", "--fs", "1000", "--name",
                 "notch50", "-o", str(tmp_path / "S")]) == 0
    meta = json.loads((tmp_path / "S" / META_FILE).read_text(encoding="utf-8"))
    assert meta["filter"] == "notch" and meta["freq_hz"] == 50.0 and "freqs_hz" not in meta


# ------------------------------------------------------------------ design ranges, verified in C

@needs_compiler
@pytest.mark.parametrize("precision", PRECISIONS)
def test_eight_tones_at_2000_hz_verify_in_c(precision):
    freqs = [50 * k for k in range(1, 9)]  # 50 ... 400 Hz
    design = multi_notch(freqs, 30, 2000)
    assert design.sections == 8 and design.order == 16
    header = generate_header(design, "hum8", precision)
    assert check_stability(design, precision).stable
    result = compare_with_scipy(design, header, runtime_header(), "hum8",
                                tones_hz=design.tones_hz, precision=precision)
    assert result.passed
    results = measure_attenuations(design, header, runtime_header(), "hum8", precision=precision)
    assert [r.frequency_hz for r in results] == [float(f) for f in freqs]
    assert all(r.passed for r in results)


@needs_compiler
def test_float_60_120_180_at_500_hz_verifies_in_c():
    """180 Hz is close to the 250 Hz Nyquist limit: the float code must still do its job."""
    design = multi_notch((60, 120, 180), 30, 500)
    header = generate_header(design, "hum60")
    assert check_stability(design).stable
    result = compare_with_scipy(design, header, runtime_header(), "hum60",
                                tones_hz=design.tones_hz)
    assert result.passed
    assert all(r.passed for r in measure_attenuations(design, header, runtime_header(), "hum60"))


@needs_compiler
@pytest.mark.parametrize("precision", PRECISIONS)
def test_close_tones_warn_and_still_pass_attenuation(precision):
    with pytest.warns(UserWarning, match="overlap"):
        design = multi_notch([50.5, 49.5], 30, 1000)
    assert design.notches_hz == (49.5, 50.5)
    header = generate_header(design, "close", precision)
    results = measure_attenuations(design, header, runtime_header(), "close", precision=precision)
    assert [r.frequency_hz for r in results] == [49.5, 50.5]
    assert all(r.passed for r in results)
    assert compare_with_scipy(design, header, runtime_header(), "close",
                              tones_hz=design.tones_hz, precision=precision).passed


@needs_compiler
@pytest.mark.parametrize("precision", PRECISIONS)
@pytest.mark.parametrize("q", [0.5, 100.0])
def test_q_limits_design_and_verify_in_c(q, precision):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # Q 0.5 makes overlapping notches, that is expected
        design = multi_notch((50, 100, 150), q, 1000)
    assert design.q == q
    assert check_stability(design, precision).stable
    header = generate_header(design, "lim", precision)
    assert compare_with_scipy(design, header, runtime_header(), "lim",
                              tones_hz=design.tones_hz, precision=precision).passed
    # at Q 0.5 a notch is very wide; with the other tones the attenuation is measured at each
    # tone and must still reach the default 40 dB, because the zeros sit exactly on the tones.
    assert all(r.passed for r in measure_attenuations(design, header, runtime_header(), "lim",
                                                      precision=precision))


def test_q_just_outside_the_limits_is_rejected():
    for q in (0.4999, 100.0001):
        with pytest.raises(ValueError, match="q must be between"):
            multi_notch((50, 100), q, 1000)


def test_wide_notch_at_q_half_matches_the_closed_form():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        design = multi_notch((50, 100, 150), 0.5, 1000)
    from scipy import signal
    probes = np.linspace(0, 500, 501)
    _, h = signal.sosfreqz(design.sos, worN=2 * np.pi * probes / 1000)
    assert np.max(np.abs(np.abs(h) - closed_form_gain((50, 100, 150), 0.5, 1000, probes))) < 1e-9


# ------------------------------------------------------------------ command line, end to end

@needs_compiler
def test_cli_freq_60_harmonics_3_verifies(tmp_path, capsys):
    out = tmp_path / "hum3.h"
    code = run(["multi-notch", "--freq", "60", "--harmonics", "3", "--q", "30", "--fs", "1000",
                "--name", "hum3", "-o", str(out), "--verify"])
    text = capsys.readouterr().out
    assert code == 0, text
    assert "frequencies 60, 120, 180 Hz" in text
    for tone in (60, 120, 180):
        assert f"Attenuation of a {tone} Hz tone by the C code:" in text
    assert text.count("PASS") == 4 and "FAIL" not in text
    assert out.read_text(encoding="utf-8") == generate_header(
        multi_notch((60, 120, 180), 30, 1000), "hum3")


@needs_cpp
def test_cli_double_target_sketch_then_check_board_log(tmp_path, capsys):
    folder = tmp_path / "Hum3D"
    assert run(["target-sketch", "multi-notch", "--freqs", "50", "100", "150", "--q", "30",
                "--fs", "1000", "--name", "hum3", "-o", str(folder), "--precision", "double"]) == 0
    log = tmp_path / "board.txt"
    log.write_text(run_sketch_on_pc(folder, tmp_path), encoding="utf-8", newline="\n")
    capsys.readouterr()
    assert run(["check-board-log", str(folder), str(log)]) == 0
    text = capsys.readouterr().out
    assert "Board output against SciPy: PASS" in text and "tolerance 1e-09" in text


@needs_cpp
def test_cli_check_board_log_accepts_a_crlf_file(tmp_path, capsys):
    folder = tmp_path / "Hum3C"
    create_sketch(multi_notch((50, 100, 150), 30, 1000), "hum3", folder)
    log = tmp_path / "crlf.txt"
    log.write_bytes(run_sketch_on_pc(folder, tmp_path).replace("\n", "\r\n").encode())
    assert b"\r\n" in log.read_bytes()
    capsys.readouterr()
    assert run(["check-board-log", str(folder), str(log)]) == 0
    assert "PASS" in capsys.readouterr().out


def test_live_rejection_exit_code_is_2_with_a_clear_message_and_no_folder(tmp_path, capsys):
    folder = tmp_path / "LiveNo"
    for extra in (["--freqs", "50", "100"], ["--freq", "50", "--harmonics", "2"]):
        code = run(["target-sketch", "multi-notch", *extra, "--q", "30", "--fs", "1000", "--name",
                    "hum3", "-o", str(folder), "--live"])
        err = capsys.readouterr().err
        assert code == 2 and "--live" in err and "multi-notch" in err
        assert not folder.exists()


def test_harmonic_above_nyquist_message_names_the_harmonic_and_the_limit(tmp_path, capsys):
    out = tmp_path / "x.h"
    code = run(["multi-notch", "--freq", "200", "--harmonics", "3", "--q", "30", "--fs", "1000",
                "--name", "h", "-o", str(out)])
    err = capsys.readouterr().err
    assert code == 2 and not out.exists()
    assert "harmonic 3" in err and "600" in err and "500" in err
    assert "Traceback" not in err


def test_error_for_a_frequency_above_nyquist_names_the_frequency(tmp_path, capsys):
    out = tmp_path / "x.h"
    assert run(["multi-notch", "--freqs", "50", "750", "--q", "30", "--fs", "1000", "--name", "h",
                "-o", str(out)]) == 2
    err = capsys.readouterr().err
    assert "750" in err and "frequency 2" in err and "Traceback" not in err


@pytest.mark.parametrize("sub_command", ["target-sketch multi-notch", "multi-notch"])
def test_failure_paths_never_leave_output(tmp_path, sub_command):
    target = tmp_path / "Out"
    bad_cases = [
        ["--freqs", "50", "50"], ["--freqs", "50", "600"], ["--freq", "50"],
        ["--freq", "300", "--harmonics", "2"], ["--freqs", *[str(10 * k) for k in range(1, 10)]],
    ]
    for extra in bad_cases:
        argv = [*sub_command.split(), *extra, "--q", "30", "--fs", "1000", "--name", "hum3",
                "-o", str(target)]
        assert run(argv) == 2, extra
        assert list(tmp_path.iterdir()) == [], extra


def test_target_sketch_bad_names_leave_no_folder(tmp_path):
    for name in ("setup", "a b", "filter2c"):
        folder = tmp_path / "Bad"
        assert run(["target-sketch", "multi-notch", "--freqs", "50", "100", "--q", "30", "--fs",
                    "1000", "--name", name, "-o", str(folder)]) == 2
        assert not folder.exists()


# ------------------------------------------------------------------ repeatability, spaces

@pytest.mark.parametrize("precision", PRECISIONS)
def test_two_runs_give_identical_designs_headers_and_sketches(tmp_path, precision):
    a = multi_notch([150, 50, 100], 30, 1000)
    b = multi_notch([150, 50, 100], 30, 1000)
    assert np.array_equal(a.sos, b.sos)
    assert generate_header(a, "hum3", precision) == generate_header(b, "hum3", precision)
    for n in ("one", "two"):
        create_sketch(a, "hum3", tmp_path / n, precision=precision)
    for f in (tmp_path / "one").iterdir():
        twin = tmp_path / "two" / f.name.replace("one", "two")  # the .ino carries the folder name
        text = f.read_bytes().replace(b"one", b"two") if f.suffix == ".ino" else f.read_bytes()
        assert text == twin.read_bytes(), f.name


def test_cli_two_runs_write_identical_bytes(tmp_path):
    for n in ("a", "b"):
        assert run(["multi-notch", "--freq", "50", "--harmonics", "3", "--q", "30", "--fs", "1000",
                    "--name", "hum3", "-o", str(tmp_path / f"{n}.h")]) == 0
    assert (tmp_path / "a.h").read_bytes() == (tmp_path / "b.h").read_bytes()


def test_generated_files_use_lf_line_endings(tmp_path):
    folder = tmp_path / "Lf"
    create_sketch(multi_notch((50, 100, 150), 30, 1000), "hum3", folder)
    for f in folder.iterdir():
        assert b"\r" not in f.read_bytes(), f.name


@needs_cpp
def test_paths_with_spaces_work_end_to_end(tmp_path, capsys):
    base = tmp_path / "my folder" / "with  spaces"
    out = base / "hum 3.h"
    code = run(["multi-notch", "--freqs", "50", "100", "150", "--q", "30", "--fs", "1000",
                "--name", "hum3", "-o", str(out), "--write-runtime", "--verify"])
    assert code == 0, capsys.readouterr().out
    assert out.exists() and (base / "filter2c.h").exists()
    sketch = base / "Sketch Folder"
    assert run(["target-sketch", "multi-notch", "--freqs", "50", "100", "150", "--q", "30",
                "--fs", "1000", "--name", "hum3", "-o", str(sketch)]) == 2  # space in folder name
    assert not sketch.exists()
    good = base / "SketchFolder"
    assert run(["target-sketch", "multi-notch", "--freqs", "50", "100", "150", "--q", "30",
                "--fs", "1000", "--name", "hum3", "-o", str(good)]) == 0
    log = base / "board log.txt"
    log.write_text(run_sketch_on_pc(good, base / "work dir" if (base / "work dir").mkdir()
                                    is None else base), encoding="utf-8", newline="\n")
    capsys.readouterr()
    assert run(["check-board-log", str(good), str(log)]) == 0


# ------------------------------------------------------------------ misc API edges

def test_numpy_array_and_tuple_input_give_the_same_design():
    a = multi_notch(np.array([50.0, 100.0, 150.0]), 30, 1000)
    b = multi_notch((50, 100, 150), 30, 1000)
    assert np.array_equal(a.sos, b.sos) and a.notches_hz == b.notches_hz
    assert all(type(f) is float for f in a.notches_hz)


def test_input_list_is_not_modified():
    freqs = [150, 50, 100]
    multi_notch(freqs, 30, 1000)
    assert freqs == [150, 50, 100]


def test_harmonic_series_is_exact_for_the_nyquist_neighbour():
    assert harmonic_series(62.5, 7, 1000)[-1] == 437.5
    with pytest.raises(ValueError, match="below fs_hz / 2"):
        harmonic_series(62.5, 8, 1000)  # 8th harmonic is exactly 500 Hz = Nyquist


def test_a_design_made_by_hand_with_notches_keeps_working_in_describe():
    d = FilterDesign("X", 2, 1000.0, 50.0, np.array([[1.0, 0, 0, 1.0, 0, 0]]), 30.0, None,
                     (50.0,))
    assert "frequencies 50 Hz" in d.describe() and d.tones_hz == (50.0,)
