#!/usr/bin/env python3
"""Measure unmodified assembly with an external QUASI88 Z80 interpreter.

Usage: python3 tools/bench_z80.py --quasi88 /path/to/quasi88
No emulator sources are vendored. See tools/z80_bench/README.md.
"""
import argparse
import ctypes as ct
import json
import hashlib
from pathlib import Path
import re
import shutil
import statistics
import subprocess

ROOT = Path(__file__).resolve().parents[1]

def command(*args):
    completed = subprocess.run([str(a) for a in args], cwd=ROOT, capture_output=True, text=True)
    if completed.returncode:
        raise RuntimeError(f'Command failed: {args}\n{completed.stdout}{completed.stderr}')

def song(prefix=b'', duration=255, env=0, tied=False):
    # Six independent streams, one FM voice (CON4), 1..256 ticks/note.
    voice = bytes([1]*4 + [0]*4 + [31]*4 + [0]*8 + [15]*4 + [4,0])
    data = bytearray(b'MDXT\x06\xdc' + (20).to_bytes(2,'little') + bytes(12) + voice)
    for ch in range(6):
        data[8+ch*2:10+ch*2] = len(data).to_bytes(2,'little')
        channel_prefix = prefix[ch] if isinstance(prefix, tuple) else prefix
        data += bytes([0xfd, 0 if ch<3 else env, 0xfb, 12, 0xf8, 8]) + channel_prefix
        note = bytes([0x80+48+ch, duration]) + (b'\xf7' if tied else b'')
        data += note*64 + bytes([0xf1,0,0])
    return bytes(data)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--quasi88', required=True, type=Path)
    ap.add_argument('--driver', type=Path, default=ROOT/'src/mdxnt_drv_z80.s',
                    help='Assembly source to measure (allows isolated experiments).')
    ap.add_argument('--output', type=Path, default=ROOT/'build/z80-bench/results.json')
    args = ap.parse_args()
    build = ROOT/'build/z80-bench'
    build.mkdir(parents=True, exist_ok=True)
    core = args.quasi88.resolve()/'src/pc88'
    for p in [core/'z80.c', *core.glob('z80*.h')]:
        shutil.copyfile(p, build/p.name)
    for p in (ROOT/'tools/z80_bench').glob('*'):
        if p.suffix in ('.c','.h','.s'):
            shutil.copyfile(p, build/p.name)
    command('cc','-O2','-shared','-fPIC','-Iinclude',f'-I{build}', '-DMDXNT_MOCK_HAL',
            build/'runner.c',build/'z80.c','src/mdxnt_drv.c','-o',build/'runner.so')
    for name, source in [('driver',args.driver.resolve()),
                         ('hal',ROOT/'hal/pc88_sr/mdxnt_hal_pc88.s'), ('globals',build/'globals.s')]:
        command('sdasz80','-los',build/f'{name}.rel',source)
    command('sdldz80','-n','-i','-m','-w','-u','-b','_CODE=0x100','-b','_DATA=0x8000',
            '-b','_INITIALIZED=0x8200','-b','_INITIALIZER=0x7000',build/'bench',
            build/'driver.rel',build/'hal.rel',build/'globals.rel')
    symbols = {}
    instructions = {}
    for name in ('driver','hal'):
        for line in (build/f'{name}.rst').read_text().splitlines():
            m = re.match(r'\s*([0-9A-F]{8})\s+.*?\s\d+\s+(_\w+)::?\s*(?:;.*)?$', line)
            if m:
                symbols[m[2]] = int(m[1],16)
            # Source line and instruction text begin at fixed listing column 32.
            m = re.match(r'^\s*([0-9A-F]{8})\s+.*?\[\s*\d+\]\s+(\d+)\s+(.*)',line)
            if m:
                instructions[int(m[1],16)] = {'line':int(m[2]),'source':m[3].strip(),'file':name}
    image = bytearray(65536)
    for line in (build/'bench.ihx').read_text().splitlines():
        row = bytes.fromhex(line[1:])
        if row[3]==0:
            addr = int.from_bytes(row[1:3],'big')
            image[addr:addr+row[0]] = row[4:4+row[0]]
    lib = ct.CDLL(str(build/'runner.so'))
    mem = (ct.c_ubyte*65536).in_dll(lib,'memory')
    zr = (ct.c_ubyte*256).in_dll(lib,'zregs')
    cr = (ct.c_ubyte*256).in_dll(lib,'cregs')
    prof = (ct.c_ulonglong*65536).in_dll(lib,'profile')
    zw = ct.c_uint.in_dll(lib,'zwrites')
    cw = ct.c_uint.in_dll(lib,'cwrites')
    unchanged = ct.c_uint.in_dll(lib,'unchanged_tone_low')
    ztrace = (ct.c_ushort*4096).in_dll(lib,'ztrace')
    ctrace = (ct.c_ushort*4096).in_dll(lib,'ctrace')
    lib.run.argtypes = [ct.c_uint]*5
    lib.result_hl.restype = ct.c_uint
    lib.mdxnt_play_bgm.argtypes = [ct.c_void_p]
    lib.mdxnt_play_se.argtypes = [ct.c_void_p]
    lib.mdxnt_ssg_blip.argtypes = [ct.c_uint8,ct.c_uint16,ct.c_uint8,ct.c_uint8]
    def run(name,a=0,hl=0,de=0,stack=0):
        t = lib.run(symbols[name],a,hl,de,stack)
        if t<0:
            raise RuntimeError(f'{name}: instruction budget exceeded')
        return t
    def parity(case,tick,trace=False):
        if trace and max(zw.value,cw.value)>len(ztrace):
            raise AssertionError(f'{case} tick {tick}: write trace capacity exceeded')
        if trace and (zw.value!=cw.value or ztrace[:zw.value]!=ctrace[:cw.value]):
            raise AssertionError(f'{case} tick {tick}: write trace differs')
        different = [f'{i:02x}:Z80={zr[i]:02x},C={cr[i]:02x}' for i in range(256) if zr[i]!=cr[i]]
        if different:
            raise AssertionError(f'{case} tick {tick}: '+ '; '.join(different))
    command('python3','tools/mdxnt_compile.py','examples/demo.mml','-o',build/'demo.mdxt')
    for code, expected in [(b'\xc9',10),(b'\x00\xc9',14),(b'\xdd\x21\x00\x00\xc9',24),
                           (b'\x06\x02\x10\xfe\xc9',38)]:
        lib.reset_cpu(); mem[0x3000:0x3000+len(code)] = code
        assert lib.run(0x3000,0,0,0,0)==expected, 'Z80 timing sanity check failed'
    lib.reset_cpu(); mem[:] = image
    divide_timings = {'nonnegative':set(), 'negative':set()}
    for bits in range(65536):
        value = bits if bits<32768 else bits-65536
        expected = (abs(value)//16) * (-1 if value<0 else 1)
        elapsed = run('_div16_sym',hl=bits)
        if lib.result_hl() != (expected & 65535):
            raise AssertionError(f'div16 failed for {value}')
        divide_timings['negative' if value<0 else 'nonnegative'].add(elapsed)
    divide_timings = {key:sorted(values) for key,values in divide_timings.items()}
    print(f'div16 exhaustive: 65536 inputs OK; T-states {divide_timings}',flush=True)
    cases = [('idle',None,256),('hold_env0',song(),256),('hold_env2',song(env=2),256),
             ('lfo_all',song(bytes([0xee,0,1,16,0,4])),256),
             ('lfo_fractional',song(bytes([0xee,0,1,1,0,4])),256),
             ('lfo_fm_only',song((bytes([0xee,0,1,16,0,4]),)*3+(b'',)*3),256),
             ('lfo_ssg_only',song((b'',)*3+(bytes([0xee,0,1,16,0,4]),)*3),256),
             ('lfo_speed2',song(bytes([0xee,0,2,16,0,4])),256),
             ('lfo_delay_speed',song(bytes([0xee,6,2,16,0,4])),256),
             ('lfo_count2',song(bytes([0xee,0,1,16,0,2])),256),
             ('lfo_slow_long',song(bytes([0xee,255,255,16,0,254]),tied=True),1024),
             ('lfo_count255',song(bytes([0xee,0,1,16,0,255])),256),
             ('sweep_all',song(bytes([0xf2,1,0])),256),
             ('notes_16ticks',song(duration=15,env=2),1024),
             ('se_blip',song(env=2),512),
             ('demo',(build/'demo.mdxt').read_bytes(),4096)]
    result = {'commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
              'model':'QUASI88 Z80, no memory WAIT, OPN status always ready; includes Timer-B ack and real PC88 HAL; excludes outer IRQ entry/exit',
              'core_sha256':hashlib.sha256((core/'z80.c').read_bytes()).hexdigest(),
              'driver_sha256':hashlib.sha256(args.driver.read_bytes()).hexdigest(),
              'div16_exhaustive':{'inputs':65536,'t_states_including_ret':divide_timings},
              'sizes':{},'cases':{}}
    for name in ('driver','hal'):
        result['sizes'][name] = {m[1]:int(m[2],16) for m in re.finditer(r'^A (\S+) size ([0-9A-F]+)',(build/f'{name}.rel').read_text(),re.M)}
    for case,data,ticks in cases:
        lib.reset_cpu()
        mem[:] = image
        mem[0x8200:0x8205] = image[0x7000:0x7005]
        run('_mdxnt_init'); lib.mdxnt_init()
        buf = ct.create_string_buffer(data) if data else None
        if data:
            mem[0x4000:0x4000+len(data)] = data
            run('_mdxnt_play_bgm',hl=0x4000); lib.mdxnt_play_bgm(buf)
        parity(case,'init')
        se = song(duration=7,env=2)
        sebuf = ct.create_string_buffer(se)
        mem[0x6000:0x6000+len(se)] = se
        prof[:] = [0]*65536
        times=[]; writes=[]; redundant=[]
        for tick in range(ticks):
            if case=='se_blip':
                saved_profile = prof[:]
                if tick%64==0:
                    run('_mdxnt_play_se',hl=0x6000); lib.mdxnt_play_se(sebuf)
                if tick%64==16:
                    run('_mdxnt_ssg_blip',a=1,de=500,stack=(4<<8)|12)
                    lib.mdxnt_ssg_blip(1,500,12,4)
                if tick%64==48:
                    run('_mdxnt_stop_se'); lib.mdxnt_stop_se()
                # API cost is outside ISR accounting.
                prof[:] = saved_profile
            lib.clear_counts()
            times.append(run('_mdxnt_tick_isr'))
            writes.append(zw.value)
            redundant.append(unchanged.value)
            if tick==0:
                first_profile = prof[:]
            lib.mdxnt_tick_isr()
            parity(case,tick,trace=True)
        top = sorted(((v,p) for p,v in enumerate(prof) if v),reverse=True)[:12]
        ranges = [('envelope_step','_step_ssg_env','_ssg_sync_vol'),
                  ('volume_sync','_ssg_sync_vol','_step_channel_ix'),
                  ('ongoing_sequence','_step_channel_ix','_sc_fetch_start'),
                  ('decode_note_commands','_sc_fetch_start','_mdxnt_tick_isr'),
                  ('isr_loop','_mdxnt_tick_isr','_mdxnt_init'),
                  ('hal_write_ack','_mdxnt_opn_write','_mdxnt_hw_enable_irq'),
                  ('lfo_state','_sc_lfo_active','_sc_on_fdirty'),
                  ('dirty_pitch','_sc_on_fdirty','_sc_on_gate'),
                  ('ssg_effective_pitch','_ssg_eff_tp','_ssg_ch_owned_by_bgm'),
                  ('divide16','_div16_sym','_clamp_fm'),
                  ('ssg_tone_write','_ssg_write_tone','_ssg_apply_mixer'),
                  ('fm_freq_write','_fm_write_freq','_next_is_tie')]
        groups = {label:round(sum(prof[p]-first_profile[p] for p in range(symbols[start],symbols[end]))/(ticks-1),2)
                  for label,start,end in ranges}
        entry = {'ticks':ticks,'first_t':times[0], 'min_t':min(times),
                 'median_t':statistics.median(times),'mean_t':round(statistics.mean(times),2),
                 'p95_t':sorted(times)[int((ticks-1)*.95)],'max_t':max(times),
                 'max_tick':times.index(max(times)), 'mean_writes':round(statistics.mean(writes),2),
                 'max_writes':max(writes), 'post_first_groups_t':groups,
                 'post_first_unchanged_ssg_low_writes':round(statistics.mean(redundant[1:]),3), 'parity':'exact ordered write trace and all 256 final registers after every tick',
                 'post_first_max_t':max(times[1:]), 'post_first_mean_t':round(statistics.mean(times[1:]),2),
                 't_states':times, 'writes':writes,
                 'input_sha256':hashlib.sha256(data or b'').hexdigest(),
                 'final_driver_ram_sha256':hashlib.sha256(bytes(mem[0x8000:0x81b2])+bytes(mem[0x8200:0x8205])).hexdigest(),
                 'hold_mean_t':round(statistics.mean(times[1:256]),2) if case.startswith(('hold','lfo','sweep')) else None,
                 'top_instructions':[{'t':v,'pc':hex(p),**instructions.get(p,{})} for v,p in top]}
        result['cases'][case]=entry
        print(f'{case:18} first={times[0]:6} mean={entry["mean_t"]:9.2f} median={entry["median_t"]:7} max={max(times):6} writes={entry["mean_writes"]:5.2f}/{max(writes)} parity=OK',flush=True)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    print('Sizes:',result['sizes'])
    print('Results:',args.output)

if __name__=='__main__':
    main()
