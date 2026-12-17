#!/usr/bin/env python3
"""Full-course verification for the pure-Aun MDXNT driver & PC-88 HAL:

1. Compiles `examples/demo.mml` to `.mdxt` and runs a complex 300-tick
   BGM + SE hijack + SSG blip + stop/restart scenario on the C99 reference
   driver (`src/mdxnt_drv.c`).
2. Runs the exact same scenario on `src/mdxnt_drv.aun` via `aun test`
   (host IR interpreter) and asserts bit-exact OPN write-stream & final
   register parity against C99.
3. Compiles `src/mdxnt_drv.aun` to WebAssembly (`wasm32`, both StaticBss
   and `--context` builds) and executes the compiled `.wasm` binary on
   Node.js, asserting 1-for-1 OPN `(reg, val)` write-trace equality with C99.
4. Verifies SDCC-free standalone builds across multiple Aun targets:
   - Z80 PC-8801mkIISR (`src/mdxnt_drv.aun` + `hal/pc88_sr/mdxnt_hal_pc88.aun`)
   - WebAssembly (`wasm32`, `--format wasm` & `--context`)
   - ARM Cortex-M33 (`arm(cortex_m33)`)
   - AArch64 (`aarch64`, `--format elf-s`)
   - MOS 6502 (`mos6502`)
   - JieLi pi32v2 (`pi32v2(r3)`)
   - Motorola 68000 (`m68k`, big-endian)
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "aun-test"
AUN_BIN = ROOT / "third_party" / "aun" / "target" / "release" / "aun"

# 2-channel SE (SSG ch.B & ch.C) exercising hijack and automatic BGM restore
SE_BYTES = bytes([
    0x4D, 0x44, 0x58, 0x54, 6, 220,
    0, 0,
    0, 0, 0, 0, 0, 0, 0, 0,
    20, 0,   # ch E (SSG ch.B)
    31, 0,   # ch F (SSG ch.C)
    # ch E: @2, v13, q6, note 60 (4t), note 64 (4t), end
    0xFD, 2, 0xFB, 13, 0xF8, 6, 0xBC, 3, 0xC0, 3, 0xF1, 0, 0,
    # ch F: @5, v11, P1 w12 (noise), note 48 (6t), end
    0xFD, 5, 0xFB, 11, 0xED, 1, 12, 0xB0, 5, 0xF1, 0, 0,
])


def run_cmd(cmd, cwd=ROOT):
    res = subprocess.run(
        [str(c) for c in cmd],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"Command failed ({res.returncode}): {' '.join(str(c) for c in cmd)}\n"
            f"--- stdout ---\n{res.stdout}\n--- stderr ---\n{res.stderr}"
        )
    return res


def ensure_aun():
    if not AUN_BIN.exists():
        print("[aun] Building aun CLI from third_party/aun ...")
        run_cmd([
            "cargo", "build", "--release",
            "--manifest-path", ROOT / "third_party" / "aun" / "Cargo.toml",
            "-p", "aun-cli",
        ])
    return AUN_BIN


def fmt_c_array(data: bytes) -> str:
    return ", ".join(f"0x{b:02X}u" for b in data)


def fmt_aun_array(data: bytes) -> str:
    return ", ".join(f"0x{b:02X}u8" for b in data)


def run_c99_reference(demo_bytes: bytes):
    c_src = BUILD / "c_parity.c"
    c_bin = BUILD / "c_parity"
    c_src.write_text(f"""\
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "mdxnt.h"

static uint8_t s_regs[256];
static uint32_t s_count = 0;
static uint32_t s_trace_hash = 2166136261u;
static uint16_t s_trace[65536];

void mdxnt_opn_write(uint8_t reg, uint8_t val) {{
    s_regs[reg] = val;
    if (s_count < 65536u) {{
        s_trace[s_count] = (uint16_t)(((uint16_t)reg << 8) | val);
    }}
    s_trace_hash ^= reg;
    s_trace_hash *= 16777619u;
    s_trace_hash ^= val;
    s_trace_hash *= 16777619u;
    s_count++;
}}

