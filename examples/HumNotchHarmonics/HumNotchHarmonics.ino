/*
 * HumNotchHarmonics: remove 50 Hz mains hum together with its 2nd and 3rd harmonic
 * (100 Hz and 150 Hz) from an analog input (sampling rate 1000 Hz, quality factor 30).
 *
 * NOTE: this 50/100/150 Hz demo has not been run on a board yet (remove this note after the board run).
 *
 * Real mains hum is rarely a pure 50 Hz tone: it also contains tones at 100 Hz and 150 Hz.
 * A single notch removes only 50 Hz. Three notches in a row remove all three.
 *
 * notch50.h (one notch, 50 Hz) and hum3.h (three notches: 50, 100 and 150 Hz) were
 * generated on a PC with:
 *     filter2c notch --freq 50 --q 30 --fs 1000 --name notch50 -o notch50.h --write-runtime
 *     filter2c multi-notch --freq 50 --harmonics 3 --q 30 --fs 1000 --name hum3 -o hum3.h --write-runtime
 * In countries with 60 Hz mains the same command works with 60 instead of 50 (notches at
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
 *     raw      the signal as the pin sees it
 *     notch50  after a single 50 Hz notch (the 100 Hz and 150 Hz tones remain)
 *     hum3     after the three notches (50, 100 and 150 Hz removed)
 */
#include <Arduino.h>

#include "filter2c.h"
#include "notch50.h"
#include "hum3.h"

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
    filter2c_reset(&notch50);
    filter2c_reset(&hum3);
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
    float single = filter2c_process(&notch50, raw);
    float triple = filter2c_process(&hum3, raw);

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
    Serial.print(",notch50:");
    Serial.print(single - average, 1);
    Serial.print(",hum3:");
    Serial.println(triple - average, 1);
}
