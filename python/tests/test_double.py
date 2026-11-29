"""Tests for the double precision output (new in 0.2.0) and for compatibility with 0.1.0."""
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from scipy import signal

from filter2c import (
    butterworth_bandpass,
    butterworth_lowpass,
    generate_header,
    notch,
    runtime_header,
)
from filter2c.cli import main
from filter2c.verify import (
    DEFAULT_TOLERANCE,
    DEFAULT_TOLERANCE_DOUBLE,
    VerificationError,
    check_stability,
    compare_with_scipy,
    find_compiler,
    make_test_signal,
    measure_attenuation,
    run_c_filter,
)

needs_compiler = pytest.mark.skipif(find_compiler() is None, reason="no C compiler available")
FIXTURES = Path(__file__).parent / "fixtures"


def ecg_1khz():
    """The case that float32 cannot do: ECG band 0.5 to 40 Hz sampled at 1 kHz."""
    return butterworth_bandpass(2, 0.5, 40, 1000)


# ---------------------------------------------------------------- code generation

def test_default_precision_is_float_and_unchanged():
    design = butterworth_lowpass(4, 40, 1000)
    assert generate_header(design, "lp40") == generate_header(design, "lp40", precision="float")
    text = generate_header(design, "lp40")
    assert "filter2c_sos_d" not in text and "float (32 bit)" in text


def test_double_header_uses_the_double_types():
    text = generate_header(ecg_1khz(), "ecg", precision="double")
    assert "static const filter2c_section_d ecg_sections" in text
    assert "static double ecg_state[" in text
    assert "static const filter2c_sos_d ecg = " in text
    assert "filter2c_process_d(&ecg, x)" in text
    assert "double (64 bit)" in text
    assert "filter2c_section ecg" not in text  # no float types leak in


def test_double_coefficients_are_written_exactly():
    design = ecg_1khz()
    text = generate_header(design, "ecg", precision="double")
    table = text.split("ecg_sections[ECG_SECTIONS] = {")[1].split("};")[0]
    numbers = [float(v) for v in re.findall(r"-?\d+\.?\d*(?:[eE][-+]?\d+)?", table)]
    expected = design.sos[:, [0, 1, 2, 4, 5]].ravel()
    assert len(numbers) == expected.size
    assert numbers == [float(v) for v in expected]  # bit for bit, no rounding to float32
    assert "f," not in table and "f\n" not in table  # no float suffix


def test_unknown_precision_is_rejected():
    with pytest.raises(ValueError, match="precision"):
        generate_header(butterworth_lowpass(2, 40, 1000), "lp", precision="half")


def test_double_literal_must_be_finite():
    design = butterworth_lowpass(2, 40, 1000)
    bad = type(design)(**{**design.__dict__, "sos": design.sos * np.array([[np.inf, 1, 1, 1, 1, 1]])})
    with pytest.raises(ValueError):
        generate_header(bad, "lp", precision="double")


# ---------------------------------------------------------------- the runtime

def test_runtime_has_both_apis_and_float_is_untouched():
    runtime = runtime_header()
    for word in ("filter2c_section_d", "filter2c_sos_d", "filter2c_reset_d", "filter2c_process_d"):
        assert word in runtime
    # the original float API is still there with the same names
    for word in ("filter2c_section;", "filter2c_sos;", "filter2c_reset(", "filter2c_process("):
        assert word in runtime


# ---------------------------------------------------------------- verification

def test_stability_double_uses_unrounded_coefficients():
    design = ecg_1khz()
    single = check_stability(design)
    double = check_stability(design, precision="double")
    assert double.stable and single.stable
    # rounding to float32 moves the poles; double does not (to within root finding noise)
    assert abs(double.max_pole_radius - single.max_pole_radius) > 1e-9
    exact = max(abs(np.roots([1.0, a1, a2])).max() for *_, a1, a2 in design.sos[:, [0, 1, 2, 3, 4, 5]])
    assert double.max_pole_radius == pytest.approx(exact, abs=1e-15)


@needs_compiler
def test_ecg_band_at_1khz_fails_in_float_and_passes_in_double():
    design = ecg_1khz()
    runtime = runtime_header()
    single = compare_with_scipy(design, generate_header(design, "ecg"), runtime, "ecg")
    assert not single.passed  # the documented float32 limit
    double = compare_with_scipy(
        design, generate_header(design, "ecg", precision="double"), runtime, "ecg",
        precision="double",
    )
    assert double.passed
    assert double.tolerance == DEFAULT_TOLERANCE_DOUBLE
    assert double.relative_error < 1e-10  # in practice about 1e-13
    assert double.relative_error < single.relative_error * 1e-4


