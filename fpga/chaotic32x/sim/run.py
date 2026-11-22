"""Run tb_pocket_stream with Icarus Verilog.

Uses ICARUS_DIR (a directory with bin/iverilog.exe and lib/ivl), or iverilog on PATH. Run
tools/prepare_upstream.sh first so the patched sdram.sv is in the submodule.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

repo = Path(__file__).resolve().parents[2]
here = Path(__file__).resolve().parent
out = repo / 'build' / 'sim' / 'pocket_stream'
out.mkdir(parents=True, exist_ok=True)
icarus = os.environ.get('ICARUS_DIR')
if icarus:
    iverilog = [str(Path(icarus) / 'bin' / 'iverilog'), '-B', str(Path(icarus) / 'lib' / 'ivl')]
    vvp = [str(Path(icarus) / 'bin' / 'vvp'), '-M', str(Path(icarus) / 'lib' / 'ivl')]
    paths = [str(Path(icarus) / 'bin'), os.environ['PATH']]
    if dlls := os.environ.get('ICARUS_DLLS'):
        paths.insert(0, dlls)
    os.environ['PATH'] = os.pathsep.join(paths)
else:
    iverilog, vvp = [shutil.which('iverilog') or 'iverilog'], [shutil.which('vvp') or 'vvp']

NL = '\n'
sdram = (repo / 'src/fpga/core/rtl/S32X_MiSTer/rtl/sdram.sv').read_text().replace('\r\n', NL)
if 'input             mid' not in sdram:
    sys.exit('sdram.sv is unpatched: run tools/prepare_upstream.sh first')


def swap(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


# Icarus portability only (no logic change):
# 1. it can't parse this array assignment pattern; same initial value
sdram = swap(sdram, "reg [24:1] ch_addr[4] = '{4{'1}};",
             "reg [24:1] ch_addr[4];" + NL +
             "initial begin ch_addr[0] = '1; ch_addr[1] = '1; ch_addr[2] = '1; ch_addr[3] = '1; end")
# 2. declarations used before they appear move above their first use
decl = NL.join(["localparam MODE_NORMAL = 2'b00;", "localparam MODE_RESET  = 2'b01;",
                "localparam MODE_LDM    = 2'b10;", "localparam MODE_PRE    = 2'b11;"]) + NL
regs = "reg [1:0] mode;" + NL + "reg [4:0] reset=5'h1f;" + NL
sdram = swap(sdram, decl, '')
sdram = swap(sdram, regs, '')
# 2b. FPGA registers power up at 0; Icarus starts them at X
regs = "reg [1:0] mode = 2'b00;" + NL + "reg [4:0] reset=5'h1f;" + NL
# 3. the inout reg pin gets a register driving a wire
dq = "reg [15:0] sdram_dq_r;" + NL + "assign SDRAM_DQ = sdram_dq_r;" + NL
sdram = swap(sdram, "reg  [3:0] state;" + NL, decl + regs + dq + "reg  [3:0] state = 0;" + NL)
sdram = swap(sdram, 'inout  reg [15:0] SDRAM_DQ', 'inout  wire [15:0] SDRAM_DQ')
sdram = swap(sdram, 'SDRAM_DQ <=', 'sdram_dq_r <=')
sdram = swap(sdram, 'SDRAM_nWE, SDRAM_DQ} <=', 'SDRAM_nWE, sdram_dq_r} <=')
# 4. Icarus sizes an unranged localparam like 4'd0 + 1'd1 as 5 bits (Quartus: 4), which breaks
#    the casex concatenations; give the state constants their 4-bit width explicitly
assert sdram.count('localparam STATE_') == 5
sdram = sdram.replace('localparam STATE_', 'localparam [3:0] STATE_')
(out / 'sdram_icarus.sv').write_text(sdram)

sources = [here / 'tb_pocket_stream.sv', here / 'sim_models.v',
           repo / 'src/fpga/core/pocket_stream.sv', out / 'sdram_icarus.sv']
subprocess.run([*iverilog, '-g2012', '-Wall', '-s', 'tb_pocket_stream', '-o', str(out / 'tb.vvp'),
                *map(str, sources)], check=True)
r = subprocess.run([*vvp, '-n', str(out / 'tb.vvp'), *sys.argv[1:]], cwd=out)
sys.exit(r.returncode)
