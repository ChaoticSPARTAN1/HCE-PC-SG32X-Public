"""CLI uses the same bounded core as the GUI."""
import argparse
from .core import Plan, Cancellation, inspect_owned_inputs, Status
from .game_install import convert_maps, prepare_game

def main() -> int:
    parser = argparse.ArgumentParser(description="HCE+PC-SG32X owned-input installer")
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--xbox-input", help="Owned Xbox CE ISO (.iso/.xiso) or extracted maps folder")
    parser.add_argument("--pc-input", help="Owned PC Halo maps folder")
    parser.add_argument("--output")
    parser.add_argument("--startup-binary", help="User-supplied 32X startup binary for cartridge builds")
    parser.add_argument("--title-badge", help="Optional user-supplied PNG for the animated 32X title badge")
    parser.add_argument("--banshee-bake", help="Reuse a verified sprite bake for the included PC Banshee")
    parser.add_argument("--pc-vehicle-bake", help="Reuse verified sprite bakes for the included PC Banshee, Rocket Warthog and turret")
    parser.add_argument("--streamed-everdrive", action="store_true",
                        help="Also build EverDrive and Pocket launchers with a shared all-map data pack")
    operation_group = parser.add_mutually_exclusive_group()
    operation_group.add_argument("--inspect-inputs", action="store_true",
                        help="Inspect and hash sources without claiming a game build")
    operation_group.add_argument("--convert-maps", action="store_true", help="Prepare all 19 map packets")
    operation_group.add_argument("--prepare-assets", action="store_true", help="Cook owned map, menu, audio and gameplay packets")
    operation_group.add_argument("--diagnostic-map", type=int, choices=range(19),
                                 help="Link one development cartridge using a source registry map ID")
    args = parser.parse_args()
    if args.streamed_everdrive and (args.gui or args.inspect_inputs or args.convert_maps or
                                   args.prepare_assets or args.diagnostic_map is not None):
        parser.error("--streamed-everdrive requires a full cartridge build")
    if args.gui:
        from .gui import launch_project
        launch_project()
        return 0
    map_options = {} if args.diagnostic_map is None else {"maps": (args.diagnostic_map,), "diagnostic_subset": True}
    plan = Plan(args.xbox_input, args.pc_input, args.output, title_badge=args.title_badge,
                banshee_bake=args.banshee_bake, pc_vehicle_bake=args.pc_vehicle_bake,
                startup_binary=args.startup_binary, **map_options)
    cancellation = Cancellation()
    if args.inspect_inputs:
        result = inspect_owned_inputs(plan, cancellation)
    elif args.convert_maps:
        result = convert_maps(plan, cancellation)
    else:
        result = prepare_game(plan, cancellation, link_cartridges=not args.prepare_assets,
                              link_stream=args.streamed_everdrive)
    print(f"{result.status.value}: {result.stage}: {result.detail}")
    if result.status == Status.OK and args.inspect_inputs:
        print(f"{result.payload['maps']} maps; {result.payload['input_files']} source files")
        print("Source manifest SHA-256: " + result.payload["source_manifest_digest"])
    elif result.payload and "output" in result.payload:
        print(result.payload["output"])
    if result.payload:
        for entry in result.payload.get("over_limit", result.payload.get("over_storage_limit", ())):
            print(f"{entry['map']}: {entry['detail']}")
    return 0 if result.status == Status.OK else 2

if __name__ == "__main__":
    raise SystemExit(main())
