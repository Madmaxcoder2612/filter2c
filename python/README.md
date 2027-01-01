# filter2c

Design digital filters in Python with SciPy, and get C code that runs the same filter on a microcontroller, together with proof that the C code does what the design says.

The code generation is the easy part. The point of this project is the **check**: the generated code is compiled, run on a test signal and compared with SciPy, and the tool tells you when 32-bit float is not precise enough for your filter.

> **Early alpha.** Tested on one ESP32-S3 board. Do not use the output in a safety-relevant system without your own verification. The full list of results and limitations is in the [project README on GitHub](https://github.com/Madmaxcoder2612/filter2c#readme).

## Install

```bash
pip install filter2c
```

Needs Python 3.11 or newer. For `--verify` you also need a C compiler (gcc or clang).

## Use it

Make an ECG band-pass filter (0.5 to 40 Hz at 250 Hz sampling), write the C header and check it:

```bash
filter2c butter-bandpass --order 2 --low 0.5 --high 40 --fs 250 --name ecg -o ecg.h --write-runtime --verify
```

Other filters: `butter-lowpass`, `butter-highpass` and `notch` (for example to remove 50 Hz mains hum).

From Python:

```python
from filter2c import butterworth_lowpass, notch, generate_header

design = butterworth_lowpass(order=4, cutoff_hz=40, fs_hz=1000)
header_text = generate_header(design, "lp40")
hum_filter = notch(freq_hz=50, q=30, fs_hz=1000)
```

On the microcontroller, add the two generated headers to your project:

```c
#include "lp40.h"

filter2c_reset(&lp40);                  /* once, before the first sample */
float y = filter2c_process(&lp40, x);   /* once per sample, at exactly 1000 Hz */
```

If 32-bit float is not precise enough for your filter (for example an ECG band-pass from 0.5 Hz at 1 kHz), add `--precision double`. The generated code then uses 64-bit numbers and the `filter2c_process_d` function. It is much slower on chips without a 64-bit floating-point unit.

## Several mains tones at once (unreleased)

**Not in the 0.2.0 package on PyPI.** To try it, install from a clone of the [repository](https://github.com/Madmaxcoder2612/filter2c) with `python -m pip install -e "python[test]"`.

`multi-notch` puts one notch per frequency in a row, here at 50, 100 and 150 Hz:

```bash
filter2c multi-notch --freq 50 --harmonics 3 --q 30 --fs 1000 --name hum3 -o hum3.h --write-runtime --verify
```

Or list the frequencies with `--freqs 50 100 150` (at most 8, one Q for all). From Python: `multi_notch([50, 100, 150], q=30, fs_hz=1000)`.

## What it checks

- The filter stays stable after its coefficients are rounded to the output precision (32-bit float by default).
- The compiled C code matches SciPy on a test signal. For a notch filter it also measures how much of a tone at the notch frequency is removed.
- On a real ESP32 board, `filter2c target-sketch` writes a sketch that runs the filter on the board, and `filter2c check-board-log` checks what the board printed. `--live` does the same with the board's own analog input and one jumper wire.

## Links

- Project page with results, figures and the Arduino library: <https://github.com/Madmaxcoder2612/filter2c>
- Changelog: <https://github.com/Madmaxcoder2612/filter2c/blob/main/CHANGELOG.md>
- Licence: MIT
