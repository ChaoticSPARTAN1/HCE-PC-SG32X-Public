OUTPUT_FORMAT("elf32-sh")
OUTPUT_ARCH(sh)
ENTRY(master_entry)
SECTIONS {
  /* Fixed, cacheable cartridge space after the GCP directory. Holds cold
     loaders, menus, HUD and 30 Hz simulation routines that never run while
     RV=1 (SSF bank switch or MAPS.HXP transfer). bind_map() stays in SDRAM
     because it invokes SSF bank switches via game_asset_access(). */
  .romtext 0x0201f200 : {
    *(.rodata.nav_certs_crc) *(.text.capsule_crc) *(.text.solid_separated) *(.text.nav_collision_material) *(.text.game_vehicle_rules_open) *(.text.game_sprites_open) *(.text.nav_collision_open*)
    *(.text.world_open*) *(.text.world_bvh_open*)
    *(.text.game_cartridge_open) *(.text.game_banked_textures_open)
    *(.text.match_*) *(.text.projectiles_step*) *(.text.powerup_step*) *(.text.fire) *(.text.steer_homing*)
    *(.text.bot_command*) *(.text.bot_detour*) *(.text.bot_move_to*) *(.text.spawn_actor*) *(.text.damage_actor*)
    *(.text.execute_melee*) *(.text.aim_assist_target*) *(.text.move_ground_vehicle*) *(.text.chase_camera*) *(.text.enter_seat*)
    *(.text.game_vehicle_*) *(.text.game_vehicles_*) *(.text.game_ladder_contact*)
    *(.text.game_ui_*) *(.rodata.game_ui_*) *(.text.lobby_adjust*) *(.text.draw)
    *(.text.viewer_flight_step) *(.text.game_tracer_draw*) *(.text.goal_waypoint*)
    *(.text.muzzle_fx_open) *(.text.grenade_fx_open)
    *(.text.game_ladders_open) *(.text.game_spawns_open*)
    *(.text.first_person_open) *(.text.game_sky_open) *(.text.game_sky_palette)
    *(.text.game_held_weapons_open) *(.text.game_actor_poses_open)
    *(.text.game_pose_schedule_open) *(.text.game_actor_schedule_open) *(.text.game_sprite_dimensions_open)
    *(.text.game_vehicle_placements_open)
    *(.text.game_audio_open) *(.text.game_menu_ring_*)
    *(.text.title_badge_*) *(.text.start_match*)
    *(.text.play_match_events*) *(.text.update_match*) *(.text.play_spatial*) *(.text.update_loop_audio*)
    *(.text.spawn_scorch_entry*) *(.text.announce_match*) *(.text.menu_music*) *(.text.build_actor_fx*)
    *(.text.game_motion_*) *(.text.game_controls_*)
    *(.text.world_weapon_fx_draw*)
  }
  ASSERT(SIZEOF(.romtext) > 0 && SIZEOF(.romtext) <= 0x16600, "Cartridge parser slot exceeded")
  . = 0x06000000;
  .text : { KEEP(*(.vectors)) *(.text*) *(.rodata*) *(.data*) }
  . = ALIGN(4); __load_end = .;
  .bss (NOLOAD) : { __bss_start = .; *(.bss*) *(COMMON) . = ALIGN(4); __bss_end = .; }
  ASSERT(__bss_end < 0x0603a000, "Static benchmark storage overlaps stack guard")
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}
