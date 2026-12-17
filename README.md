# mdxnt

Clean-room, MIT-licensed **MDX-compatible YM2203 (OPN: FM 3ch + SSG 3ch)** MML compiler and sound driver (portable C99 core, pure Z80 assembly core, and multi-target pure Aun core), with reference **NEC PC-8801mkIISR** HALs in both Z80 assembly and Aun.

## Features
- **Clean-room MIT license**: Safe for both open-source and commercial retro/homebrew releases.
- **Portable C99 core** (`src/mdxnt_drv.c`, `include/mdxnt.h`):
  - 6-channel BGM (FM ch 1–3 + SSG ch A–C) + 2-channel priority SE hijacking (SSG ch B–C) with automatic BGM restoration.
  - Contention-free one-shot SSG voice blips (`mdxnt_ssg_blip`) serviced inside the Timer-B ISR.
  - 4-op FM voices (38-int MUCOM/OPN or 47-int MDX `@N = { ... }` format), logarithmic 16-step FM volume (`FM_VOL_TL`), and accurate YM2203 `CON 0..7` carrier masks.
  - 6 built-in SSG ADSR software envelopes (`@0..@5`) with smooth Release tails, noise mixer (`P0..2`, `w0..31`), detune (`D`), pitch sweep (`_`), software pitch LFO (`M delay,speed,depth,count`), nested repeats (`[ / ]N` up to 4 levels), ties (`&`, `^`), and ratio (`q1..8`) / fixed-tail (`@qN`) gate times.
  - Zero 16-bit software multiply/divide in the Timer-B ISR hot path (4 MHz Z80 friendly).
- **Pure Z80 assembly core** (`src/mdxnt_drv_z80.s`, 3,981 B `_CODE`, 439 B RAM):
  - SDCC `--sdcccall 1` drop-in replacement for `src/mdxnt_drv.c` with bit-exact YM2203 OPN behavior.
- **Multi-target pure Aun core & PC-8801mkIISR Aun HAL** (`src/mdxnt_drv.aun`, `hal/pc88_sr/mdxnt_hal_pc88.aun`):
  - Zero-`unsafe`, SDCC-free Aun driver using `&const [u8]` streams and same-unit `pub(crate)` HAL calls so WPO-ABI eliminates all C/ASM bridge overhead.
  - Compiles standalone across Z80 (PC-8801mkIISR), WebAssembly (`wasm32` / `--context`), ARM Cortex-M33, AArch64, JieLi `pi32v2`, MOS 6502, and Motorola 68000 with bit-exact OPN output parity against `src/mdxnt_drv.c`.
- **Thin PC-8801mkIISR Z80 HAL** (`hal/pc88_sr/mdxnt_hal_pc88.s`, ~110 bytes):
  - YM2203 port `0x44`/`0x45` busy-polling, Timer-B IRQ (`INT 4`) ack/setup, and Port `0x32`/`0xE4` shadow preservation.
- **MML Compilers & Language Server**:
  - **Rust workspace** (`tools/mdxnt-rs/`): byte-for-byte compatible `mdxnt` CLI compiler + `mdxnt-lsp` Language Server (live diagnostics, semantic highlighting, hover docs, completions).
  - **Python 3 compiler** (`tools/mdxnt_compile.py`): zero-dependency fallback compiling `.mml` to `.mdxt` binaries or C headers (`--header`).
- **VS Code Extension & Wasm OPN Player** (`tools/code/`, `tools/mdxnt-wasm/`):
  - One-click compile & play, fast-forward (`0.5x`–`8x`), bar skip/seek, and 6-channel mute/solo powered by the real `src/mdxnt_drv.c` driver + `third_party/ymfm` (`ym2203`) running in WebAssembly (`AudioWorklet`).

## Quick Start

```sh
# Clone with submodules (third_party/ymfm)
git clone --recursive https://github.com/toyoshim-i/mdxnt.git

# Run Python compiler + host mock-OPN driver + Rust compiler + Aun tests
make test

# Run Aun unit tests, C99/Wasm bit-exact parity, and multi-target builds (Z80/Wasm/ARM/AArch64/pi32v2/6502/m68k)
make test-aun

# Build Rust CLI/LSP, Wasm OPN player (requires wasi-sdk), and VS Code extension
make tools

# Optional: verify Z80 SDCC build (requires sdcc / sdasz80)
make check-z80

# Compile MML to a C header (Rust CLI or Python)
tools/mdxnt-rs/target/release/mdxnt --header MY_BGM=examples/demo.mml -o out_mdxt.h
python3 tools/mdxnt_compile.py --header MY_BGM=examples/demo.mml -o out_mdxt.h
```

## Directory Layout
- `include/mdxnt.h` — Public API & HAL hook declarations
- `src/mdxnt_drv.c` — Portable C99 YM2203 OPN sound driver
- `src/mdxnt_drv_z80.s` — Pure Z80 SDCC (`--sdcccall 1`) assembly driver (drop-in replacement for `mdxnt_drv.c`)
- `src/mdxnt_drv.aun` — Multi-target, SDCC-free pure Aun YM2203 OPN sound driver
- `hal/pc88_sr/mdxnt_hal_pc88.s` — PC-8801mkIISR Z80 SDCC HAL
- `hal/pc88_sr/mdxnt_hal_pc88.aun` — PC-8801mkIISR pure Aun HAL (SDCC-free, WPO-ABI)
- `examples/demo.mml` — 6-channel (FM 3ch + SSG 3ch) demo track
- `tools/mdxnt_compile.py` — Python 3 MDX-compatible MML compiler
- `tools/mdxnt-rs/` — Rust MML compiler & LSP ([README](tools/mdxnt-rs/README.md))
- `tools/mdxnt-wasm/` — WebAssembly YM2203 OPN player engine ([README](tools/mdxnt-wasm/README.md))
- `tools/code/` — VS Code extension with LSP & WebAudio player ([README](tools/code/README.md))
- `third_party/aun/` — `toyoshim-i/aun` compiler & toolchain submodule
- `third_party/ymfm/` — `aaronsgiles/ymfm` submodule (BSD-3-Clause, used only by the Wasm preview player)
- `tests/` — Compiler, host mock-OPN driver, and Aun unit/parity/multi-target tests