void mdxnt_hw_enable_irq(uint8_t init_tb) {{ (void)init_tb; }}
void mdxnt_hw_disable_irq(void) {{}}
void mdxnt_hw_ack_timer_b(void) {{}}
void mdxnt_enter_crit(void) {{}}
void mdxnt_leave_crit(void) {{}}

static const uint8_t DEMO[] = {{ {fmt_c_array(demo_bytes)} }};
static const uint8_t SE[] = {{ {fmt_c_array(SE_BYTES)} }};

int main(void) {{
    memset(s_regs, 0, sizeof(s_regs));
    mdxnt_init();
    mdxnt_play_bgm(DEMO);
    for (uint16_t t = 0; t < 300; ++t) {{
        if (t == 40) mdxnt_play_se(SE);
        if (t == 100) mdxnt_ssg_blip(0, 300, 14, 3);
        if (t == 160) mdxnt_stop_se();
        if (t == 220) mdxnt_ssg_blip(1, 200, 12, 2);
        if (t == 260) mdxnt_stop_bgm();
        if (t == 270) mdxnt_play_bgm(DEMO);
        mdxnt_tick_isr();
    }}
    mdxnt_shutdown();

    uint32_t reg_hash = 2166136261u;
    for (uint16_t i = 0; i < 256; ++i) {{
        reg_hash ^= s_regs[i];
        reg_hash *= 16777619u;
    }}

    printf("{{\\"count\\": %u, \\"trace_hash\\": %u, \\"reg_hash\\": %u, \\"trace\\": [",
           s_count, s_trace_hash, reg_hash);
    for (uint32_t i = 0; i < s_count; ++i) {{
        printf("%s%u", i ? "," : "", s_trace[i]);
    }}
    printf("]}}\\n");
    return 0;
}}
""")
    cc = os.environ.get("CC", "gcc")
    run_cmd([
        cc, "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
        "-Iinclude", "-DMDXNT_MOCK_HAL",
        ROOT / "src" / "mdxnt_drv.c", c_src, "-o", c_bin,
    ])
    out = run_cmd([c_bin]).stdout
    return json.loads(out)


def verify_aun_interp_parity(aun_bin: Path, demo_bytes: bytes, ref: dict):
    aun_src = BUILD / "aun_parity.aun"
    aun_src.write_text(f"""\
// Auto-generated C99 parity test for `src/mdxnt_drv.aun`

static mut S_REGS: [u8; 256];
static mut S_COUNT: u32 = 0u32;
static mut S_TRACE_HASH: u32 = 2166136261u32;

pub fn mdxnt_opn_write(reg: u8, val: u8) {{
    S_REGS[reg] = val;
    S_TRACE_HASH = (S_TRACE_HASH ^ (reg as u32)) *% 16777619u32;
    S_TRACE_HASH = (S_TRACE_HASH ^ (val as u32)) *% 16777619u32;
    S_COUNT = S_COUNT +% 1u32;
}}

pub fn mdxnt_hw_enable_irq(_init_tb: u8) {{}}
pub fn mdxnt_hw_disable_irq() {{}}
pub fn mdxnt_hw_ack_timer_b() {{}}
pub fn mdxnt_enter_crit() {{}}
pub fn mdxnt_leave_crit() {{}}

const DEMO: [u8; {len(demo_bytes)}] = [ {fmt_aun_array(demo_bytes)} ];
const SE: [u8; {len(SE_BYTES)}] = [ {fmt_aun_array(SE_BYTES)} ];

