/* pa16_test.c -- non-blocking PA16 / encoder SPI experiment.
 *
 * The normal E-mount startup and camera handshake are retained.  Once the
 * body has completed its initial handshake, this service cycles PA16 through
 * LOW, HIGH, LOW, HIGH while the main loop continues calling em_poll().
 *
 * No homing or focus command is executed in PA16_TEST_ONLY mode.  The motor
 * driver is initialised and released, but never commanded to move.
 *
 * Each phase waits 250 ms after changing PA16, then records twelve raw 14-bit
 * encoder readings at 20 ms intervals.  The settling interval exceeds the
 * 150–190 ms startup transient seen in earlier encoder traces.
 *
 * Results occupy diagnostic slot 0, pages 0..3.  Each 64-byte page is sixteen
 * little-endian words:
 *   [0] ASCII marker "P16T"
 *   [1] format (bits 24..31), phase (bits 8..15), PA16 level (bit 0)
 *   [2] run counter returned by diag_begin()
 *   [3] millis() at first sample
 *   [4..15] twelve raw encoder readings (0..16383)
 */
#include "board.h"
#include "abs_encoder.h"
#include "delay.h"
#include "diag.h"

#define PA16_PIN       16u
#define PA16_MAGIC     0x54363150u
#define PA16_FORMAT    1u
#define PA16_SETTLE_MS 250u
#define PA16_SAMPLE_MS 20u
#define PA16_SAMPLES   12u
#define PA16_PHASES    4u

static uint32_t g_run;
static uint32_t g_phase_started;
static uint32_t g_next_sample;
static uint32_t g_first_sample;
static uint32_t g_samples[PA16_SAMPLES];
static uint8_t  g_phase;
static uint8_t  g_sample_n;
static uint8_t  g_done;

static void pa16_set(uint8_t high)
{
	uint32_t mask = 1u << PA16_PIN;

	if (high) {
		PORT->Group[0].OUTSET.reg = mask;
	} else {
		PORT->Group[0].OUTCLR.reg = mask;
	}
}

static uint8_t pa16_phase_level(uint8_t phase)
{
	return (phase & 1u) ? 1u : 0u;
}

static void pa16_phase_begin(void)
{
	pa16_set(pa16_phase_level(g_phase));
	g_phase_started = millis();
	g_next_sample = g_phase_started + PA16_SETTLE_MS;
	g_sample_n = 0;
}

void pa16_test_prepare(void)
{
	g_run = diag_begin(0);
}

void pa16_test_init(void)
{
	g_phase = 0;
	g_done = 0;
	pa16_phase_begin();
}

void pa16_test_service(void)
{
	uint32_t now;
	uint32_t w[16] = { 0 };
	unsigned i;

	if (g_done) {
		return;
	}

	now = millis();
	if (g_sample_n < PA16_SAMPLES) {
		if ((int32_t)(now - g_next_sample) < 0) {
			return;
		}
		if (g_sample_n == 0) {
			g_first_sample = now;
		}
		g_samples[g_sample_n++] = abs_encoder_raw();
		g_next_sample = now + PA16_SAMPLE_MS;
		if (g_sample_n < PA16_SAMPLES) {
			return;
		}
	}

	w[0] = PA16_MAGIC;
	w[1] = (PA16_FORMAT << 24)
	       | ((uint32_t)g_phase << 8)
	       | pa16_phase_level(g_phase);
	w[2] = g_run;
	w[3] = g_first_sample;
	for (i = 0; i < PA16_SAMPLES; i++) {
		w[4 + i] = g_samples[i];
	}
	diag_page(g_phase, w, 16);

	g_phase++;
	if (g_phase >= PA16_PHASES) {
		pa16_set(1);           /* leave PA16 at the stock HIGH level */
		g_done = 1;
		return;
	}
	pa16_phase_begin();
}
