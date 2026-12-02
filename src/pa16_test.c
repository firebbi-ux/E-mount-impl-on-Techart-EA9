/* pa16_test.c -- isolated PA16 / encoder electrical-function experiment.
 *
 * Four phases in one boot: LOW, HIGH, LOW, HIGH.  Each phase waits 250 ms
 * after changing PA16, then records twelve raw 14-bit SPI readings at 20 ms
 * intervals.  The alternating order checks reversibility and avoids
 * attributing a one-off startup transient to the pin state.
 *
 * This test deliberately does NOT initialise the motor, E-mount responder,
 * UART, or autofocus state machine.  It cannot command lens movement.
 *
 * Results occupy diagnostic slot 0, pages 0..3.  Each page is sixteen words:
 *   [0] "P16T" magic
 *   [1] format (1), phase (bits 8..15), PA16 level (bit 0)
 *   [2] run counter returned by diag_begin()
 *   [3] millis() at first sample
 *   [4..15] twelve raw encoder readings (0..16383)
 */
#include "board.h"
#include "abs_encoder.h"
#include "clock.h"
#include "delay.h"
#include "diag.h"

#define PA16_PIN       16u
#define PA16_MAGIC     0x50313654u
#define PA16_FORMAT    1u
#define PA16_SETTLE_MS 250u
#define PA16_SAMPLE_MS 20u
#define PA16_SAMPLES   12u

static void pa16_set(uint8_t high)
{
	uint32_t mask = 1u << PA16_PIN;

	if (high) {
		PORT->Group[0].OUTSET.reg = mask;
	} else {
		PORT->Group[0].OUTCLR.reg = mask;
	}
}

static void pa16_capture(uint32_t page, uint32_t run,
                         uint32_t phase, uint8_t level)
{
	uint32_t w[16] = { 0 };
	unsigned i;

	w[0] = PA16_MAGIC;
	w[1] = (PA16_FORMAT << 24) | ((phase & 0xFFu) << 8) | (level ? 1u : 0u);
	w[2] = run;

	delay_ms(PA16_SETTLE_MS);
	w[3] = millis();
	for (i = 0; i < PA16_SAMPLES; i++) {
		w[4 + i] = abs_encoder_raw();
		delay_ms(PA16_SAMPLE_MS);
	}
	diag_page(page, w, 16);
}

void pa16_test_run(void)
{
	uint32_t run = diag_begin(0);

	/* board_init_pins() leaves PA16 LOW, matching the original reset state. */
	pa16_set(0);
	abs_encoder_init();
	pa16_capture(0, run, 0, 0);

	pa16_set(1);
	pa16_capture(1, run, 1, 1);

	pa16_set(0);
	pa16_capture(2, run, 2, 0);

	pa16_set(1);
	pa16_capture(3, run, 3, 1);

	/* Leave the pin in the stock firmware's normal HIGH state. */
	pa16_set(1);
}
