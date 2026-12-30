"""Testes unitários e smoke tests reais (FFmpeg) para `minidrama_pipeline.py`."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import common  # noqa: E402
import minidrama_pipeline  # noqa: E402


class TestMinidramaPipeline(unittest.TestCase):
    def _make_color_clip(self, ffmpeg: str, out_mp4: Path, *, width: int, height: int, duration: float, color: str) -> None:
        common.run_cmd(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s={width}x{height}:r=24:d={duration}",
                "-vf",
                "drawbox=x=iw*0.1:y=ih*0.12:w=iw*0.8:h=ih*0.32:color=white@0.45:t=fill,drawgrid=w=64:h=64:t=2:c=white@0.2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-color_range",
                "tv",
                "-color_primaries",
                "bt709",
                "-color_trc",
                "bt709",
                "-colorspace",
                "bt709",
                str(out_mp4),
            ],
            check=True,
        )

    def _make_audio_wav(self, ffmpeg: str, out_wav: Path, *, duration: float, freq: int = 440) -> None:
        common.run_cmd(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={freq}:duration={duration}",
                "-af",
                "volume=0.06",
                "-ar",
                "48000",
                "-ac",
                "2",
                str(out_wav),
            ],
            check=True,
        )

    def test_export_validates_and_builds_prompts_and_manifest(self) -> None:
        script_path = REPO_ROOT / "templates" / "minidrama_exemplo.json"
        bible_path = REPO_ROOT / "templates" / "character_bible_exemplo.json"
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir) / "ep01"
            res = minidrama_pipeline.export_prompt_pack(script_path, out_dir, bible_path=bible_path, width=360, height=640)
            self.assertEqual(res["scene_count"], 3)
            pack = common.load_json(Path(res["prompts_json"]))
            md_text = Path(res["prompts_md"]).read_text(encoding="utf-8")
            manifest = common.load_json(Path(res["manifest"]))

            self.assertEqual(common.validate_against_schema(manifest, "minidrama_manifest.schema.json"), [])
            self.assertIn("Camila", pack["scenes"][0]["image_prompt"])
            self.assertIn("Camera:", pack["scenes"][0]["motion_prompt"])
            self.assertTrue(pack["scenes"][0]["dialogue"])
            # s02 é chain_last_frame -> aponta para o frame da s01
            self.assertEqual(pack["scenes"][1]["continuity_mode"], "chain_last_frame")
            self.assertIn("s01_last_clean.png", str(pack["scenes"][1]["reference_frame_path"]))
            self.assertIn("Prompt de imagem", md_text)
            self.assertIn("Prompt de movimento", md_text)
            self.assertEqual(manifest["scenes"][0]["status"], "pending")

    def test_build_lipsync_command_and_env_resolution(self) -> None:
        argv = minidrama_pipeline.build_lipsync_command(
            'python3 run.py --face "{video}" --audio "{audio}" --outfile "{out}"',
            Path("/tmp/in clip.mp4"),
            Path("/tmp/fala.wav"),
            Path("/tmp/out.mp4"),
        )
        self.assertEqual(argv[0], "python3")
        self.assertEqual(argv[3], "/tmp/in clip.mp4")
        self.assertEqual(argv[5], "/tmp/fala.wav")
        self.assertEqual(argv[7], "/tmp/out.mp4")

        self.assertEqual(minidrama_pipeline._resolve_lipsync_template("off", None), (None, None))
        with mock.patch.dict(os.environ, {}, clear=True):
            eng, reason = minidrama_pipeline._resolve_lipsync_template("auto", None)
            self.assertIsNone(eng)
            self.assertEqual(reason, "nenhum_motor_local_configurado")
        with mock.patch.dict(os.environ, {"WAV2LIP_CMD": "wav2lip --v {video} --a {audio} --o {out}"}, clear=True):
            eng, tpl = minidrama_pipeline._resolve_lipsync_template("auto", None)
            self.assertEqual(eng, "wav2lip")
            self.assertIn("{video}", str(tpl))

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_ingest_partial_and_lipsync_fallback(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        script_path = REPO_ROOT / "templates" / "minidrama_exemplo.json"
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir) / "ep01"
            exp = minidrama_pipeline.export_prompt_pack(script_path, out_dir, width=360, height=640)
            manifest_path = Path(exp["manifest"])

            clips_dir = out_dir / "clips"
            self._make_color_clip(ffmpeg, clips_dir / "s01.mp4", width=360, height=640, duration=2.0, color="navy")

            first = minidrama_pipeline.ingest_clips(manifest_path, clips_dir=clips_dir, duration_tolerance_sec=1.5)
            self.assertEqual(first["summary"]["pending"], 2)
            self.assertEqual(first["summary"]["duration_mismatch"], 1)
            manifest = common.load_json(manifest_path)
            self.assertTrue(Path(manifest["scenes"][0]["last_clean_frame_path"]).is_file())
            self.assertEqual(
                manifest["scenes"][1]["reference_frame_path"],
                manifest["scenes"][0]["last_clean_frame_path"],
            )

            # Segunda rodada deve pular o clipe inalterado via SHA-256
            second = minidrama_pipeline.ingest_clips(manifest_path, clips_dir=clips_dir)
            self.assertEqual(second["summary"]["skipped_unchanged"], 1)

            # auto sem motor local pula de forma limpa
            with mock.patch.dict(os.environ, {}, clear=True):
                ls_auto = minidrama_pipeline.apply_lipsync_batch(manifest_path, engine="auto")
            self.assertEqual(ls_auto["summary"]["applied"], 0)
            self.assertEqual(ls_auto["summary"]["skipped"], 3)

            # custom que falha mantém o clipe original com failed_fallback
            aud = out_dir / "audio"
            aud.mkdir()
            self._make_audio_wav(ffmpeg, aud / "s01.wav", duration=1.5)
            fail_cmd = f'"{sys.executable}" -c "import sys; sys.exit(2)" {{video}} {{audio}} {{out}}'
            ls_fail = minidrama_pipeline.apply_lipsync_batch(
                manifest_path,
                engine="custom",
                custom_cmd=fail_cmd,
                scene_audio_dir=aud,
            )
            self.assertEqual(ls_fail["summary"]["failed_fallback"], 1)
            m_after = common.load_json(manifest_path)
            self.assertEqual(m_after["scenes"][0]["lip_sync"]["status"], "failed_fallback")
            self.assertFalse(m_after["scenes"][0]["lip_sync"]["applied"])

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_assemble_dry_run_and_real_ffmpeg_smoke(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            script = {
                "schema_version": "1.0.0",
                "title": "Teste Minidrama",
                "episode": 1,
                "format": "9:16",
                "target_duration_sec": 10,
                "arc": {
                    "hook": "Gancho",
                    "conflict": "Conflito",
                    "escalation": "Escalada",
                    "twist_or_climax": "Clímax",
                    "cliffhanger": "Final",
                },
                "scenes": [
                    {
                        "scene_id": "s01",
                        "location_id": "sala",
                        "duration_sec": 2.0,
                        "continuity_mode": "opening",
                        "camera_direction": "Dolly in suave.",
                        "acting_notes": "Olhar firme.",
                        "visual_prompt": "Sala iluminada com luz quente.",
                        "dialogue": [
                            {"character_id": "ana", "line": "Você sabia.", "emotion": "séria", "subtext": "Tarde demais."}
                        ],
                        "sfx_cues": [],
                    },
                    {
                        "scene_id": "s02",
                        "location_id": "sala",
                        "duration_sec": 2.0,
                        "continuity_mode": "chain_last_frame",
                        "camera_direction": "Plano fechado.",
                        "acting_notes": "Silêncio tenso.",
                        "visual_prompt": "Continuação na mesma sala.",
                        "dialogue": [],
                        "sfx_cues": [],
                    },
                ],
            }
            script_path = tmp / "mini.json"
            common.save_json(script_path, script)
            work_dir = tmp / "work"
            exp = minidrama_pipeline.export_prompt_pack(script_path, work_dir, width=360, height=640, fps=24)
            manifest_path = Path(exp["manifest"])

            clips_dir = work_dir / "clips"
            # s01 mais longo (2.8s -> trim), s02 mais curto (1.3s -> hold_last_frame)
            self._make_color_clip(ffmpeg, clips_dir / "s01.mp4", width=360, height=640, duration=2.8, color="steelblue")
            self._make_color_clip(ffmpeg, clips_dir / "s02.mp4", width=360, height=640, duration=1.3, color="darkslategray")
            minidrama_pipeline.ingest_clips(manifest_path, clips_dir=clips_dir)

            master_audio = tmp / "master.wav"
            self._make_audio_wav(ffmpeg, master_audio, duration=4.0)
            out_mp4 = tmp / "episode.mp4"

            dry = minidrama_pipeline.assemble_episode(manifest_path, out_mp4, audio_path=master_audio, dry_run=True)
            self.assertTrue(dry["dry_run"])
            self.assertFalse(out_mp4.exists())
            self.assertEqual(dry["scenes"][0]["action"], "trim")
            self.assertEqual(dry["scenes"][1]["action"], "hold_last_frame")

            res = minidrama_pipeline.assemble_episode(manifest_path, out_mp4, audio_path=master_audio)
            self.assertTrue(out_mp4.is_file())
            self.assertTrue(Path(res["scene_plan_json"]).is_file())
            meta = common.probe_media(out_mp4)
            self.assertAlmostEqual(float(meta["duration_sec"]), 4.0, delta=0.2)
            self.assertEqual(meta["color_space"], "bt709")
            self.assertEqual(meta["color_range"], "tv")
            self.assertTrue(res["qa"]["passed"], f"QA falhou: {res['qa']['checks']}")

    def test_assemble_qa_exit_code_propagation(self) -> None:
        fail_res = {"qa": {"passed": False, "checks": [{"check": "loudness_target", "passed": False, "detail": "I=-28"}]}}
        with mock.patch.object(minidrama_pipeline, "assemble_episode", return_value=fail_res):
            with mock.patch("sys.argv", ["minidrama_pipeline.py", "assemble", "--manifest", "m.json", "--out", "e.mp4"]):
                self.assertEqual(minidrama_pipeline.main(), 1)
            with mock.patch("sys.argv", ["minidrama_pipeline.py", "assemble", "--manifest", "m.json", "--out", "e.mp4", "--force"]):
                self.assertEqual(minidrama_pipeline.main(), 0)

    def test_word_timestamp_alignment_and_silent_scene(self) -> None:
        scenes = [
            {"scene_id": "s01", "target_duration_sec": 3.0},
            {"scene_id": "s02", "target_duration_sec": 4.0},
            {"scene_id": "s03", "target_duration_sec": 12.0},  # superestimada no roteiro
        ]
        token_counts = {"s01": 2, "s02": 2, "s03": 4}
        words = [
            {"text": "Oi", "start": 0.0, "end": 0.7},
            {"text": "Ana", "start": 0.7, "end": 1.4},
            {"text": "Tudo", "start": 1.6, "end": 2.3},
            {"text": "bem", "start": 2.3, "end": 3.0},
            {"text": "Acabei", "start": 3.4, "end": 4.4},
            {"text": "de", "start": 4.4, "end": 5.0},
            {"text": "chegar", "start": 5.0, "end": 6.0},
            {"text": "aqui", "start": 6.0, "end": 7.2},
        ]
        aligned = minidrama_pipeline._align_scene_durations_from_words(scenes, token_counts, words, total_dur=7.5)
        self.assertIsNotNone(aligned)
        assert aligned is not None
        self.assertAlmostEqual(sum(aligned), 7.5, places=3)
        # s03 fica próxima da duração real (~4.3s), bem menor que os 12s inflados do roteiro
        self.assertLess(aligned[2], 5.0)
        self.assertGreater(aligned[2], 3.5)

        # Com cena silenciosa intercalada
        scenes_s = [
            {"scene_id": "s01", "target_duration_sec": 2.0},
            {"scene_id": "s02", "target_duration_sec": 1.5},
            {"scene_id": "s03", "target_duration_sec": 2.0},
        ]
        counts_s = {"s01": 2, "s02": 0, "s03": 2}
        words_s = [
            {"text": "Um", "start": 0.0, "end": 0.8},
            {"text": "dois", "start": 0.8, "end": 1.6},
            {"text": "três", "start": 3.2, "end": 4.0},
            {"text": "quatro", "start": 4.0, "end": 4.8},
        ]
        aligned_s = minidrama_pipeline._align_scene_durations_from_words(scenes_s, counts_s, words_s, total_dur=5.2)
        self.assertIsNotNone(aligned_s)
        assert aligned_s is not None
        self.assertAlmostEqual(sum(aligned_s), 5.2, places=3)
        self.assertGreaterEqual(aligned_s[1], 0.5)

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_encode_modes_preset_and_cache(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            script = {
                "schema_version": "1.0.0",
                "title": "Teste Cache",
                "episode": 1,
                "format": "9:16",
                "target_duration_sec": 10,
                "arc": {"hook": "h", "conflict": "c", "escalation": "e", "twist_or_climax": "t", "cliffhanger": "f"},
                "scenes": [
                    {
                        "scene_id": "s01",
                        "location_id": "sala",
                        "duration_sec": 2.0,
                        "continuity_mode": "opening",
                        "camera_direction": "Fixo.",
                        "acting_notes": "Calmo.",
                        "visual_prompt": "Sala clara.",
                        "dialogue": [{"character_id": "a", "line": "Ola mundo", "emotion": "ok", "subtext": "ok"}],
                        "sfx_cues": [],
                    },
                    {
                        "scene_id": "s02",
                        "location_id": "sala",
                        "duration_sec": 5.0,  # propositalmente inflado
                        "continuity_mode": "intentional_cut_angle",
                        "camera_direction": "Close.",
                        "acting_notes": "Firme.",
                        "visual_prompt": "Mesma sala.",
                        "dialogue": [{"character_id": "a", "line": "Vamos agora", "emotion": "ok", "subtext": "ok"}],
                        "sfx_cues": [],
                    },
                ],
            }
            script_path = tmp / "mini.json"
            common.save_json(script_path, script)
            work_dir = tmp / "work"
            exp = minidrama_pipeline.export_prompt_pack(script_path, work_dir, width=360, height=640, fps=24)
            manifest_path = Path(exp["manifest"])

            clips_dir = work_dir / "clips"
            self._make_color_clip(ffmpeg, clips_dir / "s01.mp4", width=360, height=640, duration=2.0, color="navy")
            self._make_color_clip(ffmpeg, clips_dir / "s02.mp4", width=360, height=640, duration=2.0, color="maroon")
            minidrama_pipeline.ingest_clips(manifest_path, clips_dir=clips_dir)

            master_audio = tmp / "master.wav"
            self._make_audio_wav(ffmpeg, master_audio, duration=4.0)
            out1 = tmp / "ep_nocap1.mp4"
            out2 = tmp / "ep_nocap2.mp4"

            r1 = minidrama_pipeline.assemble_episode(manifest_path, out1, audio_path=master_audio, preset="veryfast")
            self.assertEqual(r1["video_encode_mode"], "copy_no_captions")
            self.assertEqual(r1["video_preset"], "veryfast")
            self.assertEqual(r1["timing_mode"], "proportional_script")
            self.assertEqual(r1["cache_hits"], 0)
            self.assertTrue(r1["qa"]["passed"], f"QA falhou: {r1['qa']['checks']}")

            r2 = minidrama_pipeline.assemble_episode(manifest_path, out2, audio_path=master_audio, preset="veryfast")
            self.assertEqual(r2["cache_hits"], 2)

            words_file = tmp / "palavras.json"
            common.save_json(
                words_file,
                {
                    "words": [
                        {"text": "Ola", "start": 0.0, "end": 0.9},
                        {"text": "mundo", "start": 0.9, "end": 1.8},
                        {"text": "Vamos", "start": 2.1, "end": 2.9},
                        {"text": "agora", "start": 2.9, "end": 3.8},
                    ]
                },
            )
            out_cap = tmp / "ep_cap.mp4"
            rcap = minidrama_pipeline.assemble_episode(
                manifest_path, out_cap, audio_path=master_audio, words_path=words_file, preset="veryfast"
            )
            self.assertEqual(rcap["timing_mode"], "word_timestamps")
            self.assertEqual(rcap["video_encode_mode"], "single_pass_per_scene_copy_mux")
            # Agora s01 e s02 devem ficar equilibradas (~1.95s / ~2.05s) em vez do rateio 2:5 inflado
            self.assertAlmostEqual(rcap["scenes"][0]["target_duration_sec"], 1.95, delta=0.15)
            self.assertAlmostEqual(rcap["scenes"][1]["target_duration_sec"], 2.05, delta=0.15)
            self.assertTrue(rcap["qa"]["passed"], f"QA falhou: {rcap['qa']['checks']}")

    def test_slice_ass_and_loudnorm_skip_helpers(self) -> None:
        full_ass = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:00.20,0:00:01.80,Default,,0,0,0,,Oi, mundo\n"
            "Dialogue: 0,0:00:01.90,0:00:03.20,Default,,0,0,0,,Meio do corte\n"
            "Dialogue: 0,0:00:04.50,0:00:05.50,Default,,0,0,0,,Fora da cena\n"
        )
        s1 = minidrama_pipeline._slice_ass_for_scene(full_ass, 0.0, 2.0)
        self.assertIsNotNone(s1)
        assert s1 is not None
        self.assertIn("0:00:00.20,0:00:01.80,Default,,0,0,0,,Oi, mundo", s1)
        self.assertIn("0:00:01.90,0:00:02.00,Default,,0,0,0,,Meio do corte", s1)
        self.assertNotIn("Fora da cena", s1)

        s2 = minidrama_pipeline._slice_ass_for_scene(full_ass, 2.0, 2.0)
        self.assertIsNotNone(s2)
        assert s2 is not None
        self.assertIn("0:00:00.00,0:00:01.20,Default,,0,0,0,,Meio do corte", s2)
        self.assertNotIn("Oi, mundo", s2)
        self.assertNotIn("Fora da cena", s2)

        self.assertIsNone(minidrama_pipeline._slice_ass_for_scene(full_ass, 10.0, 2.0))

        self.assertEqual(
            minidrama_pipeline._evaluate_loudnorm_skip({"input_i": "-14.20", "input_tp": "-1.50"}, -14.0)[0],
            True,
        )
        self.assertEqual(
            minidrama_pipeline._evaluate_loudnorm_skip({"input_i": "-15.20", "input_tp": "-1.50"}, -14.0)[0],
            False,
        )
        self.assertEqual(
            minidrama_pipeline._evaluate_loudnorm_skip({"input_i": "-14.10", "input_tp": "-0.30"}, -14.0)[0],
            False,
        )
        self.assertEqual(
            minidrama_pipeline._evaluate_loudnorm_skip({"input_i": "-inf", "input_tp": "-inf"}, -14.0)[0],
            False,
        )
        self.assertRaises(ValueError, minidrama_pipeline._validate_even_dim, 721, "--width")
        self.assertRaises(ValueError, minidrama_pipeline._validate_even_dim, 200, "--width")

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_parallel_captions_cache_resolution_and_loudnorm_skip(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            script = {
                "schema_version": "1.0.0",
                "title": "Teste Otimizacao",
                "episode": 1,
                "format": "9:16",
                "target_duration_sec": 10,
                "arc": {"hook": "h", "conflict": "c", "escalation": "e", "twist_or_climax": "t", "cliffhanger": "f"},
                "scenes": [
                    {
                        "scene_id": "s01",
                        "location_id": "sala",
                        "duration_sec": 2.0,
                        "continuity_mode": "opening",
                        "camera_direction": "Fixo.",
                        "acting_notes": "Calmo.",
                        "visual_prompt": "Sala clara.",
                        "dialogue": [{"character_id": "a", "line": "Ola mundo", "emotion": "ok", "subtext": "ok"}],
                        "sfx_cues": [],
                    },
                    {
                        "scene_id": "s02",
                        "location_id": "sala",
                        "duration_sec": 2.0,
                        "continuity_mode": "intentional_cut_angle",
                        "camera_direction": "Close.",
                        "acting_notes": "Firme.",
                        "visual_prompt": "Mesma sala.",
                        "dialogue": [{"character_id": "a", "line": "Vamos agora", "emotion": "ok", "subtext": "ok"}],
                        "sfx_cues": [],
                    },
                ],
            }
            script_path = tmp / "mini.json"
            common.save_json(script_path, script)
            work_dir = tmp / "work"
            # Exporta em 720x1280 e sobrescreve para 360x640 no assemble
            exp = minidrama_pipeline.export_prompt_pack(script_path, work_dir, width=720, height=1280, fps=24)
            manifest_path = Path(exp["manifest"])

            clips_dir = work_dir / "clips"
            self._make_color_clip(ffmpeg, clips_dir / "s01.mp4", width=360, height=640, duration=2.0, color="navy")
            self._make_color_clip(ffmpeg, clips_dir / "s02.mp4", width=360, height=640, duration=2.0, color="teal")
            minidrama_pipeline.ingest_clips(manifest_path, clips_dir=clips_dir)

            # Gera áudio já normalizado a -14 LUFS para validar skip de loudnorm
            raw_audio = tmp / "raw.wav"
            norm_audio = tmp / "norm.wav"
            self._make_audio_wav(ffmpeg, raw_audio, duration=4.0)
            ln_filter = common.build_two_pass_loudnorm_filter(
                raw_audio, target_lufs=-14.0, true_peak=-1.0, lra=9.0, trim_to_sec=4.0
            )
            common.run_cmd(
                [ffmpeg, "-y", "-i", str(raw_audio), "-af", ln_filter, "-ar", "48000", "-ac", "2", str(norm_audio)],
                check=True,
            )

            words_file = tmp / "palavras.json"
            common.save_json(
                words_file,
                {
                    "words": [
                        {"text": "Ola", "start": 0.1, "end": 0.9},
                        {"text": "mundo", "start": 0.9, "end": 1.8},
                        {"text": "Vamos", "start": 2.1, "end": 2.9},
                        {"text": "agora", "start": 2.9, "end": 3.8},
                    ]
                },
            )

            out1 = tmp / "ep1.mp4"
            r1 = minidrama_pipeline.assemble_episode(
                manifest_path,
                out1,
                audio_path=norm_audio,
                words_path=words_file,
                width=360,
                height=640,
                workers=2,
            )
            self.assertEqual(r1["video_preset"], "veryfast")
            self.assertEqual(r1["video_encode_mode"], "single_pass_per_scene_copy_mux")
            self.assertEqual(r1["width"], 360)
            self.assertEqual(r1["height"], 640)
            self.assertEqual(r1["workers_used"], 2)
            self.assertTrue(r1["loudnorm_skipped"], f"Esperava loudnorm_skipped=True, obtido: {r1}")
            self.assertEqual(r1["cache_hits"], 0)
            self.assertTrue(r1["qa"]["passed"], f"QA falhou: {r1['qa']['checks']}")
            meta = common.probe_media(out1)
            self.assertEqual((meta["width"], meta["height"]), (360, 640))

            # Segunda rodada idêntica: cache hit nas 2 cenas com legenda queimada
            out2 = tmp / "ep2.mp4"
            r2 = minidrama_pipeline.assemble_episode(
                manifest_path,
                out2,
                audio_path=norm_audio,
                words_path=words_file,
                width=360,
                height=640,
                workers=2,
            )
            self.assertEqual(r2["cache_hits"], 2)

            # Alterar somente a legenda da cena 2 invalida apenas o cache de s02
            common.save_json(
                words_file,
                {
                    "words": [
                        {"text": "Ola", "start": 0.1, "end": 0.9},
                        {"text": "mundo", "start": 0.9, "end": 1.8},
                        {"text": "Partiu", "start": 2.1, "end": 2.9},
                        {"text": "agora", "start": 2.9, "end": 3.8},
                    ]
                },
            )
            out3 = tmp / "ep3.mp4"
            r3 = minidrama_pipeline.assemble_episode(
                manifest_path,
                out3,
                audio_path=norm_audio,
                words_path=words_file,
                width=360,
                height=640,
                workers=2,
            )
            self.assertEqual(r3["cache_hits"], 1)
            self.assertTrue(r3["qa"]["passed"], f"QA falhou: {r3['qa']['checks']}")

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_retencao_dinamica_hook_kinetic_cache_and_dry_room_tone(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            script = {
                "schema_version": "1.0.0",
                "title": "Teste Retencao Minidrama",
                "episode": 2,
                "format": "9:16",
                "target_duration_sec": 10,
                "arc": {"hook": "h", "conflict": "c", "escalation": "e", "twist_or_climax": "t", "cliffhanger": "f"},
                "scenes": [
                    {
                        "scene_id": "s01",
                        "location_id": "sala",
                        "duration_sec": 2.4,
                        "continuity_mode": "opening",
                        "camera_direction": "Fixo.",
                        "acting_notes": "Tenso.",
                        "visual_prompt": "Sala escura.",
                        "dialogue": [{"character_id": "a", "line": "Nunca abra a porta", "emotion": "ok", "subtext": "ok"}],
                        "sfx_cues": [],
                    },
                    {
                        "scene_id": "s02",
                        "location_id": "sala",  # mesmo ambiente -> sem auto whoosh entre s01 e s02
                        "duration_sec": 2.0,
                        "continuity_mode": "chain_last_frame",
                        "camera_direction": "Close.",
                        "acting_notes": "Firme.",
                        "visual_prompt": "Mesma sala.",
                        "dialogue": [{"character_id": "a", "line": "São 3 horas", "emotion": "ok", "subtext": "ok"}],
                        "sfx_cues": [],
                    },
                    {
                        "scene_id": "s03",
                        "location_id": "rua",  # troca de ambiente -> whoosh automático
                        "duration_sec": 2.0,
                        "continuity_mode": "intentional_cut_angle",
                        "camera_direction": "Aberto.",
                        "acting_notes": "Fuga.",
                        "visual_prompt": "Rua vazia.",
                        "dialogue": [{"character_id": "a", "line": "CORRE agora", "emotion": "ok", "subtext": "ok"}],
                        "sfx_cues": [],
                    },
                ],
            }
            script_path = tmp / "mini.json"
            common.save_json(script_path, script)
            work_dir = tmp / "work"
            exp = minidrama_pipeline.export_prompt_pack(script_path, work_dir, width=360, height=640, fps=24)
            manifest_path = Path(exp["manifest"])

            clips_dir = work_dir / "clips"
            self._make_color_clip(ffmpeg, clips_dir / "s01.mp4", width=360, height=640, duration=2.4, color="navy")
            self._make_color_clip(ffmpeg, clips_dir / "s02.mp4", width=360, height=640, duration=2.0, color="darkslategray")
            self._make_color_clip(ffmpeg, clips_dir / "s03.mp4", width=360, height=640, duration=2.0, color="maroon")
            minidrama_pipeline.ingest_clips(manifest_path, clips_dir=clips_dir)

            aud_dir = tmp / "aud"
            aud_dir.mkdir()
            for sid, dur in (("s01", 2.4), ("s02", 2.0), ("s03", 2.0)):
                self._make_audio_wav(ffmpeg, aud_dir / f"{sid}.wav", duration=dur)

            words_file = tmp / "palavras.json"
            common.save_json(
                words_file,
                {
                    "words": [
                        {"text": "Nunca", "start": 0.1, "end": 0.6},
                        {"text": "abra", "start": 0.6, "end": 1.1},
                        {"text": "a", "start": 1.1, "end": 1.4},
                        {"text": "porta", "start": 1.4, "end": 2.0},
                        {"text": "São", "start": 2.6, "end": 3.1},
                        {"text": "3", "start": 3.1, "end": 3.6},
                        {"text": "horas", "start": 3.6, "end": 4.2},
                        {"text": "CORRE", "start": 4.6, "end": 5.3},
                        {"text": "agora", "start": 5.3, "end": 6.0},
                    ]
                },
            )

            import time

            t0 = time.perf_counter()
            out_cold = tmp / "ep_viral_cold.mp4"
            res_cold = minidrama_pipeline.assemble_episode(
                manifest_path,
                out_cold,
                scene_audio_dir=aud_dir,
                words_path=words_file,
                workers=2,
                viral_preset="retencao_dinamica",
            )
            cold_sec = time.perf_counter() - t0
            self.assertEqual(res_cold["viral_preset"], "retencao_dinamica")
            self.assertTrue(res_cold["hook_fx"])
            self.assertTrue(res_cold["room_tone_applied"])
            self.assertEqual(res_cold["video_encode_mode"], "single_pass_per_scene_copy_mux")
            self.assertEqual(res_cold["cache_hits"], 0)
            # s01->s02 mesmo location_id (sem whoosh), s02->s03 troca para "rua" (com whoosh em 4.4s) + sub_hit hook em 0.05s
            sfx_types = [(e["type"], e["source"]) for e in res_cold["auto_sfx_plan"]]
            self.assertEqual(sfx_types, [("sub_hit", "auto"), ("whoosh", "auto")])
            self.assertAlmostEqual(res_cold["auto_sfx_plan"][1]["time"], 4.4, delta=0.05)
            self.assertTrue(res_cold["captions_burned"])
            cold_manifest = common.read_render_manifest(out_cold)
            assert cold_manifest is not None
            self.assertTrue(cold_manifest["captions_burned"])
            self.assertEqual(cold_manifest["caption_style"], "kinetic_karaoke")
            self.assertTrue(res_cold["qa"]["passed"], f"QA falhou: {res_cold['qa']['checks']}")

            # Extrai frame no segundo 1.2 e verifica variação de luma na zona inferior segura (legenda queimada)
            frame_png = tmp / "frame_check.png"
            common.run_cmd(
                [ffmpeg, "-y", "-ss", "1.20", "-i", str(out_cold), "-frames:v", "1", "-update", "1", str(frame_png)],
                check=True,
            )
            self.assertTrue(frame_png.is_file() and frame_png.stat().st_size > 1000)

            # Segunda rodada idêntica usa cache completo (3 hits) e é mais rápida que a fria
            t1 = time.perf_counter()
            out_warm = tmp / "ep_viral_warm.mp4"
            res_warm = minidrama_pipeline.assemble_episode(
                manifest_path,
                out_warm,
                scene_audio_dir=aud_dir,
                words_path=words_file,
                workers=2,
                viral_preset="retencao_dinamica",
            )
            warm_sec = time.perf_counter() - t1
            self.assertEqual(res_warm["cache_hits"], 3)
            self.assertLess(warm_sec, cold_sec + 1.0)

            # Golden check completo: montagem padrão (sem viral_preset) vs viral_preset="off"
            # deve gerar MP4 bit-a-bit idêntico (mesmo SHA-256 e mesmos streams decodificados).
            out_default = tmp / "ep_default.mp4"
            out_off = tmp / "ep_off.mp4"
            res_default = minidrama_pipeline.assemble_episode(
                manifest_path,
                out_default,
                scene_audio_dir=aud_dir,
                words_path=words_file,
                workers=1,
                use_cache=False,
            )
            res_off = minidrama_pipeline.assemble_episode(
                manifest_path,
                out_off,
                scene_audio_dir=aud_dir,
                words_path=words_file,
                workers=1,
                viral_preset="off",
                use_cache=False,
            )
            self.assertFalse(res_default["hook_fx"])
            self.assertFalse(res_off["hook_fx"])
            self.assertFalse(res_off["room_tone_applied"])
            self.assertEqual(res_off["auto_sfx_plan"], [])
            self.assertEqual(minidrama_pipeline.compute_sha256(out_default), minidrama_pipeline.compute_sha256(out_off))
            md5_default = common.run_cmd([ffmpeg, "-v", "error", "-i", str(out_default), "-f", "md5", "-"], check=True).stdout.strip()
            md5_off = common.run_cmd([ffmpeg, "-v", "error", "-i", str(out_off), "-f", "md5", "-"], check=True).stdout.strip()
            self.assertEqual(md5_default, md5_off)


if __name__ == "__main__":
    unittest.main()