@needs_compiler
@pytest.mark.parametrize("fs", [250, 500, 1000, 4000])
def test_double_matches_scipy_at_several_rates(fs):
    design = butterworth_bandpass(2, 0.5, 40, fs)
    result = compare_with_scipy(
        design, generate_header(design, "f", precision="double"), runtime_header(), "f",
        precision="double",
    )
    assert result.passed, result


@needs_compiler
def test_double_verification_catches_a_wrong_coefficient():
    design = butterworth_lowpass(4, 40, 1000)
    wrong = type(design)(**{**design.__dict__, "sos": design.sos * 1.0})
    wrong.sos[0, 4] += 1e-6  # a tiny coefficient error that float tolerance would hide
    runtime = runtime_header()
    header = generate_header(wrong, "lp", precision="double")
    # compare against the CORRECT design
    result = compare_with_scipy(design, header, runtime, "lp", precision="double")
    assert not result.passed


@needs_compiler
def test_double_notch_attenuation():
    design = notch(50, 30, 1000)
    result = measure_attenuation(
        design, generate_header(design, "n", precision="double"), runtime_header(), "n",
        precision="double",
    )
    assert result.passed
    assert result.attenuation_db > 150  # float32 manages about 98 dB; double goes far beyond


@needs_compiler
def test_double_input_is_read_exactly():
    design = butterworth_lowpass(2, 40, 1000)
    x = make_test_signal(1000, 64)
    y = run_c_filter(
        generate_header(design, "lp", precision="double"), runtime_header(), "lp", x,
        precision="double",
    )
    reference = signal.sosfilt(design.sos, x.astype(np.float64))
    assert np.max(np.abs(y - reference)) < 1e-12


def test_precision_must_be_valid_in_verification():
    design = butterworth_lowpass(2, 40, 1000)
    with pytest.raises(ValueError, match="precision"):
        check_stability(design, precision="quad")


# ---------------------------------------------------------------- compatibility with 0.1.0

@needs_compiler
def test_header_made_by_0_1_0_still_works_with_the_current_runtime(tmp_path):
    """People keep an old generated header next to a newer filter2c.h: that must keep working."""
    design = butterworth_lowpass(4, 40, 1000)
    old_header = (FIXTURES / "lp40_v0_1_0.h").read_text(encoding="utf-8")
    result = compare_with_scipy(design, old_header, runtime_header(), "lp40")
    assert result.passed
    assert result.relative_error < 1e-5


def test_the_0_1_0_runtime_api_survives():
    """Every name that the 0.1.0 runtime defined is still defined with the same meaning."""
    old = (FIXTURES / "filter2c_v0_1_0.h").read_text(encoding="utf-8")
    new = runtime_header()
    names = set(re.findall(r"\b(filter2c_[a-z_]+)\b", old))
    assert {"filter2c_section", "filter2c_sos", "filter2c_reset", "filter2c_process"} <= names
    for name in names:
        assert name in new
    # the float section struct is byte for byte the same as before
    block = re.search(r"typedef struct \{\n    float b0.*?\} filter2c_section;", old, re.S).group(0)
    assert block in new


# ---------------------------------------------------------------- command line

@needs_compiler
def test_cli_double_precision_verifies(tmp_path, capsys):
    out = tmp_path / "ecg.h"
    code = main([
        "butter-bandpass", "--order", "2", "--low", "0.5", "--high", "40", "--fs", "1000",
        "--name", "ecg", "--precision", "double", "-o", str(out), "--write-runtime", "--verify",
    ])
    text = capsys.readouterr().out
    assert code == 0, text
    assert "double" in text and "PASS" in text
    assert "filter2c_sos_d" in out.read_text(encoding="utf-8")


@needs_compiler
def test_cli_float_still_fails_the_ecg_band_at_1khz(tmp_path, capsys):
    code = main([
        "butter-bandpass", "--order", "2", "--low", "0.5", "--high", "40", "--fs", "1000",
        "--name", "ecg", "-o", str(tmp_path / "ecg.h"), "--verify",
    ])
    captured = capsys.readouterr()
    assert code == 1
    assert "FAIL" in captured.out
    assert "--precision double" in captured.err  # the hint now points at the fix


def test_cli_rejects_a_bad_precision(tmp_path, capsys):
    with pytest.raises(SystemExit):
        main(["butter-lowpass", "--order", "2", "--cutoff", "40", "--fs", "1000",
              "--precision", "half", "-o", str(tmp_path / "x.h")])


def test_cli_default_tolerances():
    assert DEFAULT_TOLERANCE == 1e-4 and DEFAULT_TOLERANCE_DOUBLE == 1e-9


