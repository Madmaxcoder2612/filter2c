"""FUNCTIONALITY.md must say what the code and the saved board logs say.

Most numbers and names are read from the document and compared with their source. Some
tests check only the behaviour that the document describes. A set of negative tests changes
a copy of the document and expects the same check to fail.

This test does not replace reading the document statement by statement before a release
(docs/releasing.md): it covers facts that can be compared by a program.
"""
import argparse
import json
import math
import re
from pathlib import Path

import numpy as np
import pytest
from scipy import signal

import filter2c
from filter2c import (butterworth_bandpass, butterworth_highpass, butterworth_lowpass, cli, design,
                      generate_header, live, runtime_header, target, verify)
from filter2c.verify import DEFAULT_MIN_ATTENUATION_DB, compare_with_scipy, find_compiler

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "FUNCTIONALITY.md"

needs_compiler = pytest.mark.skipif(find_compiler() is None, reason="no C compiler available")

_NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
                 "ten", "eleven", "twelve"]

# Any valid input for each filter command, only used to ask the code what the filter is called.
# These are not facts from the document. A new command without an entry makes the test fail.
_SAMPLE_ARGS = {
    "butter-lowpass": ["--order", "2", "--cutoff", "10", "--fs", "1000"],
    "butter-highpass": ["--order", "2", "--cutoff", "10", "--fs", "1000"],
    "butter-bandpass": ["--order", "2", "--low", "10", "--high", "20", "--fs", "1000"],
    "notch": ["--freq", "50", "--q", "10", "--fs", "1000"],
    "multi-notch": ["--freqs", "50", "100", "--q", "10", "--fs", "1000"],
}

_VERSION = r"Describes version (\d+\.\d+\.\d+)"
_MAX_ORDER = r"The limit is (\d+)"
_Q_RANGE = r"\*\*Q:\*\*[^\n]*?from (\d+(?:\.\d+)?) to (\d+(?:\.\d+)?)"
_MAX_NOTCHES = r"up to (\d+) chosen frequencies"
_TYPE_COUNT = r"only the (\w+) types"
_SPEED = (r"at (\d+) MHz, the (\w+) float self-tests took "
          r"(\d+\.\d+) to (\d+\.\d+) microseconds")
_SLOWER = r"about (\d+) times"
_ECG = (r"the (\d+(?:\.\d+)?) to (\d+(?:\.\d+)?) Hz band-pass of order (\d+) per edge "
        r"at (\d+) Hz sampling")
_ECG_TABLE = r"an ECG band, (\d+(?:\.\d+)?) to (\d+(?:\.\d+)?) Hz"
_UNO = r"(\w+) of the examples also compile for the Arduino UNO R4 WiFi"
_ESP32_SKETCH = r"An Arduino sketch for (ESP32) boards"
_CUTOFF_LEVEL = r"about (\d+) % \((-\d+) dB\)"
_PER_EDGE = r"For a band-pass it counts per edge"
_NO_DEPENDENCIES = r"other libraries or dynamic memory\?\*\* (\w+)\."
_LICENCE = r"What is the licence\?\*\* (\w+)\."
_SECTIONS = (r"one per (\w+) orders \(rounded up\) for low-pass and high-pass, "
             r"(\w+) per order for band-pass")
_ATTENUATION = r"at least (\d+(?:\.\d+)?) dB \((\d+) times in amplitude\) weaker"
_FILTER_TYPE_COUNT_AGAIN = r"makes only the (\w+) filter types above"
_FLOAT_RATE = r"float filter of the same band and order, which was run at (\d+) Hz"
_DOUBLE_LOGS = r"Double precision has been run on the board for (\w+) filter only"
_LIVE_PINS = r"On ESP32 boards it uses GPIO(\d+) and GPIO(\d+), on other boards D(\d+) and A(\d+)"
_COMPILERS = r"For `--verify` you need (\w+), (\w+) or (\w+)\."
_LIVE_LIMIT = r"live check is float only and not available for multi-notch"
_NO_SKETCH_CHECK = r"`target-sketch`, does not run this check"
_LIVE_RUN = r"Only a (\d+) Hz (low-pass|high-pass) version has been run"
_LIVE_RUN_LIMIT = r"Only a (\d+) Hz (low-pass|high-pass) live sketch has been run"


