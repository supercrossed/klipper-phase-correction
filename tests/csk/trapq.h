// Stub: moves of constant acceleration along one motor, linked like
// Klipper's trapq (list.h) so that phase_sk.c can walk back over them
struct list_node { struct list_node *next, *prev; };
struct list_head { struct list_node root; };
#define list_prev_entry(pos, member) \
    container_of((pos)->member.prev, typeof(*(pos)), member)
#define list_next_entry(pos, member) \
    container_of((pos)->member.next, typeof(*(pos)), member)
struct trapq { struct list_head moves; };
struct move {
    double print_time, move_t;
    double start_v, half_accel;
    double start_pos;
    struct list_node node;
};
