// tests/history_probe.py: which step does the firmware's step history
// report between two emitted steps?  Built from a firmware tree's own
// chelper sources (host only, no MCU).  Mainline Klipper / Kalico main:
// the last step already emitted; Kalico bleeding-edge-v2: the nearest one.
#include <stdint.h>
#include <stdio.h>
#include "list.h"
#include "stepcompress.h"

static int
probe(int sdir, double frac)
{
    struct list_head q;
    list_init(&q);
    struct stepcompress *sc = stepcompress_alloc(&q);
    stepcompress_fill(sc, 0, 25, 1, 2);
    stepcompress_set_time(sc, 0., 1000000.);    // 1 MHz: 1 tick = 1 us
    int i;
    for (i = 0; i < 20; i++)                     // a step every 100 us
        stepcompress_append(sc, sdir, 0., 0.010 + i * 0.0001);
    stepcompress_commit(sc);
    stepcompress_flush(sc, 1000000000ULL);
    // between step 5 (clock 10500) and step 6 (10600)
    uint64_t clock = 10500 + (uint64_t)(frac * 100.);
    int64_t pos = stepcompress_find_past_position(sc, clock);
    return (int)(sdir ? pos : -pos);            // steps taken so far
}

int
main(void)
{
    // after step 5 six steps are done; 70 % of the way to step 6 the
    // last-edge convention still says 6, nearest-edge says 7
    printf("%d %d %d %d\n", probe(1, 0.3), probe(1, 0.7), probe(0, 0.3),
           probe(0, 0.7));
    return 0;
}
