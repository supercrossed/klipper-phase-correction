// tests/test_phase_sk.py: phase_sk.c over a one-motor inner kinematics
#include "../../phase_correction/phase_sk.c"

static double
lin_pos(struct stepper_kinematics *sk, struct move *m, double t)
{
    return m->start_pos + (m->start_v + m->half_accel * t) * t;
}

static struct stepper_kinematics inner = {.calc_position_cb = lin_pos};

double __visible
harness_pos(struct stepper_kinematics *sk, double start_pos, double move_t
            , double start_v, double accel, double t)
{
    struct move m = {0., move_t, start_v, .5 * accel, start_pos};
    return sk->calc_position_cb(sk, &m, t);
}

struct stepper_kinematics * __visible
harness_inner(void)
{
    return &inner;
}
