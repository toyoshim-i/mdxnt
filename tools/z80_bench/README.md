# Z80 baseline benchmark

Run from the repository root:

```sh
python3 tools/bench_z80.py --quasi88 /path/to/quasi88
```

Requires Python 3, a C compiler (`cc`), SDCC's `sdasz80`/`sdldz80`, and an
external QUASI88 source checkout containing `src/pc88/z80.c` and its headers.
The interpreter is copied into ignored `build/z80-bench/` and compiled there;
no third-party emulator sources are checked into this repository.
`quasi88.h` is a minimal standalone adapter for the interpreter's types.

The benchmark links the actual Z80 driver and PC-88 HAL, invokes their public
API, and steps the resulting machine code with QUASI88. It does not implement
its own instruction timings. Small RET, NOP, IX-load and DJNZ timing checks
run before the workloads. The host C driver receives identical inputs; every
ISR tick checks the exact ordered OPN write trace and all 256 register values.
This covers the workloads below, not exhaustive driver equivalence.
The signed divide-by-16 helper is separately checked against truncation toward
zero for all 65536 input bit patterns, recording its timing for each sign.

Measurement conditions:

- OPN status reads always return ready. No YM2203 BUSY stalls, memory WAIT,
  contention, other interrupts, or outer platform IRQ entry/exit are modeled.
- ISR time includes the actual PC-88 Timer-B acknowledge and HAL write delay.
- Calls to init/play/stop/blip are outside the ISR timings and instruction profile.
- No audio chip synthesis is performed. Values are nominal CPU T-states,
  not wall-clock performance of Python or a real-machine measurement.
- At a nominal 3.9936 MHz, divide T-states by 3993.6 to obtain milliseconds.
- Timer-B tick frequency depends on tempo: TB=220 is about 96.3 Hz, not 240 Hz
  (see the compiler's `tempo_to_tb` formula and the driver's init comment).

`build/z80-bench/results.json` contains per-tick timings/write counts, summary
statistics and hot instructions. `--output PATH` selects another result path.
`--driver PATH` measures an alternate assembly source without editing the driver.
`baseline.json` preserves the initial summary without per-tick arrays. It records
the driver commit, interpreter SHA-256 and workload SHA-256 hashes. Compare
results using the same interpreter and inputs. The baseline used the locally
available QUASI88 source; the path is not required to match on another machine.

Workloads:

- `idle`: no active channels, 256 ticks.
- `hold_env0` / `hold_env2`: six channels, 256-tick notes, SSG preset 0 or 2.
- `lfo_all`: six channels, delay 0, speed 1, depth 16, count 4.
- `lfo_fractional`: same with depth 1, exercising SSG divide-by-16 rounding.
- `lfo_fm_only` / `lfo_ssg_only`: only the three FM or SSG channels use LFO.
- `lfo_speed2` / `lfo_delay_speed`: update every two ticks, with delay 0 or 6.
- `lfo_count2` / `lfo_count255`: short reversal period and maximum normalized count.
- `lfo_slow_long`: delay/speed 255, count 254, tied notes across 1024 ticks so
  note boundaries do not continually reset LFO before its delay expires.
- `sweep_all`: six channels, sweep +1 each tick.
- `notes_16ticks`: all six channels retrigger together every 16 ticks.
- `se_blip`: six BGM channels plus two SE channels; SE starts every 64 ticks,
  a four-tick SSG-B blip starts at offset 16, and SE stops at offset 48.
- `demo`: compile and run `examples/demo.mml` for 4096 ticks.

Synthetic songs set q8 and v12, use one CON4 FM voice, and have enough notes
for the measurement window. The first tick includes stream commands, FM voice
loads and six simultaneous note starts. `post_first_*` excludes that first tick;
`hold_mean_t` is ticks 1..255. Demo statistics include the first tick unless
explicitly labeled otherwise. Maxima are observed workload peaks, not a proven
worst-case bound for arbitrary MDXT data.

`post_first_groups_t` attributes exclusive instruction time to selected address
ranges; called helpers are counted in their own ranges, so these groups do not
necessarily sum to total ISR time. `post_first_unchanged_ssg_low_writes` counts
writes to registers 0/2/4 whose value already matched the hardware shadow.

