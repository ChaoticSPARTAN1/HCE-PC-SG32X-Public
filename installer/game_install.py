"""Installer transactions for the owned-input runtime packets."""

from dataclasses import replace
import json
from pathlib import Path
import tempfile

from . import core, game_cartridge, game_reuse, inputs


MAP_FILES = {"world": "world.bin", "textures": "textures.bin", "hierarchy": "world.bvh",
             "collision": "navigation.ncb", "spawns": "spawns.bin"}


def cartridge_packets(map_directory, gameplay_directory, ui_directory):
    map_directory = Path(map_directory)
    gameplay_directory = Path(gameplay_directory)
    ui_directory = Path(ui_directory)
    map_receipt = json.loads((map_directory / "map-receipt.json").read_text())
    gameplay = json.loads((gameplay_directory / "gameplay-receipt.json").read_text())
    ui = json.loads((ui_directory / "ui-audio-receipt.json").read_text())
    sprite_directory = gameplay_directory
    pc_sprites = gameplay_directory / "pc-vehicle-sprites"
    if map_receipt["edition"] == "pc" and pc_sprites.is_dir():
        sprite_directory = pc_sprites
    sprites = json.loads((sprite_directory / "gameplay-sprite-receipt.json").read_text())
    poses = json.loads((gameplay_directory / "gameplay-fp-pose-receipt.json").read_text())
    vehicles = json.loads((gameplay_directory / "gameplay-vehicle-receipt.json").read_text())
    actor_directory = gameplay_directory
    pc_actors = gameplay_directory / "pc-actor"
    if map_receipt["edition"] == "pc" and pc_actors.is_dir():
        actor_directory = pc_actors
    actors = json.loads((actor_directory / "gameplay-actor-pose-receipt.json").read_text())
    key = map_receipt["key"]
    profile = gameplay["maps"][key]
    if key != map_directory.name or map_receipt["source_sha256"] != profile["cache_sha256"]:
        raise inputs.InputError("Map geometry and gameplay packets refer to different owned cache bytes")
    packets = {
        name: game_cartridge.Packet(map_directory / filename, map_receipt["files"][filename]["sha256"])
        for name, filename in MAP_FILES.items()
    }
    if 'sky.bin' in map_receipt['files']:
        packets['sky'] = game_cartridge.Packet(map_directory / 'sky.bin', map_receipt['files']['sky.bin']['sha256'])
    if 'objectives.ctf' in map_receipt['files']:
        packets['objectives'] = game_cartridge.Packet(map_directory / 'objectives.ctf',
                                                      map_receipt['files']['objectives.ctf']['sha256'])
    if 'teleporters.tlp' in map_receipt['files']:
        packets['teleporters'] = game_cartridge.Packet(map_directory / 'teleporters.tlp',
                                                       map_receipt['files']['teleporters.tlp']['sha256'])
    if 'ladders.ldr' in map_receipt['files']:
        packets['ladders'] = game_cartridge.Packet(map_directory / 'ladders.ldr',
                                                   map_receipt['files']['ladders.ldr']['sha256'])
    if 'menu_ring' in ui:
        packets['menu_ring'] = game_cartridge.Packet(ui_directory / 'menu-ring.mrg1', ui['menu_ring']['sha256'])
    if 'title_badge' in ui:
        packets['title_badge'] = game_cartridge.Packet(ui_directory / 'title-badge.tbd', ui['title_badge']['sha256'])
    if 'map_previews' in ui:
        preview = ui['map_previews'][key]
        preview_root = (ui_directory / 'map-previews').resolve()
        preview_path = (preview_root / preview['file']).resolve()
        if not preview_path.is_relative_to(preview_root):
            raise inputs.InputError("Map preview path escapes its staging directory")
        packets['map_preview'] = game_cartridge.Packet(preview_path, preview['sha256'])
    fx_receipt = gameplay_directory / 'gameplay-fx-receipt.json'
    if fx_receipt.is_file():
        native_fx = json.loads(fx_receipt.read_text())['native_grenade_fx']
        packets['grenade_fx'] = game_cartridge.Packet(gameplay_directory / 'grenade-fx.gfx', native_fx['sha256'])
    muzzle_receipt = gameplay_directory / 'muzzle-fx-receipt.json'
    if muzzle_receipt.is_file():
        muzzle = json.loads(muzzle_receipt.read_text())
        packets['muzzle_fx'] = game_cartridge.Packet(gameplay_directory / 'muzzle-fx.mfx', muzzle['sha256'])
    held_receipt = gameplay_directory / 'held-weapons-receipt.json'
    if held_receipt.is_file():
        held = json.loads(held_receipt.read_text())
        if held['actor_schedule_sha256'] != actors['schedule_sha256']:
            raise inputs.InputError('Held weapons and actor animation schedule differ')
        packets['held_weapons'] = game_cartridge.Packet(gameplay_directory / 'held-weapons.ghl', held['sha256'])
    gameplay_map = gameplay_directory / "maps" / key
    rules_file, rules_sha256 = "gameplay.gmr", gameplay["rules_sha256"]
    if "rules_edition" in profile:
        if profile["rules_edition"] != map_receipt["edition"]:
            raise inputs.InputError("Gameplay rules refer to a different source edition")
        if profile["rules_edition"] == "pc":
            rules_file, rules_sha256 = "gameplay-pc.gmr", gameplay["pc_rules"]["rules_sha256"]
    packets.update(rules=game_cartridge.Packet(gameplay_directory / rules_file, rules_sha256),
                   profile=game_cartridge.Packet(gameplay_map / "profile.gcf", profile["profile_sha256"]),
                   pickups=game_cartridge.Packet(gameplay_map / "pickups.gpk", profile["pickups_sha256"]),
                   sprites=game_cartridge.Packet(sprite_directory / "gameplay-sprites.gsp", sprites["sha256"]),
                   sprite_dimensions=game_cartridge.Packet(sprite_directory / "gameplay-sprite-dimensions.gsd",
                                                           sprites["dimensions_sha256"]),
                   first_person=game_cartridge.Packet(gameplay_directory / "gameplay-fp-poses.gsp", poses["sha256"]),
                   pose_schedule=game_cartridge.Packet(gameplay_directory / "gameplay-fp-poses.gfa", poses["schedule_sha256"]),
                   vehicle_rules=game_cartridge.Packet(gameplay_directory / "gameplay-vehicles.gvr", vehicles["rules_sha256"]),
                   vehicle_placements=game_cartridge.Packet(gameplay_map / "vehicles.gvp", vehicles["maps"][key]["packet_sha256"]),
                   actor_sprites=game_cartridge.Packet(actor_directory / "gameplay-actor-poses.gsp", actors["sprite_sha256"]),
                   actor_dimensions=game_cartridge.Packet(actor_directory / "gameplay-actor-poses.gsd", actors["dimensions_sha256"]),
                   actor_schedule=game_cartridge.Packet(actor_directory / "gameplay-actor-poses.gaa", actors["schedule_sha256"]),
                   ui=game_cartridge.Packet(ui_directory / "ui.gui1", ui["ui"]["sha256"]),
                   audio=game_cartridge.Packet(ui_directory / "audio.gua1", ui["audio"]["sha256"]))
    if 'needler_ammo' in poses:
        packets['first_person'] = game_cartridge.Packet(gameplay_directory / 'gameplay-fp-poses-ammo.gsp',
                                                       poses['needler_ammo']['combined_sha256'])
    return map_receipt["id"], packets


