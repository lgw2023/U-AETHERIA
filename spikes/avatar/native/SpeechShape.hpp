#pragma once
#include <algorithm>
#include <cmath>

// Producer-side acoustic approximation. No text, microphone or wall clock.
// The compact Mandarin voice does not supply timed phoneme markers. Compare
// a 30 ms Hann window to unit log-spectrum centroids, independently of gain.
struct SpeechShape {
    static constexpr unsigned blocks = 65536; // > 2^22 samples / minimum 80-sample hop
    unsigned char tags[blocks]{};
    double poles[48]{};
    float hann[2880]{};
    unsigned hop = 0, length = 0;
    void configure(double hz) {
        hop = unsigned(ceil(hz * .01));
        length = unsigned(round(hz * .03));
        for (unsigned k=0;k<48;++k) poles[k]=2*cos(2*M_PI*(125+75*k)/hz);
        for (unsigned i=0;i<length;++i) hann[i]=.5-.5*cos(2*M_PI*i/(length-1));
    }
    // 0 closed, 1 parted (also unvoiced/uncertain), 2..6 A I U E O.
    // Per vowel: normalize the mean of centered, variance-normalized
    // 12-band vectors above 36% peak RMS on isolated local TTS vowels.
    unsigned char classify(const float *fifo, unsigned capacity, uint64_t end) const {
        if (end<length) return 1;
        double previous[48]{}, older[48]{}, energy=0;
        for (unsigned i=0;i<length;++i) {
            double x=fifo[(end-length+i)%capacity]*hann[i];
            energy+=x*x;
            for (int k=0;k<48;++k) {
                double next=x+poles[k]*previous[k]-older[k];
                older[k]=previous[k];
                previous[k]=next;
            }
        }
        if (energy<length*.00004) return 1;
        double bands[12]{}, mean=0, norm=0;
        for (int k=0;k<48;++k) {
            double a=previous[k], b=older[k];
            bands[k/4]+=a*a+b*b-poles[k]*a*b;
        }
        for (auto &v:bands) { v=log(std::max(0.,v)+1e-12); mean+=v/12; }
        for (auto &v:bands) { v-=mean; norm+=v*v; }
        constexpr float centers[5][12]={
            {0.326f,0.129f,0.282f,0.286f,0.264f,0.290f,-0.019f,-0.354f,-0.310f,-0.151f,-0.232f,-0.513f},
            {0.680f,0.205f,-0.001f,-0.135f,-0.276f,-0.259f,-0.331f,-0.306f,-0.122f,0.084f,0.266f,0.195f},
            {0.581f,0.533f,0.238f,0.101f,-0.017f,-0.164f,-0.215f,-0.246f,-0.255f,-0.265f,-0.169f,-0.123f},
            {0.391f,0.441f,0.306f,0.260f,0.178f,-0.110f,-0.265f,-0.358f,-0.398f,-0.273f,-0.112f,-0.062f},
            {0.385f,0.419f,0.432f,0.289f,0.001f,-0.164f,-0.245f,-0.304f,-0.369f,-0.279f,-0.090f,-0.075f},
        };
        double best=.66*sqrt(std::max(12.,norm));
        unsigned char shape=1;
        for (int j=0;j<5;++j) {
            double score=0;
            for (int k=0;k<12;++k) score+=bands[k]*centers[j][k];
            if (score>best) { best=score; shape=j+2; }
        }
        return shape;
    }
};