#[test]
fn test_demo_c99_bit_exact_parity() {{
    for i in 0u16..256u16 {{
        S_REGS[i] = 0u8;
    }}
    S_COUNT = 0u32;
    S_TRACE_HASH = 2166136261u32;

    mdxnt_init();
    mdxnt_play_bgm(&DEMO);
    for t in 0u16..300u16 {{
        if t == 40u16 {{ mdxnt_play_se(&SE); }}
        if t == 100u16 {{ mdxnt_ssg_blip(0u8, 300u16, 14u8, 3u8); }}
        if t == 160u16 {{ mdxnt_stop_se(); }}
        if t == 220u16 {{ mdxnt_ssg_blip(1u8, 200u16, 12u8, 2u8); }}
        if t == 260u16 {{ mdxnt_stop_bgm(); }}
        if t == 270u16 {{ mdxnt_play_bgm(&DEMO); }}
        mdxnt_tick_isr();
    }}
    mdxnt_shutdown();

    let mut reg_hash: u32 = 2166136261u32;
    for i in 0u16..256u16 {{
        reg_hash = (reg_hash ^ (S_REGS[i] as u32)) *% 16777619u32;
    }}

    assert!(S_COUNT == {ref["count"]}u32);
    assert!(S_TRACE_HASH == {ref["trace_hash"]}u32);
    assert!(reg_hash == {ref["reg_hash"]}u32);
}}
""")
    run_cmd([aun_bin, "test", ROOT / "src" / "mdxnt_drv.aun", aun_src])
    print(f"[PASS] Aun interpreter parity with C99 ({ref['count']} OPN writes, FNV-1a={ref['trace_hash']:#010x})")


def verify_wasm_codegen_parity(aun_bin: Path, demo_bytes: bytes, ref: dict):
    wasm_app = BUILD / "wasm_parity.aun"
    wasm_out = BUILD / "out_wasm"
    wasm_ctx_out = BUILD / "out_wasm_ctx"
    wasm_app.write_text(f"""\
target web : wasm32 {{}}

extern "asm" {{
    fn host_opn_write(reg: u8 in stack, val: u8 in stack);
}}

pub fn mdxnt_opn_write(reg: u8, val: u8) {{
    host_opn_write(reg, val);
}}
pub fn mdxnt_hw_enable_irq(_init_tb: u8) {{}}
pub fn mdxnt_hw_disable_irq() {{}}
pub fn mdxnt_hw_ack_timer_b() {{}}
pub fn mdxnt_enter_crit() {{}}
pub fn mdxnt_leave_crit() {{}}

const DEMO: [u8; {len(demo_bytes)}] = [ {fmt_aun_array(demo_bytes)} ];
const SE: [u8; {len(SE_BYTES)}] = [ {fmt_aun_array(SE_BYTES)} ];

pub fn run_scenario() {{
    mdxnt_init();
    mdxnt_play_bgm(&DEMO);
    for t in 0u16..300u16 {{
        if t == 40u16 {{ mdxnt_play_se(&SE); }}
        if t == 100u16 {{ mdxnt_ssg_blip(0u8, 300u16, 14u8, 3u8); }}
        if t == 160u16 {{ mdxnt_stop_se(); }}
        if t == 220u16 {{ mdxnt_ssg_blip(1u8, 200u16, 12u8, 2u8); }}
        if t == 260u16 {{ mdxnt_stop_bgm(); }}
        if t == 270u16 {{ mdxnt_play_bgm(&DEMO); }}
        mdxnt_tick_isr();
    }}
    mdxnt_shutdown();
}}
""")
    run_cmd([
        aun_bin, "build", "--release", "--format", "wasm",
        "-o", wasm_out,
        wasm_app, ROOT / "src" / "mdxnt_drv.aun",
    ])
    run_cmd([
        aun_bin, "build", "--release", "--format", "wasm", "--context",
        "-o", wasm_ctx_out,
        wasm_app, ROOT / "src" / "mdxnt_drv.aun",
    ])

    wasm_files = list(wasm_out.glob("*.wasm"))
    assert len(wasm_files) == 1, f"Expected 1 .wasm file in {wasm_out}, found {wasm_files}"
    wasm_path = wasm_files[0]

    node = shutil.which("node")
    if not node:
        print("[SKIP] node not found; skipped executing compiled wasm32 binary")
        return

    runner_js = BUILD / "run_wasm.mjs"
    runner_js.write_text("""\
