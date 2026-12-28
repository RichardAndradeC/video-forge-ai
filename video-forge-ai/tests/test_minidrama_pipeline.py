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


if __name__ == "__main__":
    unittest.main()
