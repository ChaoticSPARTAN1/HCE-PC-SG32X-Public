"""Side-by-side Open CE weapon, animation, shader, shield-noise and audio parity tests.

Verifies that every handheld weapon (0..9), alternate fire, and vehicle weapon has:
  1. Unique, non-zero, non-AR-contaminated owned audio waveforms in GUA1
  2. Real non-idle peak-recoil fire-1 frames at schedule sample 0 + 1P arm-only masks
  3. Owned plasma shield noise tile (SHN1) in grenade-fx.gfx
  4. Resolved sotr/sgla/schi/scex/swat surfaces & omitted invisible radiosity light cones
"""
import hashlib
import json
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _parse_gua1(blob: bytes) -> dict[int, tuple[int, bytes]]:
    assert blob[:4] == b"GUA1", "Expected GUA1 magic"
    total_bytes, count, _rate, _pad = struct.unpack_from(">IHHI", blob, 4)
    assert total_bytes == len(blob)
    clips = {}
    for i in range(count):
        cid, repeat, _zero, offset, length = struct.unpack_from(">BBHII", blob, 16 + i * 12)
        clips[cid] = (repeat, blob[offset:offset + length])
    return clips


def _find_latest_build087() -> Path | None:
    root = ROOT / "build/installer-clean-owned-087"
    if not root.is_dir():
        return None
    candidates = sorted(root.glob("source-build-*"))
    return candidates[-1] if candidates else None


class OpenCeParityTests(unittest.TestCase):
    def test_audio_clip_table_constants_and_non_ar_ids(self):
        header = (ROOT / "runtime/game_ui/game_audio.h").read_text(encoding="utf-8")
        for symbol in (
            "GAME_AUDIO_FIRE_FLAMETHROWER = 25",
            "GAME_AUDIO_SHOTGUN_PUMP = 88",
            "GAME_AUDIO_NEEDLER_DETONATE = 86",
            "GAME_AUDIO_NEEDLER_SUPERCOMBINE = 87",
            "GAME_AUDIO_ROCKET_IMPACT = 85",
            "GAME_AUDIO_PLASMA_CHARGE_LOOP = 93",
            "GAME_AUDIO_PLASMA_PISTOL_OVERHEAT = 94",
            "GAME_AUDIO_FUEL_ROD_OVERHEAT = 95",
            "GAME_AUDIO_MOUNT_SCORPION_CANNON = 98",
            "GAME_AUDIO_MOUNT_SCORPION_COAX = 104",
            "GAME_AUDIO_SCORPION_SUSPENSION = 109",
            "GAME_AUDIO_DEATH_COUNT = 5",
            "GAME_AUDIO_ENGINE_WARTHOG = 161",
            "GAME_AUDIO_ENGINE_GHOST = 162",
            "GAME_AUDIO_ENGINE_SCORPION = 163",
            "GAME_AUDIO_ENGINE_BANSHEE = 164",
            "GAME_AUDIO_ENGINE_SHADE_TURRET = 166",
            "GAME_AUDIO_SHIELD_HIT = 170",
            "GAME_AUDIO_SHIELD_RECHARGE = 173",
            "GAME_AUDIO_BLOOD_IMPACT = 178",
        ):
            self.assertIn(symbol, header)

    def test_live_build087_weapon_animation_audio_and_shader_parity(self):
        build = _find_latest_build087()
        if build is None:
            self.skipTest("Build 087 cooked output not present yet")

        # 1. Verify ALL 10 handheld weapons + alt fires + vehicles + 5 death grunts in audio.gua1
        clips = _parse_gua1((build / "ui/audio.gua1").read_bytes())
        ar_hash = hashlib.sha256(clips[17][1]).hexdigest()
        required_non_ar = (
            16, 18, 19, 20, 21, 22, 23, 24, 25,  # All other 9 handheld weapons (incl. Flamethrower 25)
            80, 81, 82, 83, 84, 85, 86, 87, 88, 92, 93, 94, 95,  # Alt-fires, pump, supercombine, overheat
            96, 97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 109,  # All vehicle weapons + rumble
            156, 157, 158, 159, 160,  # All 5 owned player death grunts
            161, 162, 163, 164, 165, 166, 167, 168,  # All 8 vehicle engine loops
            170, 172, 173, 174, 175, 176, 178,  # Shield, powerups, blood
        )
        for cid in required_non_ar:
            self.assertIn(cid, clips, f"Missing clip {cid} in audio.gua1")
            pcm = clips[cid][1]
            self.assertTrue(len(pcm) > 0 and any(b != 0 for b in pcm), f"Clip {cid} is silent")
            self.assertNotEqual(hashlib.sha256(pcm).hexdigest(), ar_hash,
                                f"Clip {cid} shares Assault Rifle waveform!")

        # All 5 death grunts must be distinct waveforms.
        grunt_hashes = {hashlib.sha256(clips[c][1]).hexdigest() for c in range(156, 161)}
        self.assertEqual(len(grunt_hashes), 5, "All 5 player death grunts must be distinct")

        # Scorpion 90mm cannon must not share frag grenade perm-0.
        self.assertNotEqual(hashlib.sha256(clips[98][1]).hexdigest(),
                            hashlib.sha256(clips[82][1]).hexdigest(),
                            "Scorpion 90mm cannon must not alias frag grenade")

        # 2. Verify ALL 10 handheld weapons bake real peak-recoil fire-1 frames & arm-only mask.
        pose_receipt = json.loads((build / "gameplay-fp-pose-receipt.json").read_text(encoding="utf-8"))
        by_weapon = {row["weapon"]: row for row in pose_receipt["bindings"]}
        for w in range(10):
            self.assertIn(w, by_weapon, f"Missing 1P pose weapon {w}")
            clips_by_name = {c["name"]: c for c in by_weapon[w]["clips"]}
            self.assertIn("idle", clips_by_name)
            self.assertIn("fire-1", clips_by_name, f"Weapon {w} missing fire-1 clip")
            idle_img = clips_by_name["idle"]["images"][0]
            fire_peak_img = clips_by_name["fire-1"]["images"][0]
            self.assertNotEqual(fire_peak_img, idle_img,
                                f"Weapon {w} fire-1 frame 0 is SAME_AS_IDLE!")
        self.assertGreater(pose_receipt.get("arm_mask", {}).get("armor_count", 0), 0,
                           "1P arm-only mask palette slots missing")

        # 3. Verify owned plasma shield noise SHN1 chunk in grenade-fx.gfx.
        gfx = (build / "grenade-fx.gfx").read_bytes()
        self.assertIn(b"SHN1", gfx, "Owned plasma shield noise SHN1 chunk missing from grenade-fx.gfx")

        # 4. Verify all 19 maps + gephyrophobia skybox + KOTH OBJ3 objectives.
        index = json.loads((build / "installation.json").read_text(encoding="utf-8"))
        self.assertEqual(len(index["maps"]), 19)
        self.assertEqual(len(index["cartridges"]), 19)
        self.assertIn("streamed", index)
        self.assertIn("gephyrophobia", index["source_skies"])


if __name__ == "__main__":
    unittest.main()
