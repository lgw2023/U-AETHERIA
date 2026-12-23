#pragma once
// Lab40 LiveAttention uses the calibrated head directions.
// Keep latent head motion until a gesture takes over the visible pose.
enum class Input { none, press, touch, redirect, move, release, cancel };
struct Event {
    Input type = Input::none;
    double x = 0;
    enum Action { normal, read, closeBook, stroll, wave, palette,
                  tapHead, tapFace, tapHand, tapBody, cancelTap } action = normal;
    double y = 0;
};
struct Attention {
    enum Phase { idle, press, touch, redirect, follow, drag, returning } phase = idle;
    double time = 0, age = 0, x = 0, start = 0, moved = 0;
    Pose pose, from, filter;
    bool bilateral = false;
    double visible(double h) const { return bilateral ? h : max(0.,h); }
    bool pointer = false, interrupt = false;
    const char *name() const {
        static const char *names[] = {"idle","press","touch","redirect","follow","drag","return"};
        return names[phase];
    }
    static double mix(double a, double b, double t) { return a + (b - a) * t; }
    double turn() const {
        double end = .86 * x;
        double h = mix(from.h, end, smooth((age - .055) / .36));
        if (phase != redirect && from.h * x >= 0)
            h = mix(from.h, end, smooth(age / .4));
        if (phase != redirect && abs(x) < .3 && age < .86) {
            double rise = mix(from.h, .58, ease(age / .34));
            double nod = mix(rise, end, ease((age - .46) / .40));
            // Opposing taps approach along the same accented path as Attention.advance.
            if (from.h * x < 0) {
                double react = smooth(age / .15) - smooth((age - .2) / .28);
                double accent = (1 - smooth(abs(x) / .3)) *
                                (smooth((age - .04) / .26) - smooth((age - .42) / .40));
                h = mix(h * (1 - .38 * react), .58, accent);
            }
            return mix(h, nod, 1 - ease(abs(x) / .3));
        }
        if (from.h * x >= 0 || abs(x) < .3) return h;
        if (bilateral) return mix(from.h,end,ease(age/(abs(from.h)<.08?.37:.445)));
        if (from.h < 0) return end * ease((age - .04) / .46);
        return from.h * (1 - ease(age / .35)) + end * ease((age - .35) / .27);
    }
    // Release horizontal and vertical attention on the same curve. A new
    // pointer sample can redirect an unfinished return without a reset.
    double focus() const {
        if (phase==idle) return 0;
        if (phase==returning) return 1-ease((time-start)/.72);
        if (phase==touch || phase==redirect) return 1-smooth((age-1.08)/.72);
        return 1;
    }
    void sample(double now, Event e, Pose base) {
        const double dt = now - time;
        time = now;
        const auto type = e.type;
        if (type == Input::press || type == Input::move || (type == Input::touch && abs(e.x) < .3))
            pose.h = visible(pose.h);
        double lastHead = pose.h;
        interrupt = false;
        if (type == Input::press || type == Input::touch || type == Input::redirect) {
            phase = type == Input::press ? press : type == Input::touch ? touch : redirect;
            pointer = phase == press;
            from = pose;
            age = 0;
            x = e.x;
            interrupt = true;
        } else if (type == Input::move) {
            if (phase != follow && phase != drag) {
                phase = phase == press ? drag : follow;
                filter = pose;
                start = now;
                interrupt = true;
            }
            x = e.x;
            moved = now;
        } else if (type == Input::release && phase == press && age < .3) {
            phase = touch;
            interrupt = true;
        } else if ((type == Input::release || type == Input::cancel) && phase != idle && phase != returning) {
            phase = returning;
            start = now;
            from = pose;
            interrupt = true;
        }
        if (interrupt) return;
        if (phase == follow && now - moved >= 1.08) {
            phase = returning;
            start = moved + 1.08;
            from = pose;
        }
        if (phase == returning) {
            double u = (now - start) / .72;
            if (u >= 1 - 1e-10) phase = idle;
            else pose = {mix(visible(from.h), visible(base.h), ease(u)), mix(from.g, base.g, ease(u)), false, mix(from.b,base.b,ease(u))};
        } else if (phase == follow || phase == drag) {
            auto chase = [&](double &p, double &f, double aim, double tau) {
                double t = dt / tau, decay = exp(-t), offset = f - aim;
                p = aim + (p - aim + t * offset) * decay;
                f = aim + offset * decay;
            };
            chase(pose.h, filter.h, visible(.86 * x), phase == drag ? .18 : .125);
            chase(pose.b, filter.b, phase==drag?.82:.28, .1);
            chase(pose.g, filter.g, x, .05);
        } else if (phase != idle) {
            age += phase == press ? min(dt, max(0., 1.08 - age)) : dt;
            if (age >= 1.8 - 1e-10) phase = idle;
            else if (age < 1.08) pose = {turn(), mix(from.g, x, smooth(age / .175)), false,
                phase==redirect?mix(from.b,.28,smooth(age/.22)):mix(from.b,.82,smooth(age/.3))};
            else {
                double fall = smooth((age - 1.08) / .72);
                pose = {mix(.86*x, x >= 0 ? visible(base.h) : base.h, fall), mix(x, base.g, fall),
                        false, mix(phase==redirect?.28:.82,base.b,fall)};
            }
        }
        if (phase == idle) pose = base;
        if (phase == follow || phase == drag || (pointer && (phase == press || phase == touch))) {
            double speed = 1.2;
            if (phase == follow) {
                auto ramp = [](double s) { return smooth((s - .16) / .18); };
                double near = 1 - smooth((abs(.86 * x - lastHead) - .36) / .16);
                speed += .4 * (ramp(now - start) - near * ramp(now - moved));
            } else if (phase != drag) {
                speed += .32 * (1 - smooth(abs(x)/.3)) * (1 - smooth(abs(from.h)/.25))
                         + .35 * smooth((age - .27)/.22);
                if (phase == touch) speed += 3 * ease((age - 1.08)/.5);
            }
            pose.h = clamp(pose.h, lastHead - speed*dt, lastHead + speed*dt);
        }
    }
};