Initial footprint: driver `_CODE` 4028 B, `_DATA` 434 B, initialized RAM 5 B,
and initializer ROM 5 B; PC-88 HAL `_CODE` 105 B. The 4 B of fake platform
globals in the runner are excluded. This is the baseline before the LFO counter
optimization; the current driver uses 3981 B of `_CODE` and the same 439 B RAM.

Evaluate future candidates individually,
reporting code/RAM deltas, average/peak T-state deltas, write counts and parity.

## Adopted LFO counter optimization

`lfo_counter_experiment.patch` removes two redundant zero checks before decrementing
the LFO speed and reversal counters. This change has been adopted in the driver;
the patch is retained as a reference diff and should not be applied again.
When LFO is enabled, speed is nonzero; its counter starts at speed (or 1 during
delay setup) and reloads immediately when decremented to zero. The normalized
reversal count is even and at least 2; its counter starts at half that value
and also reloads immediately on reaching zero. Thus both counters are positive
on entry to their decrement paths. The decrements and zero tests after them remain.

Only internal bookkeeping changes: no FM voice programming, frequency register
write omission, LFO waveform, rounding, or update rate changes are included.
`lfo_counter_experiment.json` records the isolated comparison. Detailed output
and per-tick arrays are in `build/z80-bench/lfo-*.json`. Added profile groups
overlap `ongoing_sequence`; do not sum a parent group and its subgroups.

## Adopted direct-decrement optimization

`lfo_direct_dec_experiment.patch` replaces the two LFO counter load/decrement/store
sequences with `dec CH_LFO_*_CNT(ix)`. The following branch uses the same zero
flag, and neither path needs the decremented value in A. Each replacement reduces
nominal cost from 42 T to 23 T and size from 7 B to 3 B.

The isolated comparison is in `lfo_direct_dec_experiment.json`. Against the
adopted counter-check optimization, code shrinks from 4022 B to 4014 B with
unchanged RAM. All six channels updating every tick save another 228 T/tick.
Exact ordered OPN writes match C, final driver RAM matches the current assembly,
and no measured tick slows across 16 workloads (9728 ticks per variant).
This second optimization has been adopted in the driver. The patch is retained
as a reference diff and should not be applied again. The unchanged-RAM comparison
above refers to the assembly before this second optimization.

## Adopted signed divide-by-16 optimization

`div16_shift_experiment.patch` replaces nibble operations with four arithmetic
right shifts of HL. Negative inputs first receive a bias of 15, preserving
truncation toward zero, including -32768 and -1..-15. BC and IX remain untouched;
callers do not require A or flags returned by the helper.

`div16_shift_experiment.json` compares against the adopted direct-decrement
version. Code falls from 4014 B to 3983 B with unchanged RAM. All 65536 inputs
produce the expected quotient in both versions. Nonnegative inputs take
106 -> 94 T; negative inputs take 147/152 -> 110 T, including RET but excluding
CALL. This helps SSG LFO and SSG detune, not FM LFO. No measured tick slows across
the 16 workloads, and ordered OPN writes and final driver RAM remain identical.
This third optimization has been adopted in the driver. The patch is retained
as a reference diff and should not be applied again.

## Adopted pitch-clamp sign-check optimization

`clamp_sign_experiment.patch` replaces each clamp's `bit 7,h` / conditional
relative jump / `ld a,h` / `or a` sequence with `ld a,h` / `or a` / `jp m`.
The OR already supplies both sign and zero flags. The change saves 1 B per
routine and 2 T for negative inputs or 5 T for nonnegative inputs.

`check_clamps.py` checks the two routines in isolation using the existing
benchmark runner. After building the runner with `tools/bench_z80.py`, run:

```sh
python3 tools/z80_bench/check_clamps.py --before /path/to/before.s --after /path/to/after.s
```

Both versions are checked against the expected clamp result for all 65536
inputs per routine. Per-input timing comparisons reject any slower input.
`clamp_sign_experiment.json` records the full-driver comparison: 3983 -> 3981 B
of code, unchanged RAM, matching ordered OPN writes/final RAM, and no slower
tick across the 16 workloads. This optimization has been adopted in the driver.
The patch is retained as a reference diff and should not be applied again.