import fs from 'node:fs';
const wasmPath = process.argv[2];
const bytes = fs.readFileSync(wasmPath);
const trace = [];
const { instance } = await WebAssembly.instantiate(bytes, {
    env: {
        host_opn_write(reg, val) {
            trace.push(((reg & 0xff) << 8) | (val & 0xff));
        },
    },
});
instance.exports.run_scenario();
process.stdout.write(JSON.stringify(trace));
""")
    wasm_trace = json.loads(run_cmd([node, runner_js, wasm_path]).stdout)
    c_trace = ref["trace"]
    if wasm_trace != c_trace:
        for idx, (a, b) in enumerate(zip(wasm_trace, c_trace)):
            if a != b:
                raise AssertionError(
                    f"Wasm vs C99 OPN write mismatch at index {idx}: "
                    f"wasm=(0x{a>>8:02x}, 0x{a&0xff:02x}) vs c99=(0x{b>>8:02x}, 0x{b&0xff:02x})"
                )
        raise AssertionError(f"Wasm vs C99 write count mismatch: {len(wasm_trace)} vs {len(c_trace)}")
    print(f"[PASS] Compiled wasm32 binary matches C99 1-for-1 ({len(wasm_trace)} OPN writes, + --context build OK)")


def verify_multitarget_builds(aun_bin: Path):
    # 1. PC-8801mkIISR Z80 standalone binary (driver + PC-88 Aun HAL, ZERO SDCC)
    pc88_app = BUILD / "pc88_standalone.aun"
    pc88_app.write_text("""\
target pc88sr : z80 {
    space MainRam   @ 0x0100..0xBFFF;
    stack MainStack @ 0xBE00..0xBFFF;

    interrupt_controller Pc88Int {
        disable => asm!("di");
        enable  => asm!("ei");
        source Sound @ im2(0xF308) { rearm => io_out(0xE4, 0x05); }
    }
}

const MINI_SONG: [u8; 29] = [
    0x4Du8, 0x44u8, 0x58u8, 0x54u8, 6u8, 220u8,
    0u8, 0u8,
    0u8, 0u8, 0u8, 0u8, 0u8, 0u8,
    20u8, 0u8,
    0u8, 0u8, 0u8, 0u8,
    0xFDu8, 0u8, 0xFBu8, 12u8, 0xB0u8, 7u8, 0xF1u8, 0u8, 0u8,
];

#[interrupt(Sound)]
fn on_sound_irq() {
    mdxnt_pc88_sound_isr();
}

pub fn main() {
    mdxnt_init();
    mdxnt_play_bgm(&MINI_SONG);
    mdxnt_play_se(&MINI_SONG);
    let _a: u8 = mdxnt_bgm_active() ^ mdxnt_se_busy();
    mdxnt_ssg_blip(0u8, 300u16, 12u8, 2u8);
    mdxnt_stop_se();
    mdxnt_stop_bgm();
    mdxnt_shutdown();
}
""")
    # Verify both debug (non-inlined re-entrancy checks) and release standalone builds
    run_cmd([
        aun_bin, "build", "--format", "bin",
        "-o", BUILD / "out_z80_pc88_debug",
        pc88_app,
        ROOT / "src" / "mdxnt_drv.aun",
        ROOT / "hal" / "pc88_sr" / "mdxnt_hal_pc88.aun",
    ])
    run_cmd([
        aun_bin, "build", "--release", "--format", "bin",
        "-o", BUILD / "out_z80_pc88",
        pc88_app,
        ROOT / "src" / "mdxnt_drv.aun",
        ROOT / "hal" / "pc88_sr" / "mdxnt_hal_pc88.aun",
    ])
    manifest = json.loads((BUILD / "out_z80_pc88" / "pc88_standalone.manifest.json").read_text())
    drv_clones = [
        k for k in manifest.get("resident_symbol_sizes", {})
        if "__isr_p" in k and k.startswith("mdxnt_drv__")
    ]
    assert not drv_clones, f"Unexpected driver ISR clones in pc88_standalone: {drv_clones}"
    print(
        f"[PASS] Z80 PC-8801mkIISR standalone build (debug + release, "
        f"binary={manifest['binary_size']}B, driver __isr_p clones=0, no SDCC)"
    )

    # 1b. Z80 standalone build whose ISR root is an #[isr_entry] called via function pointer
    #     (matching crt0's IM 2 INT 4 dispatcher in bbb88).
    pc88_fnptr = BUILD / "pc88_fnptr_isr.aun"
    pc88_fnptr.write_text("""\