def convert_maps(plan, cancellation, progress=None):
    """Publish a complete set of map packets only after the map stage succeeds."""
    from . import game_maps

    context = core.StageContext(plan, progress=progress)
    checked = core.hash_inputs(context, cancellation)
    if checked.status != core.Status.OK:
        return checked
    try:
        _, _, output = inputs._paths(plan)
        with tempfile.TemporaryDirectory(prefix=".map-packets-", dir=inputs._staging_parent(output)) as temp:
            staging = Path(temp).resolve()
            context.state["game_output"] = staging
            converted = game_maps.bake_map_packs(context, cancellation)
            if converted.status != core.Status.OK:
                return converted
            inputs._check_cancel(cancellation.is_cancelled)
            _, _, current_output = inputs._paths(plan)
            if current_output != output:
                raise inputs.InputError("The output directory changed during conversion")
            manifest = staging / "maps/map-packs.json"
            manifest_hash = game_cartridge.sha(manifest.read_bytes())
            output.mkdir(exist_ok=True)
            destination = output / ("map-packets-" + manifest_hash[:16])
            inputs._reject_reparse(destination)
            if destination.exists():
                raise inputs.InputError("This map packet output already exists. Choose a fresh output folder.")
            (staging / "maps").rename(destination)
            return core.Result(core.Status.OK, "convert_maps",
                               f"Saved {len(converted.payload['maps'])} owned map packet sets",
                               {"output": str(destination), "maps": len(converted.payload["maps"]),
                                "map_manifest_sha256": manifest_hash, "playable_roms": 0})
    except inputs.InputCancelled:
        return core.Result(core.Status.CANCELLED, "convert_maps", "Map conversion cancelled")
    except inputs.InputError as error:
        return core.Result(core.Status.INPUT_ERROR, "convert_maps", str(error))
    except OSError:
        return core.Result(core.Status.IO_ERROR, "convert_maps", "Map packet output could not be saved")