@pytest.mark.skipif(shutil.which("g++") is None, reason="no C++ compiler available")
def test_double_header_compiles_as_cpp(tmp_path):
    design = ecg_1khz()
    (tmp_path / "ecg.h").write_text(generate_header(design, "ecg", precision="double"), newline="\n")
    (tmp_path / "filter2c.h").write_text(runtime_header(), newline="\n")
    (tmp_path / "main.cpp").write_text(
        '#include "ecg.h"\nint main() { filter2c_reset_d(&ecg); '
        "return filter2c_process_d(&ecg, 0.0) == 0.0 ? 0 : 1; }\n", newline="\n")
    build = subprocess.run(
        ["g++", "-std=c++11", "-Wall", "-Wextra", "-pedantic", "-Werror", "-I", str(tmp_path),
         str(tmp_path / "main.cpp"), "-o", str(tmp_path / "t.exe")],
        capture_output=True, text=True)
    assert build.returncode == 0, build.stderr
    assert subprocess.run([str(tmp_path / "t.exe")]).returncode == 0


# ---------------------------------------------------------------- the on-board self-test

from filter2c.target import META_FILE, check_board_log, create_sketch  # noqa: E402
from test_target import needs_cpp, run_sketch_on_pc  # noqa: E402


def test_double_sketch_uses_the_double_functions(tmp_path):
    sketch = tmp_path / "EcgDouble"
    create_sketch(ecg_1khz(), "ecg", sketch, precision="double")
    ino = (sketch / "EcgDouble.ino").read_text(encoding="utf-8")
    assert "filter2c_reset_d(&ecg)" in ino and "filter2c_process_d(&ecg" in ino
    assert "static double f2c_output" in ino and "%.17g" in ino and "(double precision)" in ino
    assert '"precision": "double"' in (sketch / META_FILE).read_text(encoding="utf-8")


def test_float_sketch_has_no_precision_entry_and_is_unchanged(tmp_path):
    sketch = tmp_path / "EcgFloat"
    create_sketch(ecg_1khz(), "ecg", sketch)
    assert "precision" not in (sketch / META_FILE).read_text(encoding="utf-8")
    ino = (sketch / "EcgFloat.ino").read_text(encoding="utf-8")
    assert "static float f2c_output" in ino and "%.9g" in ino and "_d(" not in ino


def test_sketch_rejects_a_bad_precision(tmp_path):
    with pytest.raises(ValueError, match="precision"):
        create_sketch(ecg_1khz(), "ecg", tmp_path / "S", precision="half")


@needs_cpp
def test_double_sketch_runs_and_the_board_check_passes(tmp_path):
    """Run the sketch on the PC with an Arduino stand-in, then read its output like a board log."""
    sketch = tmp_path / "EcgDouble"
    create_sketch(ecg_1khz(), "ecg", sketch, precision="double")
    output = run_sketch_on_pc(sketch, tmp_path)
    report = check_board_log(sketch, output)
    assert report.passed and report.precision == "double"
    assert report.tolerance == DEFAULT_TOLERANCE_DOUBLE
    assert report.relative_error < 1e-10


@needs_cpp
def test_float_sketch_is_far_less_accurate_than_the_double_one(tmp_path):
    """On the 1024 sample board signal float32 only just passes at 1 kHz; double is far better."""
    single, double = tmp_path / "EcgFloat", tmp_path / "EcgDouble"
    create_sketch(ecg_1khz(), "ecg", single)
    create_sketch(ecg_1khz(), "ecg", double, precision="double")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    r32 = check_board_log(single, run_sketch_on_pc(single, tmp_path / "a"))
    r64 = check_board_log(double, run_sketch_on_pc(double, tmp_path / "b"))
    assert r32.precision == "float" and r64.precision == "double"
    assert r32.relative_error > 1e-5          # float32 is at its limit here
    assert r64.relative_error < r32.relative_error * 1e-4


def test_cli_live_sketch_refuses_double(tmp_path, capsys):
    code = main(["target-sketch", "butter-lowpass", "--order", "2", "--cutoff", "40", "--fs",
                 "1000", "--precision", "double", "--live", "-o", str(tmp_path / "L")])
    assert code == 2 and "float" in capsys.readouterr().err


def test_cli_target_sketch_double(tmp_path, capsys):
    code = main(["target-sketch", "butter-bandpass", "--order", "2", "--low", "0.5", "--high",
                 "40", "--fs", "1000", "--name", "ecg", "--precision", "double",
                 "-o", str(tmp_path / "Ecg1k")])
    assert code == 0, capsys.readouterr().err
    assert (tmp_path / "Ecg1k" / "ecg.h").read_text(encoding="utf-8").count("filter2c_sos_d") >= 1