target pc88sr : z80 {
    space MainRam   @ 0x0100..0xBFFF;
    stack MainStack @ 0xBE00..0xBFFF;
}

const MINI_SONG: [u8; 29] = [
    0x4Du8, 0x44u8, 0x58u8, 0x54u8, 6u8, 220u8,
    0u8, 0u8,
    0u8, 0u8, 0u8, 0u8, 0u8, 0u8,
    20u8, 0u8,
    0u8, 0u8, 0u8, 0u8,
    0xFDu8, 0u8, 0xFBu8, 12u8, 0xB0u8, 7u8, 0xF1u8, 0u8, 0u8,
];

type IsrFn = extern "asm" fn() clobbers(AF, BC, DE, HL, IX, IY);
static mut G_SOUND_ISR_PTR: u16 = 0u16;

#[isr_entry]
pub fn on_sound_isr_entry() {
    mdxnt_pc88_sound_isr();
}

pub fn main() {
    let fp: IsrFn = on_sound_isr_entry;
    G_SOUND_ISR_PTR = fp.addr();
    mdxnt_init();
    mdxnt_play_bgm(&MINI_SONG);
    mdxnt_play_se(&MINI_SONG);
    let _a: u8 = mdxnt_bgm_active() ^ mdxnt_se_busy();
    mdxnt_ssg_blip(0u8, 300u16, 12u8, 2u8);
    mdxnt_stop_se();
    mdxnt_stop_bgm();
    mdxnt_shutdown();
}
""")
    run_cmd([
        aun_bin, "build", "--release", "--format", "bin",
        "-o", BUILD / "out_z80_pc88_fnptr",
        pc88_fnptr,
        ROOT / "src" / "mdxnt_drv.aun",
        ROOT / "hal" / "pc88_sr" / "mdxnt_hal_pc88.aun",
    ])
    fnptr_manifest = json.loads((BUILD / "out_z80_pc88_fnptr" / "pc88_fnptr_isr.manifest.json").read_text())
    fnptr_drv_clones = [
        k for k in fnptr_manifest.get("resident_symbol_sizes", {})
        if "__isr_p" in k and k.startswith("mdxnt_drv__")
    ]
    assert not fnptr_drv_clones, f"Unexpected driver ISR clones in pc88_fnptr_isr: {fnptr_drv_clones}"
    print(
        f"[PASS] Z80 PC-8801mkIISR fnptr #[isr_entry] build "
        f"(binary={fnptr_manifest['binary_size']}B, driver __isr_p clones=0)"
    )

    # 2. Additional multi-target builds (ARM Cortex-M33, AArch64, MOS 6502, Motorola 68000)
    mock_hal_common = """\
static mut S_LAST_OPN: u8 = 0u8;
#[reentrant]
pub(crate) fn mdxnt_opn_write(reg: u8, val: u8) { S_LAST_OPN = reg ^ val; }
pub(crate) fn mdxnt_hw_enable_irq(_init_tb: u8) {}
pub(crate) fn mdxnt_hw_disable_irq() {}
pub(crate) fn mdxnt_hw_ack_timer_b() {}
pub(crate) fn mdxnt_enter_crit() {}
pub(crate) fn mdxnt_leave_crit() {}

const MINI_SONG: [u8; 29] = [
    0x4Du8, 0x44u8, 0x58u8, 0x54u8, 6u8, 220u8,
    0u8, 0u8,
    0u8, 0u8, 0u8, 0u8, 0u8, 0u8,
    20u8, 0u8,
    0u8, 0u8, 0u8, 0u8,
    0xFDu8, 0u8, 0xFBu8, 12u8, 0xB0u8, 7u8, 0xF1u8, 0u8, 0u8,
];
"""
    targets = [
        (
            "arm_m33",
            """\
