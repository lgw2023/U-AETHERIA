// Measure one local process per row. Mach absolute CPU ticks are not nanoseconds on M4.
#include <libproc.h>
#include <mach/mach_time.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    mach_timebase_info_data_t timebase;
    if (mach_timebase_info(&timebase) != KERN_SUCCESS) return 1;
    for (int n = 1; n < argc; n++) {
        struct rusage_info_v4 r = {};
        if (proc_pid_rusage(atoi(argv[n]), RUSAGE_INFO_V4, (rusage_info_t *)&r)) return 1;
        uint64_t cpu = (r.ri_user_time + r.ri_system_time) * timebase.numer / timebase.denom;
        printf("%llu %llu %llu\n", r.ri_phys_footprint, cpu, r.ri_lifetime_max_phys_footprint);
    }
}
