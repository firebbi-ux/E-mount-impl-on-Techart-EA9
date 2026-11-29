#include <assert.h>
#include <stdio.h>
#include "scan_progress.h"

static void forward_sweep(void)
{
    struct scan_progress s;
    scan_progress_begin(&s, 1000, 1200, 1);
    assert(scan_progress_update(&s, 0, 1000, 1) == 0);
    assert(scan_progress_update(&s, 1, 1007, 1) == 0);
    assert(s.wait_motion && s.wait_end);
    assert(scan_progress_update(&s, 1, 1008, 1) == SCAN_PROGRESS_MOTION);
    assert(!s.wait_motion && s.wait_end);
    assert(scan_progress_update(&s, 1, 1199, 1) == 0);
    assert(s.wait_end);
    assert(scan_progress_update(&s, 1, 1200, 1) == SCAN_PROGRESS_COMPLETE);
    assert(!s.wait_end);
}

static void reverse_sweep(void)
{
    struct scan_progress s;
    scan_progress_begin(&s, 3000, 2800, -1);
    assert(scan_progress_update(&s, 1, 2992, -1) == SCAN_PROGRESS_MOTION);
    assert(scan_progress_update(&s, 1, 2801, -1) == 0);
    assert(scan_progress_update(&s, 1, 2800, -1) == SCAN_PROGRESS_COMPLETE);
}

static void reject_stationary_and_wrong_direction(void)
{
    struct scan_progress s;
    scan_progress_begin(&s, 1000, 1200, 1);
    assert(scan_progress_update(&s, 1, 1100, -1) == 0);
    assert(scan_progress_update(&s, 0, 1100, 1) == 0);
    assert(s.wait_motion && s.wait_end);
}

static void completion_is_not_runout(void)
{
    struct scan_progress s;
    scan_progress_begin(&s, 1000, 1200, 1);
    assert(scan_progress_update(&s, 1, 1008, 1) == SCAN_PROGRESS_MOTION);
    assert(scan_progress_update(&s, 1, 1200, 1) == SCAN_PROGRESS_COMPLETE);
    assert(scan_progress_update(&s, 1, 1350, 1) == 0);
}

static void clear_aborted_sweep(void)
{
    struct scan_progress s;
    scan_progress_begin(&s, 1000, 1200, 1);
    scan_progress_clear(&s);
    assert(scan_progress_update(&s, 1, 1300, 1) == 0);
    assert(!s.wait_motion && !s.wait_end);
}

int main(void)
{
    forward_sweep();
    reverse_sweep();
    reject_stationary_and_wrong_direction();
    completion_is_not_runout();
    clear_aborted_sweep();
    puts("Scan progress tests: PASS");
    return 0;
}
