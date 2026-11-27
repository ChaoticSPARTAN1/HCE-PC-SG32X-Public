"""Verify GUA1 audio packing, 6-voice stereo/loop/announcer runtime, and owned clip parity."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from installer import bitmaps, cache, game_ui, inputs, layouts


ROOT = Path(__file__).resolve().parents[1]
AUDIO_C = ROOT / "runtime/game_ui/game_audio.c"
AUDIO_INC = ROOT / "runtime/game_ui"
PROVENANCE = ROOT / "private/local-audit/provenance.json"
MAX_DEATHISLAND_AUDIO_BYTES = 1127692


def _find_gcc():
    for candidate in (os.environ.get("CC"), "gcc"):
        if candidate:
            found = shutil.which(candidate)
            if found:
                return found
    return None


def _open_owned_inputs():
    if not PROVENANCE.is_file():
        return None, None
    prov = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    by_alias = {row["alias"]: row for row in prov.get("files", ()) if row.get("exists")}
    required = {
        "xbox/ui.map": "xbox/ui.map",
        "xbox/beavercreek.map": "xbox/beavercreek.map",
        "pc/timberland.map": "pc-retail/timberland.map",
        "pc/a50.map": "pc-retail/a50.map",
    }
    if not all(prov_alias in by_alias and Path(by_alias[prov_alias]["path"]).is_file()
               for prov_alias in (*required.values(), "pc-retail/sounds.map")):
        return None, None
    docs = {}
    for alias, prov_alias in required.items():
        row = by_alias[prov_alias]
        path = Path(row["path"])
        header = row["header"]
        item = inputs.InputFile(alias, path, header["version"], header["name"], header["kind"])
        docs[alias] = cache.read_cache(inputs._observe(item), row["sha256"])
    snd_row = by_alias["pc-retail/sounds.map"]
    snd_item = inputs.InputFile("pc-retail/sounds.map", Path(snd_row["path"]), None, None, None, resource_type=2)
    snd_session = bitmaps.ResourceSession(inputs._observe(snd_item), snd_row["sha256"], resource_type=2)
    return docs, snd_session


C_HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include "game_audio.h"

static uint8_t *load_file(const char *path, uint32_t *out_bytes)
{
    FILE *f = fopen(path, "rb");
    assert(f != NULL);
    assert(fseek(f, 0, SEEK_END) == 0);
    long sz = ftell(f);
    assert(sz > 0);
    assert(fseek(f, 0, SEEK_SET) == 0);
    uint8_t *buf = (uint8_t *)malloc((size_t)sz);
    assert(buf != NULL);
    assert(fread(buf, 1, (size_t)sz, f) == (size_t)sz);
    fclose(f);
    *out_bytes = (uint32_t)sz;
    return buf;
}

int main(int argc, char **argv)
{
    assert(argc >= 2);
    uint32_t bytes = 0;
    uint8_t *data = load_file(argv[1], &bytes);
    GameAudioBank bank = {0};
    assert(game_audio_open(&bank, data, bytes) == 1);

    if (argc >= 3 && argv[2][0] == 'o') {
        /* Real owned bank check: verify open + key clip IDs load cleanly. */
        GameAudio audio;
        game_audio_init(&audio, &bank);
        assert(game_audio_play(&audio, GAME_AUDIO_FIRE_FLAMETHROWER, 128) == 1);
        assert(game_audio_play(&audio, GAME_AUDIO_MOUNT_SCORPION_CANNON, 128) == 1);
        assert(game_audio_set_loop(&audio, GAME_AUDIO_ENGINE_WARTHOG, 64, 64) == 1);
        assert(game_audio_play_spatial(&audio, GAME_AUDIO_DEATH_GRUNT_4, 128, 32) == 1);
        assert(game_audio_play(&audio, GAME_AUDIO_SHIELD_HIT, 128) == 1);
        free(data);
        return 0;
    }

    /* Synthetic bank tests: 120 clips, 6 voices, true stereo, continuous loop, anti-loop announcer. */
    assert(bank.count == 120);
    GameAudio audio;
    game_audio_init(&audio, &bank);

    /* 1. Spatial stereo mixing: clip 16 hard-left, clip 17 hard-right. */
    assert(game_audio_play_spatial(&audio, 16, 128, 0) == 1);
    assert(game_audio_play_spatial(&audio, 17, 0, 128) == 1);
    int ml = 0, mr = 0;
    game_audio_mix_stereo(&audio, &ml, &mr);
    assert(ml == 40 && mr == -30);

    /* 2. All 4 spatial SFX voices (2..5) can run simultaneously. */
    assert(game_audio_play_spatial(&audio, 18, 64, 64) == 1);
    assert(game_audio_play_spatial(&audio, 19, 64, 64) == 1);
    assert(audio.voices[2].length && audio.voices[3].length &&
           audio.voices[4].length && audio.voices[5].length);

    /* 3. Voice 1 continuous loop: loops seamlessly and updates stereo gain without resetting phase/cursor. */
    game_audio_clear_effects(&audio);
    assert(game_audio_set_loop(&audio, 161, 128, 0) == 1);
    game_audio_mix_stereo(&audio, &ml, &mr);
    assert(ml == 20 && mr == 0);
    uint32_t cur_before = audio.voices[GAME_AUDIO_LOOP_VOICE].cursor;
    assert(cur_before == 1);
    /* Same clip ID: update pan to hard-right without resetting cursor! */
    assert(game_audio_set_loop(&audio, 161, 0, 128) == 1);
    assert(audio.voices[GAME_AUDIO_LOOP_VOICE].cursor == cur_before);
    game_audio_mix_stereo(&audio, &ml, &mr);
    assert(ml == 0 && mr == 24);
    /* Advance past end of 4-sample clip and confirm continuous wrap-around. */
    for (int i = 0; i < 6; ++i) game_audio_mix_stereo(&audio, &ml, &mr);
    assert(audio.voices[GAME_AUDIO_LOOP_VOICE].length == 4);
    assert(audio.voices[GAME_AUDIO_LOOP_VOICE].looping == 1);
    /* Clip 0 stops Voice 1 cleanly. */
    assert(game_audio_set_loop(&audio, 0, 0, 0) == 1);
    assert(audio.voices[GAME_AUDIO_LOOP_VOICE].length == 0);

    /* 4. Anti-loop announcer & non-stalling 8-deep FIFO via command queue. */
    game_audio_clear_effects(&audio);
    volatile GameAudioQueue q = {0};
    /* Submit Slayer twice back-to-back, then absent clip 250, then Double Kill. */
    assert(game_audio_enqueue(&q, (GameAudioCommand){GAME_AUDIO_ANNOUNCE, GAME_AUDIO_SLAYER, 0}) == 1);
    assert(game_audio_enqueue(&q, (GameAudioCommand){GAME_AUDIO_ANNOUNCE, GAME_AUDIO_SLAYER, 0}) == 1);
    assert(game_audio_enqueue(&q, (GameAudioCommand){GAME_AUDIO_ANNOUNCE, 250, 0}) == 1);
    assert(game_audio_enqueue(&q, (GameAudioCommand){GAME_AUDIO_ANNOUNCE, GAME_AUDIO_DOUBLE_KILL, 0}) == 1);
    while (q.tail != q.head) game_audio_consume(&audio, &q);
    assert(audio.voices[0].clip_id == GAME_AUDIO_SLAYER);
    assert(audio.voices[0].looping == 0);
    /* Drain Slayer (length 2, repeat 1). Absent clip 250 must be skipped, Double Kill starts immediately! */
    game_audio_mix_stereo(&audio, &ml, &mr);
    game_audio_mix_stereo(&audio, &ml, &mr);
    assert(audio.voices[0].length > 0);
    assert(audio.voices[0].clip_id == GAME_AUDIO_DOUBLE_KILL);
    /* Drain Double Kill (length 2, repeat 1). Must stop cleanly and NEVER loop! */
    game_audio_mix_stereo(&audio, &ml, &mr);
    game_audio_mix_stereo(&audio, &ml, &mr);
    assert(audio.voices[0].length == 0);
    /* Back-to-back Double Kill right after finishing is rejected! */
    assert(game_audio_enqueue(&q, (GameAudioCommand){GAME_AUDIO_ANNOUNCE, GAME_AUDIO_DOUBLE_KILL, 0}) == 1);
    game_audio_consume(&audio, &q);
    assert(audio.voices[0].length == 0);

    /* 5. Queue stereo & loop commands round-trip cleanly. */
    assert(game_audio_enqueue(&q, (GameAudioCommand){
        GAME_AUDIO_PLAY_SPATIAL, 16, GAME_AUDIO_STEREO_VALUE(128, 64)}) == 1);
    assert(game_audio_enqueue(&q, (GameAudioCommand){
        GAME_AUDIO_SET_LOOP, 161, GAME_AUDIO_STEREO_VALUE(32, 96)}) == 1);
    while (q.tail != q.head) game_audio_consume(&audio, &q);
    assert(audio.voices[GAME_AUDIO_SFX_FIRST].gain_l == 128 &&
           audio.voices[GAME_AUDIO_SFX_FIRST].gain_r == 64);
    assert(audio.voices[GAME_AUDIO_LOOP_VOICE].clip_id == 161 &&
           audio.voices[GAME_AUDIO_LOOP_VOICE].gain_l == 32 &&
           audio.voices[GAME_AUDIO_LOOP_VOICE].gain_r == 96);

    free(data);
    return 0;
}
"""


