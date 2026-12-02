#!/usr/bin/env python3
"""Exhaustively compare clamp outputs/timings using bench_z80's built runner.

Run tools/bench_z80.py first, then pass full assembly sources as --before/--after.
Only the two clamp routines are assembled in isolation. No driver is modified.
"""
import argparse
import ctypes as ct
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT/'build/z80-bench'


def command(*args):
    subprocess.run([str(a) for a in args],check=True,cwd=ROOT,capture_output=True)


def load_source(path,name):
    text = path.read_text()
    start = text.index('_clamp_fm:')
    end = text.index('_lut_u8:',start)
    source = BUILD/f'clamp-check-{name}.s'
    source.write_text('.module clamp_check\n.area _CODE\n'+text[start:end])
    rel = source.with_suffix('.rel')
    command('sdasz80','-los',rel,source)
    command('sdldz80','-n','-i','-u','-b','_CODE=0x3000',source.with_suffix(''),rel)
    symbols = {}
    for line in source.with_suffix('.rst').read_text().splitlines():
        m = re.match(r'\s*([0-9A-F]{8})\s+.*?\s\d+\s+(_\w+):\s*(?:;.*)?$',line)
        if m:
            symbols[m[2]] = int(m[1],16)
    image = bytearray(65536)
    for line in source.with_suffix('.ihx').read_text().splitlines():
        row = bytes.fromhex(line[1:])
        if row[3]==0:
            addr = int.from_bytes(row[1:3],'big')
            image[addr:addr+row[0]] = row[4:4+row[0]]
    return symbols,image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before',required=True,type=Path)
    parser.add_argument('--after',required=True,type=Path)
    args = parser.parse_args()
    lib = ct.CDLL(str(BUILD/'runner.so'))
    lib.run.argtypes = [ct.c_uint]*5
    lib.result_hl.restype = ct.c_uint
    mem = (ct.c_ubyte*65536).in_dll(lib,'memory')
    report = {}
    for label,path in [('before',args.before),('after',args.after)]:
        symbols,image = load_source(path,label)
        lib.reset_cpu(); mem[:] = image
        report[label] = {}
        for routine,low,high in [('_clamp_fm',256,2047),('_clamp_ssg16',16,4095)]:
            timings = []
            for bits in range(65536):
                signed = bits if bits<32768 else bits-65536
                expected = max(low,min(high,signed))
                elapsed = lib.run(symbols[routine],0,bits,0,0)
                if elapsed<0 or lib.result_hl()!=expected:
                    raise AssertionError(f'{label} {routine}: wrong result for {signed}')
                timings.append(elapsed)
            report[label][routine] = timings
    result = {}
    for routine in report['before']:
        savings = [b-a for b,a in zip(report['before'][routine],report['after'][routine])]
        if min(savings)<0:
            raise AssertionError(f'{routine}: a slower input was found')
        result[routine] = {'inputs':65536,'all_outputs_correct':True,
                          'no_input_slower':True,'saved_t_per_call':sorted(set(savings))}
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
