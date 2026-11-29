#ifndef SCAN_PROGRESS_H
#define SCAN_PROGRESS_H

#include <stdint.h>

/* Scan status follows encoder travel, not the servo's commanded target.
 * The window endpoint is the far edge of the optical sweep; run-out beyond
 * that endpoint is deliberately excluded. */
struct scan_progress {
    int32_t start;
    int32_t window_end;
    int8_t dir;
    uint8_t wait_motion;
    uint8_t wait_end;
};

#define SCAN_PROGRESS_MOTION   0x01u
#define SCAN_PROGRESS_COMPLETE 0x02u
#define SCAN_PROGRESS_CONFIRM_COUNTS 8

static inline void scan_progress_begin(struct scan_progress *s,
                                       int32_t start, int32_t window_end,
                                       int8_t dir)
{
    s->start = start;
    s->window_end = window_end;
    s->dir = dir < 0 ? -1 : 1;
    s->wait_motion = 1;
    s->wait_end = 1;
}

static inline void scan_progress_clear(struct scan_progress *s)
{
    s->start = 0;
    s->window_end = 0;
    s->dir = 0;
    s->wait_motion = 0;
    s->wait_end = 0;
}

/* Called from the servo pump with the live encoder position.  0x20 is
 * returned only after real movement in the commanded sweep direction; 0x30
 * only after that movement crosses the optical window endpoint. */
static inline uint8_t scan_progress_update(struct scan_progress *s,
                                           uint8_t moving, int32_t pos,
                                           int8_t move_dir)
{
    uint8_t events = 0;

    if (!moving || !s->wait_end || move_dir != s->dir) {
        return 0;
    }
    if (s->wait_motion
        && (pos - s->start) * s->dir >= SCAN_PROGRESS_CONFIRM_COUNTS) {
        s->wait_motion = 0;
        events |= SCAN_PROGRESS_MOTION;
    }
    if (!s->wait_motion
        && (pos - s->window_end) * s->dir >= 0) {
        s->wait_end = 0;
        events |= SCAN_PROGRESS_COMPLETE;
    }
    return events;
}

#endif
