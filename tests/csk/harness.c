// tests/test_phase_sk.py: phase_sk.c over a one-motor inner kinematics
#include "../../phase_correction/phase_sk.c"

static double
lin_pos(struct stepper_kinematics *sk, struct move *m, double t)
{
    return m->start_pos + (m->start_v + m->half_accel * t) * t;
}

static struct stepper_kinematics inner = {
    .calc_position_cb = lin_pos, .commanded_pos = 12.5,
    .gen_steps_pre_active = 0.25, .gen_steps_post_active = 0.5,
    .tq = (struct trapq *)0x1234};

double __visible
harness_pos(struct stepper_kinematics *sk, double start_pos, double move_t
            , double start_v, double accel, double t)
{
    struct move m = {0., move_t, start_v, .5 * accel, start_pos, {0, 0}};
    return sk->calc_position_cb(sk, &m, t);
}

struct stepper_kinematics * __visible
harness_inner(void)
{
    return &inner;
}

// A queue like Klipper's trapq: head sentinel (move_t 0), the given moves
// (duration, start velocity, acceleration each; positions chained), tail
// sentinel.  Returns the corrected position 't' seconds into move 'idx'.
#define HMAX 16
double __visible
harness_queue(struct stepper_kinematics *sk, int n, double *move_t
              , double *start_v, double *accel, double start_pos
              , int idx, double t)
{
    struct trapq tq;
    struct move mv[HMAX + 2];
    if (n > HMAX || idx < 0 || idx >= n)
        return 0.;
    struct list_node *root = &tq.moves.root;
    double pt = 1., p = start_pos;
    mv[0] = (struct move){0., 0., 0., 0., start_pos, {0, 0}};
    for (int i = 0; i < n; i++) {
        mv[i + 1] = (struct move){pt, move_t[i], start_v[i], .5 * accel[i]
                                  , p, {0, 0}};
        pt += move_t[i];
        p += (start_v[i] + .5 * accel[i] * move_t[i]) * move_t[i];
    }
    mv[n + 1] = (struct move){pt, 1e9, 0., 0., p, {0, 0}};
    struct list_node *prev = root;
    for (int i = 0; i < n + 2; i++) {
        mv[i].node.prev = prev;
        prev->next = &mv[i].node;
        prev = &mv[i].node;
    }
    prev->next = root;
    root->prev = prev;
    struct trapq *saved = inner.tq;
    inner.tq = &tq;
    double r = sk->calc_position_cb(sk, &mv[idx + 1], t);
    inner.tq = saved;
    return r;
}

// tests/test_web_shift.py: the shift for a position and a signed velocity,
// and the sine table it reads
double __visible
harness_shift(struct stepper_kinematics *sk, double pos, double v)
{
    return ps_shift(container_of(sk, struct phase_sk, sk), pos, v);
}

double __visible
harness_lut(int i)
{
    ps_lut_init();
    return ps_sin_lut[i];
}
