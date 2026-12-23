#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>

namespace dock {
// The graph negotiates this format with the mixer. All state belongs to
// the render thread. No allocations, locks or Objective-C in the callback.
constexpr int rate = 48000;
struct Ramp {
    float value = 0, from = 0, to = 0;
    int frame = 0, length = 0;
    void set(float target, int samples) {
        if (target == to) return;
        from = value;
        to = target;
        frame = 0;
        length = samples;
    }
    float next() {
        if (frame >= length) return value;
        float x = float(++frame)/length;
        return value = frame == length ? to : from+(to-from)*x*x*(3-2*x);
    }
};

struct DSP {
    Ramp gains[3], level, bell;
    uint32_t seed = 0x59a13cd;
    int chime = 0;
    float pink[3]{}, rain = 0, drop = 0, ripple = 0;
    float brown = 0, wind = 0, warm = 0, ember = 0, phase = 0;
    float random() {
        seed ^= seed<<13;
        seed ^= seed>>17;
        seed ^= seed<<5;
        return float(seed>>8)/8388608.f-1;
    }
    void select(int scene, int volume) {
        for (int i=0;i<3;++i) {
            bool on = scene == i+1;
            gains[i].set(on, on ? 52800 : 33600);
        }
        level.set(volume==1 ? .085f : volume==2 ? .035f : .055f,4800);
    }
    void ring() {
        chime = 57600;
        bell.set(1,720);
    }
    void stop() {
        select(0,0);
        bell.set(0,33600);
    }
    float next() {
        float x = random(), mix = 0;
        if (float gain = gains[0].next()) {
            pink[0] = .997f*pink[0]+.045f*x;
            pink[1] = .967f*pink[1]+.14f*x;
            pink[2] = .73f*pink[2]+.36f*x;
            rain += .32f*(pink[0]+pink[1]+pink[2]-rain);
            if (random()>.99991f) drop = 1;
            drop *= .9993f;
            ripple += .19f*(x-ripple);
            mix += gain*(rain*.42f+drop*ripple);
        }
        if (float gain = gains[1].next()) {
            phase += .000019f;
            if (phase > 6.283185f) phase -= 6.283185f;
            brown = .995f*brown+.06f*x;
            wind += (.038f+.023f*std::sin(phase))*(brown-wind);
            mix += gain*wind*(.55f+.2f*std::sin(phase));
        }
        if (float gain = gains[2].next()) {
            warm = .998f*warm+.05f*x;
            ember += .012f*(warm-ember);
            mix += gain*ember*.64f;
        }
        if (chime>0) {
            float t = (57600-chime)/48000.f;
            float tail = chime--/57600.f;
            float p = 2*M_PI*784*t;
            mix += bell.next()*.38f*tail*tail*tail*(std::sin(p)+.28f*std::sin(p*2.006f)+.13f*std::sin(p*3));
        } else bell = {};
        return std::clamp(mix*level.next(),-.22f,.22f);
    }
};
}