def prepare_game(plan, cancellation, progress=None, *, link_cartridges=False, link_stream=False):
    """Cook source assets and optionally link the explicitly selected cartridge profile."""
    from . import (banshee_bake, game_maps, game_ui, gameplay, gameplay_actor_poses, gameplay_fx, gameplay_held_poses, gameplay_poses,
                   gameplay_sprites, gameplay_vehicles, mounted_fx, muzzle_fx, pc_vehicle_bake)

    shape = core.validate_plan(plan)
    if shape.status != core.Status.OK:
        return shape
    if link_stream and (not link_cartridges or tuple(sorted(plan.maps)) != tuple(range(19))):
        return core.Result(core.Status.INVALID_ARGUMENT, "plan", "A streamed build requires all 19 maps")
    full_plan = replace(plan, maps=tuple(range(19)), diagnostic_subset=False)
    context = core.StageContext(full_plan, progress=progress)
    checked = core.hash_inputs(context, cancellation)
    if checked.status != core.Status.OK:
        return checked
    stage = "game_assets"
    cancelled = cancellation.is_cancelled
    try:
        _, _, output = inputs._paths(plan)
        context = replace(context, plan=plan)
        manifest = context.state["input_manifest"]
        expected = {record["alias"]: record["sha256"] for record in manifest["files"]}
        editions = {inputs.MAPS[map_id][2] for map_id in plan.maps}
        vehicle_bake = banshee_bake.load(plan.banshee_bake or plan.pc_vehicle_bake, expected, cancelled) if "pc" in editions else None
        turret_bakes = (pc_vehicle_bake.load(plan.pc_vehicle_bake, expected, cancelled)
                        if "pc" in editions and plan.pc_vehicle_bake else {})
        if turret_bakes:
            context.state["pc_vehicle_bake_receipts"] = {str(key): receipt for key, (_, receipt) in turret_bakes.items()}
        if vehicle_bake:
            context.state["banshee_bake_receipt"] = vehicle_bake[1]
        recipe = game_reuse.recipe_key(context, link_cartridges, cancelled, stream=link_stream)
        existing = game_reuse.find(output, recipe, cancelled)
        if existing is not None:
            destination, index = existing
            maps = [inputs.MAPS[map_id][0] for map_id in sorted(plan.maps)]
            if (index.get("source_manifest_sha256") != context.state["source_manifest_digest"] or
                    index.get("maps") != maps or bool(index["cartridges"]) != link_cartridges or
                    bool(index.get("streamed")) != link_stream):
                raise inputs.InputError("Existing build does not match this source and map selection")
            game_reuse.check_sources(context, cancelled)
            if link_cartridges:
                game_cartridge.startup_input(plan.startup_binary)
            if inputs._paths(plan)[2] != output:
                raise inputs.InputError("The output directory changed during verification")
            stage = "link_cartridges" if link_cartridges else "game_assets"
            return core.Result(core.Status.OK, stage, "Reused verified owned build",
                               {**index, "output": str(destination), "reused": True})
        with tempfile.TemporaryDirectory(prefix=".game-assets-", dir=inputs._staging_parent(output)) as temp:
            staging = Path(temp).resolve()
            context.state["game_output"] = staging
            converted = game_maps.bake_map_packs(context, cancellation)
            if converted.status != core.Status.OK:
                return converted
            observations = context.state["observations"]
            if progress:
                progress("Gameplay rules and placements", 0, 5)
            gameplay.write_gameplay(gameplay.bake_gameplay(observations, expected, cancelled=cancelled), staging)
            gameplay_vehicles.write_vehicles(gameplay_vehicles.bake_vehicles(observations, expected,
                                                                           cancelled=cancelled), staging)
            if progress:
                progress("Source FX and third-person animation bindings", 1, 5)
            fx = gameplay_fx.bake_fx(observations, expected, cancelled=cancelled)
            mounted_packet, mounted_receipt = mounted_fx.bake_mounted_fx(observations, expected, cancelled)
            fx_receipt_sha256 = gameplay_fx.write_fx(fx, staging, mounted=(mounted_packet, mounted_receipt))
            if progress:
                progress("Character, weapon and vehicle sprites", 2, 5)
            sprite_options = {"cancelled": cancelled, "row_spans": True, "packed_spans": True}
            if "xbox" in editions and (vehicle_bake or turret_bakes):
                gameplay_sprites.write_sprites(
                    gameplay_sprites.bake_sprites(observations, expected, **sprite_options), staging)
                sprite_output = staging / "pc-vehicle-sprites"
                sprite_output.mkdir()
            else:
                sprite_output = staging
            gameplay_sprites.write_sprites(
                gameplay_sprites.bake_sprites(observations, expected, banshee=vehicle_bake,
                                              turrets=turret_bakes, **sprite_options), sprite_output)
            if progress:
                progress("First-person animation frames", 3, 5)
            poses = gameplay_poses.bake_poses(observations, expected, cancelled=cancelled,
                                            row_spans=True, packed_spans=True, pink_needler=True)
            gameplay_poses.write_poses(poses, staging)
            muzzle, muzzle_receipt = muzzle_fx.pack_muzzle_fx(*fx, poses.receipt)
            (staging / 'muzzle-fx.mfx').write_bytes(muzzle)
            (staging / 'muzzle-fx-receipt.json').write_text(json.dumps(muzzle_receipt, indent=2) + '\n', encoding='utf-8')
            if progress:
                progress("Xbox menu art, ring animation and audio", 4, 5)
            ui_context = replace(context, plan=replace(plan, output_root=str(staging)))
            ui_receipt = game_ui.build_ui(ui_context, cancellation, staging / "ui")
            actor_options = {"cancelled": cancelled, "armor_ramps": ui_receipt["ui"]["armor_colors"]["ramps_bgr555"],
                             "packed_spans": True, "pistol_movement": True, "combat": True}
            actor_poses = gameplay_actor_poses.bake_actor_poses(observations, expected, **actor_options)
            gameplay_actor_poses.write_actor_poses(actor_poses, staging)
            if "pc" in editions:
                pc_actors = staging / "pc-actor"
                pc_actors.mkdir()
                pc_poses = gameplay_actor_poses.bake_actor_poses(observations, expected, edition="pc", **actor_options)
                gameplay_actor_poses.write_actor_poses(pc_poses, pc_actors)
            held, held_receipt = gameplay_held_poses.bake_held_weapon_layers(observations, expected,
                                                                          actor_poses.receipt, cancelled, packed_spans=True)
            (staging / 'held-weapons.ghl').write_bytes(held)
            (staging / 'held-weapons-receipt.json').write_text(json.dumps(held_receipt, indent=2) + '\n', encoding='utf-8')
            held_pose_receipt = None
            if not link_cartridges:
                if progress:
                    progress("Third-person weapon and action poses", 5, 6)
                held_poses = gameplay_held_poses.bake_held_poses(observations, expected, cancelled=cancelled)
                held_pose_receipt = gameplay_held_poses.write_held_poses(held_poses, staging)
            inputs._check_cancel(cancelled)
            map_rows = converted.payload["maps"]
            profiles = []
            over_limit = []
            for row in map_rows:
                map_id, packets = cartridge_packets(staging / "maps" / row["key"], staging, staging / "ui")
                try:
                    _, _, dimensions = game_cartridge.prepare(map_id, packets, cancelled)
                    profiles.append((row["key"], map_id, packets, dimensions))
                except game_cartridge.CartridgeLimit as error:
                    over_limit.append({"map": row["key"], "detail": str(error)})
            cartridges = []
            streamed = None
            if link_cartridges:
                stage = "link_cartridges"
                if over_limit:
                    return core.Result(core.Status.NOT_IMPLEMENTED, stage,
                                       "The selected maps exceed the per-map cartridge profiles",
                                       {"over_limit": over_limit, "maps": len(map_rows), "playable_roms": 0})
                for index, (key, map_id, packets, _) in enumerate(profiles):
                    if progress:
                        progress(f"Linking {key}", index, len(profiles))
                    rom, receipt = game_cartridge.link(map_id, packets, staging / "cartridges" / key,
                                                       cancelled, startup_binary=plan.startup_binary)
                    cartridges.append({"map": key, "file": rom.relative_to(staging).as_posix(),
                                       "sha256": receipt["sha256"], "bytes": receipt["bytes"], "mapper": receipt["mapper"]})
                if link_stream:
                    from . import game_stream
                    streamed = game_stream.build(profiles, staging / "Streamed", cancelled, progress,
                                                 startup_binary=plan.startup_binary)
            inputs._check_cancel(cancelled)
            _, _, current_output = inputs._paths(plan)
            if current_output != output:
                raise inputs.InputError("The output directory changed during conversion")
            index = {"schema": 1, "source_manifest_sha256": context.state["source_manifest_digest"],
                     "maps": [row["key"] for row in map_rows], "over_storage_limit": over_limit,
                     "map_editions": {edition: sum(row["edition"] == edition for row in map_rows)
                                      for edition in ("xbox", "pc")},
                     "source_skies": [row["key"] for row in map_rows if row["source_sky_baked"]],
                     "source_fx_atlas_sha256": fx[1]["atlas_sha256"],
                     "source_fx_receipt_sha256": fx_receipt_sha256,
                     "muzzle_fx_sha256": muzzle_receipt['sha256'],
                     "held_weapons_sha256": held_receipt['sha256'],
                     "first_person_pose_receipt_sha256": game_cartridge.sha((staging / "gameplay-fp-pose-receipt.json").read_bytes()),
                     "needler_ammo_sha256": poses.receipt['needler_ammo']['sha256'],
                     "cartridge_profiles": {key: {"bytes": dims["GAME_ROM_BYTES"],
                                                  "mapper": "SSF" if dims["GAME_BANKED"] else "unbanked"}
                                            for key, _, _, dims in profiles},
                     "cartridges": cartridges,
                     "ui_sha256": ui_receipt["ui"]["sha256"],
                     "menu_ring_sha256": ui_receipt["menu_ring"]["sha256"],
                     "scope": "Owned asset packets and per-map development cartridges",
                     "runtime_acceptance": "Separate validation required"}
            if vehicle_bake:
                index['banshee_bake'] = vehicle_bake[1]
            if turret_bakes:
                index['pc_vehicle_bakes'] = context.state['pc_vehicle_bake_receipts']
            if 'title_badge' in ui_receipt:
                index['title_badge'] = ui_receipt['title_badge']
            if 'disc_lineage' in context.state:
                index['disc_lineage'] = context.state['disc_lineage']
            if 'map_preview_catalog' in ui_receipt:
                index['map_preview_catalog'] = ui_receipt['map_preview_catalog']
            if streamed is not None:
                index['streamed'] = streamed
            if held_pose_receipt is not None:
                index['held_pose_receipt_sha256'] = held_pose_receipt
            encoded = json.dumps(index, sort_keys=True, indent=2).encode("utf-8") + b"\n"
            (staging / "installation.json").write_bytes(encoded)
            output.mkdir(exist_ok=True)
            destination = output / ("source-build-" + game_cartridge.sha(encoded)[:16])
            game_reuse.check_sources(context, cancelled)
            if game_reuse.recipe_key(context, link_cartridges, cancelled, stream=link_stream) != recipe:
                raise inputs.InputError("Build recipe changed during conversion")
            reused = game_reuse.publish(staging, destination, recipe, cancelled)
            detail = ("Reused verified owned build" if reused else f"Saved owned packets for {len(map_rows)} maps"
                      + (f" and {len(cartridges)} development cartridges" if cartridges else ""))
            return core.Result(core.Status.OK, stage, detail, {**index, "output": str(destination), "reused": reused})
    except inputs.InputCancelled:
        return core.Result(core.Status.CANCELLED, stage, "Build cancelled")
    except inputs.InputError as error:
        return core.Result(core.Status.INPUT_ERROR, stage, str(error))
    except OSError:
        return core.Result(core.Status.IO_ERROR, stage, "Source build output could not be saved")
