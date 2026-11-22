"""Apply the Chaotic 32X source overlay to a separate pinned upstream checkout."""

import argparse
from pathlib import Path
import shutil
import subprocess


OVERLAY = Path(__file__).resolve().parent
BASE = "bf1ca098209696c79fecf7339e2c239e45f1619f"
MISTER = "b438679e897eecca6926fff22083d6f86a8265a3"
CORE = Path("src/fpga/core")
PROFILE = "sdcard/Cores/Chaotic.32XProbe"


def git(checkout, *args):
    return subprocess.run(
        ["git", "-C", str(checkout), *args], check=True, capture_output=True, text=True,
    ).stdout.strip()


def prepare(checkout):
    submodule = checkout / CORE / "rtl/S32X_MiSTer"
    for repo, commit in ((checkout, BASE), (submodule, MISTER)):
        if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
            raise ValueError(f"Expected a separate checkout at {repo}")
        if git(repo, "rev-parse", "HEAD") != commit or git(repo, "status", "--porcelain"):
            raise ValueError(f"Expected a clean checkout at {commit}")

    files = {
        "src/pocket_stream.sv": CORE / "pocket_stream.sv",
        "src/0013-sdram-port3-fairness.patch": CORE / "rtl/patches/0013-sdram-port3-fairness.patch",
        "sim/run.py": Path("sim/pocket_stream/run.py"),
        "sim/sim_models.v": Path("sim/pocket_stream/sim_models.v"),
        "sim/tb_pocket_stream.sv": Path("sim/pocket_stream/tb_pocket_stream.sv"),
        f"{PROFILE}/core.json": Path("core.json"),
        f"{PROFILE}/data.json": Path("data.json"),
        f"{PROFILE}/info.txt": Path("info.txt"),
        f"{PROFILE}/icon.bin": Path("dist/icon.bin"),
        "sdcard/Platforms/chaotic32xprobe.json": Path("dist/platforms/chaotic32xprobe.json"),
        "sdcard/Platforms/_images/chaotic32xprobe.bin": Path("dist/platforms/_images/chaotic32xprobe.bin"),
    }
    replaceable = {Path("core.json"), Path("data.json"), Path("info.txt"), Path("dist/icon.bin")}
    for name in files.values():
        target = checkout / name
        if target.is_symlink() or not target.resolve().is_relative_to(checkout):
            raise ValueError(f"Expected a regular path within the checkout: {target.name}")
        if name not in replaceable and target.exists():
            raise ValueError(f"Expected a new file within the checkout: {target.name}")

    patch = str(OVERLAY / "quartus-stream-integration.patch")
    git(checkout, "apply", "--check", patch)
    git(checkout, "apply", patch)
    for source, name in files.items():
        target = checkout / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(OVERLAY / source, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="Clean upstream clone with its pinned submodule initialized")
    args = parser.parse_args()
    try:
        prepare(args.checkout.resolve(strict=True))
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"Cannot prepare the upstream core: {error.stderr.strip()}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Cannot prepare the upstream core: {error}\n")
    print("Applied Chaotic 32X RTL, Quartus configuration, transport simulation and probe profile.")


if __name__ == "__main__":
    main()
