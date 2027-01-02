# filter2c: what it does

Describes version 0.3.0. For commands and measured results, see [README.md](README.md).

## In one line

filter2c designs a filter with SciPy, writes C code for it for microcontrollers, and can check that code against SciPy.

## The problem it solves

A digital filter removes unwanted parts of a signal, such as mains hum or slow drift. A filter designed in Python still has to be moved to the microcontroller. Done by hand, that can go wrong: a wrong sign, precision lost by rounding, and no check that the board behaves like the design.

## How it works

1. You choose a filter type, its frequencies and the sampling rate.
2. SciPy (a Python library) calculates the filter.
3. filter2c writes the numbers into a C header file.
4. A small C file, `filter2c.h`, runs the filter one sample at a time.
5. Each time a filter command writes a header, filter2c checks that the filter is stable. With `--verify` it also compiles the C code, compares it with SciPy and reports PASS or FAIL.

## Input and output

| You give | You get |
|---|---|
| Filter type, frequencies, sampling rate, and the order (Butterworth) or Q (notch) | A `.h` file with the filter's numbers, and `filter2c.h` if you ask for it |
| The same, and a request for a board self-test | An Arduino sketch for ESP32 boards that runs the filter on a stored test signal |
| A Butterworth or single notch filter in float, with a whole number of microseconds per sample, and `--live` | An Arduino sketch that drives a 5 Hz square wave on one pin, reads it back through one jumper wire on the analog input and filters it. On ESP32 boards it uses GPIO2 and GPIO1, on other boards D2 and A0; you may need to change these pins. Only a 40 Hz low-pass version has been run, on one ESP32-S3 |
| The sketch folder and the text the board prints | A comparison with SciPy. The self-test also reports the time one sample takes; the live check also checks the sampling rate and that the input changed |

You can use it from the command line (`filter2c`). From Python you can design a filter and get the header text.

## Filters it makes

| Filter | What it does | Example use |
|---|---|---|
| Butterworth low-pass | keeps slow changes, removes fast ones | smoothing a sensor |
| Butterworth high-pass | removes slow changes | removing drift |
| Butterworth band-pass | keeps one range of frequencies | an ECG band, 0.5 to 40 Hz |
| Notch | removes one frequency | 50 or 60 Hz mains hum |
| Multi-notch | removes up to 8 chosen frequencies | hum and some of its harmonics |

## Words used here

- **Sampling rate:** how many readings per second. Your program must run the filter at exactly this rate.
- **Cut-off:** for these Butterworth filters, the frequency where the signal is reduced to about 71 % (-3 dB).
- **Order:** higher means a sharper cut. The work per sample grows with the number of second-order sections: one per two orders (rounded up) for low-pass and high-pass, one per order for band-pass. The limit is 16. For a band-pass it counts per edge.
- **Q:** how narrow a notch is, from 0.5 to 100. Higher is narrower.
- **Float and double:** two number formats in C. Float is smaller. Double is more precise. On the ESP32-S3, double was much slower in the one comparison we have (see the question about double below).

## What the check covers

- Each time a filter command (such as `butter-lowpass` or `notch`) writes a header: it checks that the filter is still stable (for float, after rounding the numbers). The sketch command, `target-sketch`, does not run this check.
- With `--verify`: the compiled C code gives the same output as SciPy on a test signal, within a limit.
- With `--verify`, for notches: a test tone at each frequency must come out at least 40 dB (100 times in amplitude) weaker, unless you set another limit.

A PASS covers those test signals. It does not prove every possible input, and the PC compiler is not the board's compiler. For ESP32 boards, the board self-test covers the second point, on the test signal stored in the sketch.

## Limits

- The board self-tests have run on one ESP32-S3 only.
- Double precision has been run on the board for one filter only (the ECG band at 1000 Hz).
- The live check is float only and not available for multi-notch.
- Only a 40 Hz low-pass live sketch has been run on the board.
- There is no fixed-point output, and the check does not cover overflow while the filter runs.

## Questions and answers

**Can it convert any SciPy filter?** The command line makes only the five types above.

**Which language do I get?** C, which also works in C++ and Arduino sketches.

**Which boards work?** It has run on one ESP32-S3. Three of the examples also compile for the Arduino UNO R4 WiFi, but nothing has run on that board. Other boards are not tested.

**Does the code need other libraries or dynamic memory?** No.

**Do I need Python on the board?** No. Python is used only on your computer.

**Do I need a C compiler?** For `--verify` you need gcc, clang or cc. To put the code on a board you need that board's toolchain, for example the Arduino IDE.

**When should I use double?** When the float check fails, for example the 0.5 to 40 Hz band-pass of order 2 per edge at 1000 Hz sampling. On the ESP32-S3 the one filter measured in double took about 35 times as many clock cycles as the float filter of the same band and order, which was run at 250 Hz sampling.

**Why does some hum remain after a notch?** A notch removes a band around each frequency you list; a higher Q makes that band narrower. Hum outside those bands stays.

**How fast is it?** On the ESP32-S3 at 240 MHz, the five float self-tests took 0.11 to 0.50 microseconds per sample. This covers the filter loop over the stored signal, including one reset, without sensor reading or serial output.

**Is it certified for safety or medical use?** No. It is a learning and portfolio project. Verify the output yourself inside your own process.

**Is it better than other filter libraries?** It can check its own output against SciPy. Its command line makes only the five filter types above.

**Where do I get it?** PyPI for the Python tool, the Arduino Library Manager for the Arduino part, and GitHub for the source.

**What is the licence?** MIT. See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).

## Where things are in the project

| Path | Content |
|---|---|
| `python/src/filter2c/design.py` | designs the filters and checks your input |
| `python/src/filter2c/codegen.py` | writes the C header |
| `python/src/filter2c/verify.py` | runs the checks |
| `python/src/filter2c/target.py` and `live.py` | make the board test sketches and read their output |
| `python/src/filter2c/cli.py` | the `filter2c` command |
| `python/tests/` | automatic tests |
| `src/filter2c.h` | the C code that runs a filter |
| `examples/` | ready Arduino sketches |
| `results/` | logs from the real board |
