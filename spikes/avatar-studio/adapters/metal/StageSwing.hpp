#pragma once
// sway.mjs in head space. The simulation borrows the existing presentation
// clock. No timer, catch-up burst or integration of unpublished frames.
struct StageSwing {
    simd_double4 position={}, velocity={};
    double previous=-1, remainder=0, pivot=0;
    // The native idle scheduler renews this only while the app is ticking.
    // Retain the suspension reset for an actual stall or a hidden window.
    double heldUntil=-1;

    simd_float4 sample(double t, double head) {
        constexpr simd_double4 frequency={20,15,12,17}, damping={.48,.48,.54,.35}, gain={1.22,1.22,1,1.65};
        bool planned = t <= heldUntil && t-previous <= .5;
        heldUntil = -1;
        if (previous<0 || t<previous || (!planned && t-previous>.25)) {
            previous=t;
            position=simd_make_double4(head,head,head,head);
            velocity={};
            remainder=0;
            pivot=head;
            return {};
        }
        double dt=t-previous;
        double available=remainder+120*dt;
        int steps=int(floor(available+1e-9));
        for(int i=1;i<=steps;i++) {
            double target=pivot+(head-pivot)*clamp((i-remainder)/(120*dt),0.,1.);
            velocity+=((target-position)*frequency*frequency-2.*damping*frequency*velocity)/120.;
            position+=velocity/120.;
        }
        remainder=available-steps;
        previous=t;
        pivot=head;
        return simd_float(simd_clamp(gain*(position-head),-1.,1.));
    }
};
