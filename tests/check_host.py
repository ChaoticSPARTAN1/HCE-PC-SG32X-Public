"""Build host contracts only; no target tool installation or ROM generation."""
from pathlib import Path
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    cc = shutil.which(args.cc)
    if not cc:
        raise SystemExit("Host C compiler unavailable; supply --cc explicitly")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env["PATH"] = str(Path(cc).parent) + os.pathsep + env.get("PATH", "")
    output = ROOT / "build" / "host"
    output.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "scaffold-manifest.json").read_text(encoding="utf-8-sig"))
    declared = set()
    for header in (ROOT / "runtime" / "include" / "port").glob("*.h"):
        declared.update(re.findall(r"PortStatus\s+(port_\w+)\s*\(", header.read_text()))
    mapped = {f["function"] for f in manifest["functions"] if f["domain"] != "installer"}
    if declared != mapped:
        raise SystemExit(f"Manifest mismatch: missing={declared-mapped}; stale={mapped-declared}")
    for item in manifest["functions"]:
        if not (ROOT / item["file"]).is_file():
            raise SystemExit("Manifest references a missing implementation file")
    sources = sorted((ROOT / "runtime" / "src").glob("*.c"))
    for source in sources:
        if re.search(r"\b(malloc|calloc|realloc|free)\s*\(", source.read_text()):
            raise SystemExit("Runtime allocation violates hot-path contracts")
    for name in ("registry", "stubs", "frontend", "metrics"):
        executable = output / ("test_" + name + (".exe" if os.name == "nt" else ""))
        command = [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2",
                   "-I", str(ROOT / "runtime" / "include"),
                   *map(str, sources), str(ROOT / "tests" / ("test_" + name + ".c")),
                   "-o", str(executable)]
        subprocess.run(command, cwd=ROOT, env=env, check=True)
        subprocess.run([str(executable)], cwd=ROOT, env=env, check=True)
        print("PASS host C " + name)
    subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests",
                    "-p", "test_*.py", "-v"], cwd=ROOT, env=env, check=True)
    print(f"PASS manifest: {len(declared)} C contracts; {len(manifest['functions'])} total entries")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