target pico2 : arm(cortex_m33) {
    space Flash @ 0x10000000..0x1003FFFF;
    space Sram  @ 0x20000000..0x2003FFFF;
    stack MainStack @ 0x2003C000..0x2003FFFF;
    interrupt_controller Nvic {
        disable => asm!("cpsid i");
        enable  => asm!("cpsie i");
        source TimerIrq0 @ vector(0x0040);
    }
}
""",
            """\
#[interrupt(TimerIrq0)]
fn on_timer() { mdxnt_tick_isr(); }
pub fn main() {
    mdxnt_init();
    mdxnt_play_bgm(&MINI_SONG);
    mdxnt_shutdown();
}
""",
            [],
        ),
        (
            "aarch64",
            "target linux_a64 : aarch64 {}\n",
            """\
pub fn run_demo() {
    mdxnt_init();
    mdxnt_play_bgm(&MINI_SONG);
    mdxnt_tick_isr();
    mdxnt_shutdown();
}
""",
            ["--format", "elf-s"],
        ),
        (
            "mos6502",
            """\
target generic6502 : mos6502 {
    space ZeroPage @ 0x0000..0x00FF;
    space Ram      @ 0x0200..0x1FFF;
    space PrgRom   @ 0x8000..0xFFFF;
    stack HwStack  @ 0x0100..0x01FF;
    interrupt_controller NesInt {
        disable => asm!("sei");
        enable  => asm!("cli");
        source Nmi @ vector(0xFFFA);
    }
}
""",
            """\
#[interrupt(Nmi)]
fn on_nmi() { mdxnt_tick_isr(); }
pub fn main() {
    mdxnt_init();
    mdxnt_play_bgm(&MINI_SONG);
    mdxnt_shutdown();
}
""",
            [],
        ),
        (
            "pi32v2",
            "target fm1 : pi32v2(r3) {}\n",
            """\
pub fn run_demo() {
    mdxnt_init();
    mdxnt_play_bgm(&MINI_SONG);
    mdxnt_tick_isr();
    mdxnt_shutdown();
}
""",
            [],
        ),
        (
            "m68k",
            """\
target md : m68k {
    space Rom @ 0x000000..0x03FFFF;
    space Ram @ 0xFF0000..0xFFF7FF;
    stack MainStack @ 0xFFF800..0xFFFFFF;
    interrupt_controller MdInt {
        disable => asm!("ori.w #$0700, sr");
        enable  => asm!("andi.w #$F8FF, sr");
        source VBlank @ vector(0x0078);
    }
}
""",
            """\
#[interrupt(VBlank)]
fn on_vblank() { mdxnt_tick_isr(); }
pub fn main() {
    mdxnt_init();
    mdxnt_play_bgm(&MINI_SONG);
    mdxnt_shutdown();
}
""",
            [],
        ),
    ]
    for name, target_decl, entry_body, extra_flags in targets:
        app = BUILD / f"target_{name}.aun"
        app.write_text(target_decl + "\n" + mock_hal_common + "\n" + entry_body)
        run_cmd([
            aun_bin, "build", "--release", *extra_flags,
            "-o", BUILD / f"out_{name}",
            app, ROOT / "src" / "mdxnt_drv.aun",
        ])
        print(f"[PASS] Multi-target build: {name}")


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    aun_bin = ensure_aun()

    demo_mdxt = BUILD / "demo.mdxt"
    run_cmd([sys.executable, ROOT / "tools" / "mdxnt_compile.py", ROOT / "examples" / "demo.mml", "-o", demo_mdxt])
    demo_bytes = demo_mdxt.read_bytes()

    ref = run_c99_reference(demo_bytes)
    verify_aun_interp_parity(aun_bin, demo_bytes, ref)
    verify_wasm_codegen_parity(aun_bin, demo_bytes, ref)
    verify_multitarget_builds(aun_bin)
    print("ALL AUN PARITY & MULTI-TARGET TESTS PASSED!")


if __name__ == "__main__":
    main()