def doc_text() -> str:
    return DOC.read_text(encoding="utf-8")


def _fact(doc: str, pattern: str) -> tuple:
    """The groups of the only place in the document that matches ``pattern``."""
    found = list(re.finditer(pattern, doc))
    assert len(found) == 1, f"expected exactly one match of {pattern!r}, found {len(found)}"
    return found[0].groups()


def _count(word: str) -> int:
    assert word.lower() in _NUMBER_WORDS, f"{word!r} is not a number word"
    return _NUMBER_WORDS.index(word.lower())


def _section(doc: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", doc, re.MULTILINE | re.DOTALL)
    assert match, f"section {heading!r} not found"
    return match.group(1)


def _first_column(doc: str, heading: str) -> list[str]:
    """First cell of every row of the table in a section, without the two header lines."""
    rows = [line for line in _section(doc, heading).splitlines() if line.startswith("|")]
    return [row.split("|")[1].strip() for row in rows[2:]]


def _filter_commands() -> dict:
    """The filters the command line designs: command name to the name of the design."""
    parser = cli.build_parser()
    action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    commands = [name for name, sub in action.choices.items() if sub.get_default("filter")]
    kinds = {}
    for command in commands:
        assert command in _SAMPLE_ARGS, f"new filter command {command!r}: add it to this test"
        args = parser.parse_args([command, *_SAMPLE_ARGS[command], "-o", "unused.h"])
        kinds[command] = cli._design_from_args(args).kind
    return kinds


def check_version(doc: str) -> None:
    assert _fact(doc, _VERSION)[0] == filter2c.__version__


def check_filter_types(doc: str) -> None:
    names = _first_column(doc, "Filters it makes")
    assert sorted(names) == sorted(_filter_commands().values())
    assert _count(_fact(doc, _TYPE_COUNT)[0]) == len(names)


def check_limits(doc: str) -> None:
    assert int(_fact(doc, _MAX_ORDER)[0]) == design.MAX_ORDER
    low, high = _fact(doc, _Q_RANGE)
    assert (float(low), float(high)) == (design.MIN_Q, design.MAX_Q)
    assert int(_fact(doc, _MAX_NOTCHES)[0]) == design.MAX_NOTCHES


def check_paths(doc: str, root: Path = ROOT) -> None:
    cells = _first_column(doc, "Where things are in the project")
    assert cells, "the file map is empty"
    for cell in cells:
        names = re.findall(r"`([^`]+)`", cell)
        assert names, f"no path in the file map row {cell!r}"
        folder = Path()
        for name in names:
            # "`a/b/x.py` and `y.py`": a bare second name is in the folder of the one before.
            path = Path(name) if "/" in name else folder / name
            assert (root / path).exists(), f"file map path {path.as_posix()} does not exist"
            folder = path.parent
    links = re.findall(r"\]\(([^)]+)\)", doc)
    assert links, "no links found"
    for link in links:
        if not re.match(r"[a-z]+:|#", link):
            assert (root / link.split("#")[0]).exists(), f"link {link} does not exist"


def _board_log(name: str):
    text = (ROOT / "results" / name).read_text(encoding="utf-8")
    return target.parse_board_log(text, target.SAMPLES)


def check_speed(doc: str) -> None:
    mhz, how_many, low, high = _fact(doc, _SPEED)
    # "*board-log.txt" leaves out the live log, which has no timing.
    names = [p.name for p in sorted((ROOT / "results").glob("*board-log.txt"))]
    logs = [_board_log(n) for n in names if "double" not in n]
    assert _count(how_many) == len(logs) == len(_filter_commands())
    assert {log.cpu_mhz for log in logs} == {float(mhz)}
    times = [log.cycles_per_sample / log.cpu_mhz for log in logs]
    assert (f"{min(times):.2f}", f"{max(times):.2f}") == (low, high)


def check_double_is_slower(doc: str) -> None:
    double = _board_log("esp32-s3-ecg-double-board-log.txt")
    single = _board_log("esp32-s3-ecg-bandpass-board-log.txt")
    assert int(_fact(doc, _SLOWER)[0]) == round(double.cycles_per_sample / single.cycles_per_sample)


def check_float_filter_of_the_slowdown(doc: str) -> None:
    """The float and double timings come from these two example sketches."""
    def meta(example: str) -> dict:
        return json.loads((ROOT / "examples" / example / target.META_FILE).read_text("utf-8"))

    single, double = meta("ESP32SelfTestEcg"), meta("ESP32SelfTestEcgDouble")
    for key in ("filter", "order", "low_hz", "high_hz"):
        assert single[key] == double[key], key
    assert int(_fact(doc, _FLOAT_RATE)[0]) == single["fs_hz"]
    assert double["precision"] == "double" and "precision" not in single
    logs = list((ROOT / "results").glob("*double-board-log.txt"))
    assert _count(_fact(doc, _DOUBLE_LOGS)[0]) == len(logs)


def check_section_counts(doc: str) -> None:
    orders_per_section, per_order = (_count(w) for w in _fact(doc, _SECTIONS))
    for order in range(1, design.MAX_ORDER + 1):
        expected = math.ceil(order / orders_per_section)
        assert butterworth_lowpass(order, 40, 1000).sections == expected
        assert butterworth_highpass(order, 40, 1000).sections == expected
        assert butterworth_bandpass(order, 10, 100, 1000).sections == per_order * order


def check_attenuation(doc: str) -> None:
    decibel, factor = _fact(doc, _ATTENUATION)
    assert float(decibel) == DEFAULT_MIN_ATTENUATION_DB
    assert int(factor) == round(10 ** (float(decibel) / 20))
    assert _count(_fact(doc, _FILTER_TYPE_COUNT_AGAIN)[0]) == len(_filter_commands())


def check_live_pins(doc: str, folder: Path) -> None:
    gpio_out, gpio_adc, d_out, a_adc = _fact(doc, _LIVE_PINS)
    sketch = folder / "Live"
    live.create_live_sketch(butterworth_lowpass(2, 10, 1000), "lp", sketch)
    code = (sketch / "Live.ino").read_text(encoding="utf-8")
    branch = re.search(r"#if defined\(ARDUINO_ARCH_ESP32\)\n(.*?)#else\n(.*?)#endif", code, re.DOTALL)
    assert branch, "pin choice not found in the sketch"
    esp32, other = (dict(re.findall(r"(OUT_PIN|ADC_PIN) = (\w+);", part)) for part in branch.groups())
    assert esp32 == {"OUT_PIN": gpio_out, "ADC_PIN": gpio_adc}
    assert other == {"OUT_PIN": d_out, "ADC_PIN": f"A{a_adc}"}


def check_live_run(doc: str) -> None:
    """The one live run is the LiveCheck40Hz example."""
    path = ROOT / "examples" / "LiveCheck40Hz" / target.META_FILE
    meta = json.loads(path.read_text("utf-8"))
    for pattern in (_LIVE_RUN, _LIVE_RUN_LIMIT):
        cutoff, kind = _fact(doc, pattern)
        assert int(cutoff) == meta["cutoff_hz"]
        assert meta["filter"] == "butterworth-" + kind.replace("-", "")
    assert len(list((ROOT / "results").glob("*live-log.txt"))) == 1


def check_compiler_names(doc: str) -> None:
    asked = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(verify.shutil, "which", lambda name: asked.append(name))
        assert verify.find_compiler() is None
    assert list(_fact(doc, _COMPILERS)) == asked


def check_ecg_example(doc: str) -> None:
    low, high, order, fs = _fact(doc, _ECG)
    assert _fact(doc, _ECG_TABLE) == (low, high)
    ecg = butterworth_bandpass(int(order), float(low), float(high), float(fs))
    runtime = runtime_header()
    single = compare_with_scipy(ecg, generate_header(ecg, "ecg"), runtime, "ecg")
    assert not single.passed, "the document says the float check fails here"
    double = compare_with_scipy(
        ecg, generate_header(ecg, "ecg", precision="double"), runtime, "ecg", precision="double")
    assert double.passed, "the document says double is the way out here"


def _uno_r4_sketches() -> list[str]:
    """The sketches CI builds for the UNO R4, read from that one entry of the build matrix."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    entry = re.search(r"- board: UNO R4 WiFi\n(.*?)(?=- board:|\n    name:)", ci, re.DOTALL)
    assert entry, "UNO R4 entry not found in ci.yml"
    return re.findall(r"^\s+- (examples/\S+)\s*$", entry.group(1), re.MULTILINE)


def check_uno_r4(doc: str) -> None:
    sketches = _uno_r4_sketches()
    assert _count(_fact(doc, _UNO)[0]) == len(sketches)
    for sketch in sketches:
        assert (ROOT / sketch).is_dir(), sketch


def check_board_test_is_for_esp32(doc: str, folder: Path) -> None:
    _fact(doc, _ESP32_SKETCH)
    sketch = folder / "SelfTest"
    target.create_sketch(butterworth_bandpass(2, 10, 20, 1000), "bp", sketch)
    assert "ESP.getCycleCount" in (sketch / "SelfTest.ino").read_text(encoding="utf-8")


def check_cutoff_level(doc: str) -> None:
    percent, decibel = _fact(doc, _CUTOFF_LEVEL)
    for made, edges in [(butterworth_lowpass(4, 40, 1000), [40]),
                        (butterworth_highpass(4, 40, 1000), [40]),
                        (butterworth_bandpass(2, 10, 20, 1000), [10, 20])]:
        gain = np.abs(signal.sosfreqz(made.sos, worN=edges, fs=made.fs_hz)[1])
        assert {round(100 * g) for g in gain} == {int(percent)}
        assert {round(20 * np.log10(g)) for g in gain} == {int(decibel)}


def check_order_is_per_edge(doc: str) -> None:
    _fact(doc, _PER_EDGE)
    # Order 3 per edge is order 6 in total: three sections of two.
    assert butterworth_bandpass(3, 10, 20, 1000).sections == 3


def check_no_dependencies(doc: str) -> None:
    assert _fact(doc, _NO_DEPENDENCIES)[0] == "No"
    runtime = runtime_header()
    header = generate_header(butterworth_lowpass(2, 10, 1000), "lp")
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", runtime + header, flags=re.DOTALL)
    assert re.findall(r"#include\s+(\S+)", code) == ['"filter2c.h"']
    assert not re.search(r"\b(malloc|calloc|realloc|free|new)\b", code)


def check_licence(doc: str) -> None:
    first_line = (ROOT / "LICENSE").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == f"{_fact(doc, _LICENCE)[0]} License"


def test_version_line():
    check_version(doc_text())


def test_filter_types_match_the_command_line():
    check_filter_types(doc_text())


def test_limits_match_the_code():
    check_limits(doc_text())


def test_paths_and_links_exist():
    check_paths(doc_text())


def test_speed_range_matches_the_board_logs():
    check_speed(doc_text())


def test_double_slowdown_matches_the_board_logs():
    check_double_is_slower(doc_text())


@needs_compiler
def test_ecg_example_fails_in_float_and_passes_in_double():
    check_ecg_example(doc_text())


def test_uno_r4_example_count_matches_ci():
    check_uno_r4(doc_text())


def test_board_test_sketch_is_for_esp32(tmp_path):
    check_board_test_is_for_esp32(doc_text(), tmp_path)


def test_cutoff_level_matches_the_designs():
    check_cutoff_level(doc_text())


def test_bandpass_order_counts_per_edge():
    check_order_is_per_edge(doc_text())


def test_code_needs_no_library_and_no_dynamic_memory():
    check_no_dependencies(doc_text())


def test_licence_matches_the_licence_file():
    check_licence(doc_text())


def test_float_filter_behind_the_slowdown():
    check_float_filter_of_the_slowdown(doc_text())


def test_section_counts_match_the_designs():
    check_section_counts(doc_text())


def test_notch_attenuation_limit_matches_the_code():
    check_attenuation(doc_text())


def test_live_sketch_pins(tmp_path):
    check_live_pins(doc_text(), tmp_path)


def test_the_live_run_is_the_example():
    check_live_run(doc_text())


def test_compiler_names_match_the_search():
    check_compiler_names(doc_text())


_LOWPASS = ["butter-lowpass", "--order", "2", "--cutoff", "10"]
_NOTCH = ["notch", "--freq", "50", "--q", "10"]


@pytest.mark.parametrize("arguments", [
    [*_LOWPASS, "--fs", "1000"],
    ["butter-highpass", "--order", "2", "--cutoff", "10", "--fs", "1000"],
    ["butter-bandpass", "--order", "2", "--low", "10", "--high", "20", "--fs", "1000"],
    [*_NOTCH, "--fs", "1000"],
], ids=["lowpass", "highpass", "bandpass", "notch"])
def test_live_sketch_is_made(arguments, tmp_path):
    assert cli.main(["target-sketch", *arguments, "--live", "-o", str(tmp_path / "Live")]) == 0


@pytest.mark.parametrize("arguments", [
    ["multi-notch", "--freqs", "50", "100", "--q", "10", "--fs", "1000"],
    [*_LOWPASS, "--fs", "1000", "--precision", "double"],
    [*_LOWPASS, "--fs", "300"],  # 3333.3 microseconds per sample
], ids=["multi-notch", "double", "period"])
def test_live_sketch_is_refused(arguments, tmp_path):
    _fact(doc_text(), _LIVE_LIMIT)
    assert cli.main(["target-sketch", *arguments, "--live", "-o", str(tmp_path / "Live")]) == 2
    assert not (tmp_path / "Live").exists()


def test_stability_is_checked_without_verify_and_scipy_only_with_it(tmp_path, capsys, monkeypatch):
    def compared(*args, **kwargs):
        raise verify.VerificationError("comparison was called")

    monkeypatch.setattr(cli, "compare_with_scipy", compared)
    command = [*_LOWPASS, "--fs", "1000", "-o", str(tmp_path / "lp.h")]
    assert cli.main(command) == 0
    assert "Stability after rounding to float" in capsys.readouterr().out
    assert cli.main([*command, "--verify"]) == 2
    assert "comparison was called" in capsys.readouterr().err


def test_target_sketch_runs_no_stability_check(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "check_stability", lambda *a, **k: pytest.fail("stability check was run"))
    _fact(doc_text(), _NO_SKETCH_CHECK)
    folder = str(tmp_path / "SelfTest")
    assert cli.main(["target-sketch", *_LOWPASS, "--fs", "1000", "-o", folder]) == 0
    assert "Stability" not in capsys.readouterr().out


# ---------------------------------------------------------------- the checks must be able to fail

def _altered(pattern: str, group: int, change) -> str:
    """A copy of the document in which one captured value is replaced by ``change(value)``."""
    doc = doc_text()
    match = re.search(pattern, doc)
    assert match, pattern
    start, end = match.span(group)
    altered = doc[:start] + change(match.group(group)) + doc[end:]
    assert altered != doc
    return altered


def _plus_one(value: str) -> str:
    return str(int(value) + 1)


def _other_word(value: str) -> str:
    return _NUMBER_WORDS[_count(value) + 1]


def _other_decimal(value: str) -> str:
    return f"{float(value) + 0.01:.2f}"


@pytest.mark.parametrize("check, pattern, group, change", [
    (check_version, _VERSION, 1, lambda v: v + "9"),
    (check_limits, _MAX_ORDER, 1, _plus_one),
    (check_limits, _Q_RANGE, 2, _plus_one),
    (check_limits, _MAX_NOTCHES, 1, _plus_one),
    (check_filter_types, r"\| (Multi-notch) \|", 1, lambda v: "Comb"),
    (check_filter_types, _TYPE_COUNT, 1, _other_word),
    (check_paths, r"`(src/filter2c\.h)`", 1, lambda v: "src/missing.h"),
    (check_paths, r"and `(live\.py)`", 1, lambda v: "missing.py"),
    (check_paths, r"\]\((NOTICE\.md)\)", 1, lambda v: "MISSING.md"),
    (check_speed, _SPEED, 3, _other_decimal),
    (check_speed, _SPEED, 4, _other_decimal),
    (check_double_is_slower, _SLOWER, 1, _plus_one),
    (check_uno_r4, _UNO, 1, _other_word),
    (check_filter_types, r"(\| Notch \|)", 1, lambda v: "| Comb | x | y |\n" + v),
    (check_limits, _Q_RANGE, 1, _other_decimal),
    (check_speed, _SPEED, 1, _plus_one),
    (check_speed, _SPEED, 2, _other_word),
    (check_cutoff_level, _CUTOFF_LEVEL, 1, _plus_one),
    (check_cutoff_level, _CUTOFF_LEVEL, 2, _plus_one),
    (check_order_is_per_edge, r"it counts (per edge)", 1, lambda v: "in total"),
    (check_no_dependencies, _NO_DEPENDENCIES, 1, lambda v: "Yes"),
    (check_licence, _LICENCE, 1, lambda v: "Apache"),
], ids=["version", "order", "q", "notches", "filter-name", "filter-count", "path", "second-path",
        "link", "speed-low", "speed-high", "double-slowdown", "uno-r4", "extra-filter-row", "q-low",
        "speed-mhz", "speed-count", "cutoff-percent", "cutoff-db", "per-edge", "dependencies",
        "licence"])
def test_a_wrong_document_is_caught(check, pattern, group, change):
    altered = _altered(pattern, group, change)  # outside the block: it must not fail by itself
    with pytest.raises(AssertionError):
        check(altered)


@pytest.mark.parametrize("check, pattern, group, change", [
    (check_section_counts, _SECTIONS, 1, _other_word),
    (check_section_counts, _SECTIONS, 2, _other_word),
    (check_attenuation, _ATTENUATION, 1, _plus_one),
    (check_attenuation, _ATTENUATION, 2, _plus_one),
    (check_attenuation, _FILTER_TYPE_COUNT_AGAIN, 1, _other_word),
    (check_float_filter_of_the_slowdown, _FLOAT_RATE, 1, _plus_one),
    (check_float_filter_of_the_slowdown, _DOUBLE_LOGS, 1, _other_word),
    (check_compiler_names, _COMPILERS, 2, lambda v: "msvc"),
    (check_live_run, _LIVE_RUN, 1, _plus_one),
    (check_live_run, _LIVE_RUN_LIMIT, 2, lambda v: "high-pass"),
], ids=["orders-per-section", "bandpass-sections", "attenuation-db", "attenuation-factor",
        "second-type-count", "float-rate", "double-logs", "compiler-name", "live-cutoff",
        "live-kind"])
def test_a_wrong_new_fact_is_caught(check, pattern, group, change):
    altered = _altered(pattern, group, change)
    with pytest.raises(AssertionError):
        check(altered)


@pytest.mark.parametrize("group", [1, 2, 3, 4], ids=["gpio-out", "gpio-adc", "d-out", "a-adc"])
def test_a_wrong_live_pin_is_caught(group, tmp_path):
    altered = _altered(_LIVE_PINS, group, _plus_one)
    with pytest.raises(AssertionError):
        check_live_pins(altered, tmp_path)


@needs_compiler
def test_a_wrong_ecg_sampling_rate_is_caught():
    # At a quarter of the documented rate float32 is good enough, so the claim becomes false.
    altered = _altered(_ECG, 4, lambda v: str(int(v) // 4))
    with pytest.raises(AssertionError):
        check_ecg_example(altered)