class AudioParityTests(unittest.TestCase):
    def test_pack_audio_160_cap_and_deduplication(self):
        clips = [game_ui.AudioClip(i, 2, bytes([i & 127, (i + 1) & 127]), {}) for i in range(160)]
        packed = game_ui.pack_audio(clips)
        self.assertTrue(packed.startswith(b"GUA1"))
        with self.assertRaises(inputs.InputError):
            game_ui.pack_audio(clips + [game_ui.AudioClip(160, 2, b"\x01\x02", {})])
        dup = [
            game_ui.AudioClip(16, 2, b"\x10\x20\x30\x40", {}),
            game_ui.AudioClip(17, 2, b"\x10\x20\x30\x40", {}),
        ]
        packed_dup = game_ui.pack_audio(dup)
        self.assertEqual(len(packed_dup), 16 + 2 * 12 + 4)

    def test_c_stereo_loop_announcer_runtime(self):
        gcc = _find_gcc()
        if gcc is None:
            self.skipTest("Host GCC is unavailable")
        clips = []
        # Populate 120 clips (> old 80 cap) with known waveforms for stereo/loop/announcer checks.
        special = {
            16: (1, bytes([40, 40, 40, 40])),
            17: (1, bytes([(-30) & 255, (-30) & 255, (-30) & 255, (-30) & 255])),
            18: (1, bytes([10, 10, 10, 10])),
            19: (1, bytes([12, 12, 12, 12])),
            126: (1, bytes([50, 52])),
            133: (1, bytes([60, 62])),
            161: (1, bytes([20, 24, 28, 32])),
        }
        used = set(special)
        for cid, (rep, data) in special.items():
            clips.append(game_ui.AudioClip(cid, rep, data, {}))
        cid = 20
        while len(clips) < 120:
            if cid not in used and cid not in (4, 5, 250, 255):
                clips.append(game_ui.AudioClip(cid, 4, bytes([(cid * 3) & 127, 1]), {}))
                used.add(cid)
            cid += 1
        bank_bytes = game_ui.pack_audio(clips)
        with TemporaryDirectory(prefix="audio-c-test-") as tmp:
            tmp_path = Path(tmp)
            bank_file = tmp_path / "synthetic.gua1"
            bank_file.write_bytes(bank_bytes)
            harness_c = tmp_path / "harness.c"
            harness_c.write_text(C_HARNESS, encoding="ascii")
            exe = tmp_path / "harness.exe"
            env = dict(os.environ)
            gcc_dir = str(Path(gcc).parent)
            env["PATH"] = gcc_dir + os.pathsep + env.get("PATH", "")
            compile_res = subprocess.run(
                [gcc, "-Wall", "-Wextra", "-Werror", "-std=c11",
                 "-I", str(AUDIO_INC), str(harness_c), str(AUDIO_C), "-o", str(exe)],
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(compile_res.returncode, 0, compile_res.stdout + compile_res.stderr)
            run_res = subprocess.run([str(exe), str(bank_file)], env=env, capture_output=True, text=True)
            self.assertEqual(run_res.returncode, 0, run_res.stdout + run_res.stderr)

    def test_owned_audio_parity_zero_ar_contamination(self):
        docs, snd_session = _open_owned_inputs()
        if docs is None:
            self.skipTest("Owned local audio inputs not configured")
        schemas = layouts.LayoutCatalog()
        with snd_session as snd_res:
            clips, _ = game_ui._cook_audio(docs["xbox/ui.map"], docs, schemas, snd_res, 4, lambda: False, True)
            mp, _ = game_ui._multiplayer_clips(docs["xbox/beavercreek.map"], schemas, lambda: False)
        live = game_ui._live_multiplayer_clips(mp)
        all_clips = sorted([*clips, *live], key=lambda c: c.clip_id)
        packed = game_ui.pack_audio(all_clips)
        by_id = {c.clip_id: c for c in all_clips}

        self.assertLessEqual(len(all_clips), game_ui.MAX_AUDIO_CLIPS)
        self.assertLessEqual(len(packed), MAX_DEATHISLAND_AUDIO_BYTES)

        # All 10 handheld weapons (including Flamethrower id=25) present and non-AR contaminated.
        ar_sha = hashlib.sha256(by_id[17].samples).hexdigest()
        for cid in range(16, 26):
            self.assertIn(cid, by_id, f"Missing handheld fire clip {cid}")
            self.assertTrue(any(b != 0 for b in by_id[cid].samples), f"Clip {cid} is silent")
            if cid != 17:
                self.assertNotEqual(hashlib.sha256(by_id[cid].samples).hexdigest(), ar_sha,
                                    f"Handheld weapon clip {cid} shares AR waveform")

        # All mounted vehicle weapons present and zero AR contamination.
        for cid in range(96, 106):
            self.assertIn(cid, by_id, f"Missing mounted weapon clip {cid}")
            self.assertNotEqual(hashlib.sha256(by_id[cid].samples).hexdigest(), ar_sha,
                                f"Vehicle weapon clip {cid} shares AR waveform")

        # Distinct plasma fire variants (Plasma Rifle, Plasma Pistol, Ghost, Banshee).
        plasma_shas = {hashlib.sha256(by_id[cid].samples).hexdigest() for cid in (21, 23, 97, 99)}
        self.assertEqual(len(plasma_shas), 4)

        # Distinct heavy blasts (Frag, Plasma Grenade, Rocket Impact, Scorpion 90mm Cannon).
        blast_shas = {hashlib.sha256(by_id[cid].samples).hexdigest() for cid in (82, 83, 85, 98)}
        self.assertEqual(len(blast_shas), 4)

        # Shotgun pump rack & reload phases, Plasma Pistol charge/overheat, Needler, Fuel Rod overheat.
        for cid in (38, 54, 80, 84, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 108, 109, 110):
            self.assertIn(cid, by_id, f"Missing weapon/vehicle special clip {cid}")

        # All 5 owned player death grunts present with 5 distinct waveforms.
        death_shas = {hashlib.sha256(by_id[cid].samples).hexdigest() for cid in range(156, 161)}
        self.assertEqual(len(death_shas), 5)

        # All 8 vehicle engine loops, KOTH cues, and shield/powerup/flesh/blood cues present.
        for cid in (*range(161, 169), *range(170, 180), 142, 144, 145, 148, 151, 152, 153):
            self.assertIn(cid, by_id, f"Missing engine/shield/KOTH clip {cid}")

        # Verify the real cooked audio.gua1 opens cleanly in compiled C game_audio_open().
        gcc = _find_gcc()
        if gcc is not None:
            with TemporaryDirectory(prefix="audio-owned-c-") as tmp:
                tmp_path = Path(tmp)
                bank_file = tmp_path / "audio.gua1"
                bank_file.write_bytes(packed)
                harness_c = tmp_path / "harness.c"
                harness_c.write_text(C_HARNESS, encoding="ascii")
                exe = tmp_path / "harness.exe"
                env = dict(os.environ)
                env["PATH"] = str(Path(gcc).parent) + os.pathsep + env.get("PATH", "")
                res = subprocess.run(
                    [gcc, "-Wall", "-Wextra", "-Werror", "-std=c11",
                     "-I", str(AUDIO_INC), str(harness_c), str(AUDIO_C), "-o", str(exe)],
                    env=env, capture_output=True, text=True,
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                run_res = subprocess.run([str(exe), str(bank_file), "owned"],
                                         env=env, capture_output=True, text=True)
                self.assertEqual(run_res.returncode, 0, run_res.stdout + run_res.stderr)


if __name__ == "__main__":
    unittest.main()
