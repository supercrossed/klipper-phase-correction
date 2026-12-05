// Stub: a move of constant acceleration along one motor
struct trapq { int unused; };
struct move {
    double print_time, move_t;
    double start_v, half_accel;
    double start_pos;
};
