# Upstream hooks (draft proposal, not submitted)

The plugin works on stock Klipper and Kalico, but it reaches into internals
that are not a public API. The C struct layout and the C symbols are
checked at start and when the wrapper attaches (the plugin refuses to start
or disables itself instead of producing wrong steps). The Python-side
internals are only covered by the nightly test against Klipper `master` and
Kalico `main` (`tests/nightly.sh`): a renamed private method raises an error
rather than being detected beforehand. Still, a
small, generic hook in the firmware host code would remove most of the
coupling. This page lists what the plugin depends on today and the smallest
change that would replace each dependency. None of it is specific to phase
correction; the same hooks would serve any per-stepper position filter
(backlash/belt compensation, encoder-based corrections, test tooling).

## What the plugin depends on today

| Dependency | Why | Risk |
|---|---|---|
| Layout of `struct stepper_kinematics` (`itersolve.h`) | The C wrapper is itself a `stepper_kinematics` that forwards to the original one and adds the shift. It is compiled against the installed headers and the layout is verified at attach time (`layout_ok`) | Field order or new fields upstream |
| `syncemitter_get/set_stepper_kinematics`, `syncemitter_get_stepcompress` | Install the wrapper in the step generator without replacing the stepper's own kinematics object (which other code, e.g. `SET_KINEMATIC_POSITION`, `FORCE_MOVE`, replaces and expects back) | New in the motion_queuing rework; names may change |
| `stepcompress_fill(sc, oid, max_error, step_tag, dir_tag)` | Lower the step compression tolerance of a corrected stepper (25 µs → 2 µs, otherwise the correction is compressed away) | Signature is internal; re-fills tags looked up from the MCU |
| `motion_queuing.register_flush_callback` and wrapping `check_step_generation_scan_windows` | Reconcile the wrapper right before every step generation; rescan the generation windows when the wrapper changes them | Private method |
| `tmc.get_phase_offset()` and MSCNT readback | Electrical angle reference | Public enough; Kalico and Klipper both have it |
| `MCU_stepper._syncemitter` (private attribute) | Reach the step generator of a stepper | Private name |
| `queue_step` / `set_next_step_dir` message formats, `itersolve_get_*` accessors | Batch-test decoding and the layout check | Internal |
| `stepper.get_past_mcu_position`, `toolhead.set_max_velocities`, `mcu.stats()` text | Measurements: position mapping, temporary accel limits, host→MCU byte count | Semi-public; text format may change |
| `resonance_tester` probe points and accelerometer names, `display_status.message` | Defaults for the calibration centre and chip, status line | Semi-public |

## Proposal 1: per-stepper position filter (replaces the wrapper)

A function pointer in `struct stepper_kinematics`, applied in itersolve after
`calc_position_cb` and before step generation, in stepper coordinates:

```c
// itersolve.h
typedef double (*sk_filter_cb)(struct stepper_kinematics *sk, void *data,
                               double move_time, double pos, double velocity);
void itersolve_set_position_filter(struct stepper_kinematics *sk,
                                   sk_filter_cb cb, void *data,
                                   double pre_active, double post_active);
```

* `velocity` is the motor velocity at `move_time` (itersolve can compute it
  from the same move), so the filter does not have to evaluate the move
  twice;
* `pre_active` / `post_active` extend the generation windows like
  `gen_steps_pre_active` does for input shaping, so the scan window logic
  stays inside itersolve;
* the filter survives `set_stepper_kinematics` because it belongs to the
  stepper (`MCU_stepper.set_position_filter(...)` in Python), not to the
  kinematics object.

Cost upstream: one branch per evaluated position when no filter is set.

## Proposal 2: per-stepper step compression tolerance

```python
MCU_stepper.set_max_error(seconds)   # None = the configured default
```

A thin Python wrapper around the existing `stepcompress_fill` call that
`MCU_stepper` already makes at connect time. Useful on its own for anyone
testing step timing.

## Proposal 3: documented flush hook

`motion_queuing.register_flush_callback(cb)` exists; what is missing is a
supported way to say "my step generation windows changed, rescan" instead of
wrapping `check_step_generation_scan_windows`. With proposal 1 the windows
come from the filter registration and this is not needed at all.

## Order and scope

1. Proposal 2 first: small, self-contained, no behaviour change by default.
2. Proposal 1 after discussion with the maintainers; it is the one that
   removes the ABI coupling. The plugin would use it when present and fall
   back to the wrapper otherwise (capability detection, see `actuators.py`).
3. Kalico first (plugin-friendly, the plugin is developed against it), then
   Klipper with the same interface.

Phase/coil current control (TMC direct mode) is a separate, much larger
change and is not part of this proposal.
