/*
 * HumNotchHarmonics: filter 50 Hz mains hum and its harmonics out of an analog input,
 * once with three notches and once with eight (sampling rate 1000 Hz, quality factor 30).
 *
 * NOTE: this raw/hum3/hum8 version has not been run on a board yet (remove this note after the board run).
 *
 * Real mains hum is rarely a pure 50 Hz tone: it also contains harmonics (100 Hz, 150 Hz and
 * higher). A strong pickup can go beyond the range of the analog input, so the raw signal can
 * be clipped into a near-square wave, which contains harmonics above 150 Hz. Three notches
 * are not designed to remove those.
 *
 * hum3.h (three notches: 50, 100 and 150 Hz) and hum8.h (eight notches: 50, 100, 150, 200,
 * 250, 300, 350 and 450 Hz) were generated on a PC with:
 *     filter2c multi-notch --freq 50 --harmonics 3 --q 30 --fs 1000 --name hum3 -o hum3.h --write-runtime
 *     filter2c multi-notch --freqs 50 100 150 200 250 300 350 450 --q 30 --fs 1000 --name hum8 -o hum8.h --write-runtime
 * One filter holds at most 8 notches, so hum8 has none at 400 Hz.
 * In countries with 60 Hz mains the hum3 command works with 60 instead of 50 (notches at
 * 60, 120 and 180 Hz). That variant was checked on the PC only and has not been run on a board.
 *
 * Wiring, no extra parts: push one jumper wire into the pin below and leave the
 * other end free in the air. A free wire acts as a small antenna and picks up
 * the hum from nearby mains wiring and chargers. Touching the bare end with a
 * finger usually makes the hum stronger. How much you see depends on your
 * surroundings, and an ESP32 analog input is noisy by itself.
 *
 * Open the Serial Plotter at 921600 baud (the baud rate is ignored on a native
 * USB port). It draws three lines, all with the slow average removed:
 *     raw   the signal as the pin sees it
 *     hum3  after the three notches (50, 100 and 150 Hz; higher harmonics remain)
 *     hum8  after the eight notches (50 to 350 Hz in steps of 50 Hz, and 450 Hz)
 */
#include <Arduino.h>

#include "filter2c.h"
#include "hum3.h"
#include "hum8.h"

#if defined(ARDUINO_ARCH_ESP32)
const int ADC_PIN = 1;   // GPIO1 on ESP32-S3 boards, change for your board
#else
const int ADC_PIN = A0;  // first analog pin, for example on an Arduino UNO R4
#endif
const unsigned long SAMPLE_PERIOD_US = 1000;  // 1000 Hz, must match --fs

static unsigned long nextSampleUs;
static float average = 0.0f;
static bool haveAverage = false;

void setup()
{
    Serial.begin(921600);
    filter2c_reset(&hum3);
    filter2c_reset(&hum8);
    nextSampleUs = micros();
}

void loop()
{
    // Wait for the next sample time. The subtraction also works when micros() wraps around.
    if ((long)(micros() - nextSampleUs) < 0) {
        return;
    }
    nextSampleUs += SAMPLE_PERIOD_US;

    float raw = (float)analogRead(ADC_PIN);
    float three = filter2c_process(&hum3, raw);
    float eight = filter2c_process(&hum8, raw);

    // Follow the slow average (about 1 second) so the plot is centred on zero.
    if (!haveAverage) {
        average = raw;
        haveAverage = true;
    }
    average += 0.001f * (raw - average);

    // Serial.print works on every Arduino board. The "name:value" format is what the
    // Serial Plotter needs to label the lines.
    Serial.print("raw:");
    Serial.print(raw - average, 1);
    Serial.print(",hum3:");
    Serial.print(three - average, 1);
    Serial.print(",hum8:");
    Serial.println(eight - average, 1);
}
