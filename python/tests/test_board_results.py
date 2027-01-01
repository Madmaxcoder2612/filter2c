"""Guards for the real ESP32-S3 results kept in results/.

The README quotes these runs. If the code or a sketch changes so that a saved log no
longer passes, or a committed example no longer matches what the tool generates, a
test fails and the README has to be looked at again.
"""
import re
from pathlib import Path

import pytest

from filter2c import butterworth_bandpass, butterworth_highpass, notch
from filter2c.target import check_board_log, create_sketch

ROOT = Path(__file__).resolve().parents[2]

# folder in examples/, saved log in results/, design, filter name, cycles per sample on the board
RUNS = [
    ("ESP32SelfTestEcg", "esp32-s3-ecg-bandpass-board-log.txt",
     butterworth_bandpass(2, 0.5, 40, 250), "ecg", 46.0),
    ("ESP32SelfTestHighpass", "esp32-s3-highpass-board-log.txt",
     butterworth_highpass(2, 0.5, 250), "hp", 29.0),
    ("ESP32SelfTestNotch", "esp32-s3-notch-board-log.txt",
     notch(50, 30, 1000), "notch50", 26.0),
]
IDS = [run[0] for run in RUNS]


@pytest.mark.parametrize("folder, log, design, name, cycles", RUNS, ids=IDS)
def test_saved_board_log_passes(folder, log, design, name, cycles):
    text = (ROOT / "results" / log).read_text(encoding="utf-8")
    report = check_board_log(ROOT / "examples" / folder, text)
    assert report.passed
    assert report.cpu_mhz == 240
    assert report.cycles_per_sample == pytest.approx(cycles, abs=1.0)


@pytest.mark.parametrize("folder, log, design, name, cycles", RUNS, ids=IDS)
def test_committed_example_matches_the_tool(tmp_path, folder, log, design, name, cycles):
    fresh = tmp_path / folder
    create_sketch(design, name, fresh)
    committed = ROOT / "examples" / folder
    assert sorted(p.name for p in committed.iterdir()) == sorted(p.name for p in fresh.iterdir())
    for path in fresh.iterdir():
        assert (committed / path.name).read_bytes() == path.read_bytes(), path.name
    assert (committed / "filter2c.h").read_bytes() == (ROOT / "src" / "filter2c.h").read_bytes()


def test_saved_double_board_log_passes_and_is_exact():
    """The double precision ECG band at 1 kHz, which float32 cannot do (README, Double precision).

    The error against SciPy is 0 when SciPy runs on the author's Windows PC and about 3e-13 on
    Linux, because SciPy's filter design differs in the last digit between platforms. Both are
    far below the limit of 1e-9 and far below float32's 1.8e-4.
    """
    text = (ROOT / "results" / "esp32-s3-ecg-double-board-log.txt").read_text(encoding="utf-8")
    report = check_board_log(ROOT / "examples" / "ESP32SelfTestEcgDouble", text)
    assert report.passed and report.precision == "double"
    assert report.tolerance == 1e-9
    assert report.relative_error < 1e-12
    assert report.cpu_mhz == 240
    assert report.cycles_per_sample == pytest.approx(1622.0, abs=5.0)


def test_saved_multi_notch_board_log_passes():
    """The 50, 100 and 150 Hz multi-notch in float (README, multi-notch).

    The committed example is compared with the tool in test_multi_notch.py, as numbers and not
    byte for byte, so this run is not part of RUNS.
    """
    text = (ROOT / "results" / "esp32-s3-multi-notch-board-log.txt").read_text(encoding="utf-8")
    report = check_board_log(ROOT / "examples" / "ESP32SelfTestMultiNotch", text)
    assert report.passed and report.precision == "float"
    assert report.tolerance == 1e-4
    assert report.relative_error == pytest.approx(4.55e-6, abs=2e-7)
    assert report.cpu_mhz == 240
    assert report.cycles_per_sample == pytest.approx(121.0, abs=1.0)


_NUMBER = re.compile(r"-?\d+\.\d+(?:e[-+]?\d+)?")


def test_committed_double_example_matches_the_tool(tmp_path):
    """Same files as the tool writes. Coefficients are compared as numbers: SciPy's design differs
    in the last digit between platforms, which shows in a 17 digit double but not in a float."""
    fresh = tmp_path / "ESP32SelfTestEcgDouble"
    create_sketch(butterworth_bandpass(2, 0.5, 40, 1000), "ecg1k", fresh, precision="double")
    committed = ROOT / "examples" / "ESP32SelfTestEcgDouble"
    assert sorted(p.name for p in committed.iterdir()) == sorted(p.name for p in fresh.iterdir())
    for path in fresh.iterdir():
        mine, theirs = (committed / path.name).read_text(encoding="utf-8"), path.read_text(encoding="utf-8")
        if path.name == "ecg1k.h":
            assert _NUMBER.sub("N", mine) == _NUMBER.sub("N", theirs)
            for x, y in zip(_NUMBER.findall(mine), _NUMBER.findall(theirs)):
                assert float(x) == pytest.approx(float(y), rel=1e-12, abs=1e-15)
        else:
            assert mine == theirs, path.name
