"""Testes automatizados (unittest/pytest) para o pipeline video-forge-ai."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import analyze_reference  # noqa: E402
import analytics_loop  # noqa: E402
import assemble_video  # noqa: E402
import common  # noqa: E402
import fetch_reference  # noqa: E402
import publish_adapters  # noqa: E402
import social_queue  # noqa: E402

try:
    import numpy as np  # type: ignore
    from PIL import Image, ImageDraw  # type: ignore
    HAS_IMAGING = True
except ImportError:
    HAS_IMAGING = False


class TestPlatformDetectionAndErrors(unittest.TestCase):
    def test_youtube_urls(self) -> None:
        for url in (
            "https://www.youtube.com/watch?v=Ei2Lf3fP_6I",
            "https://youtu.be/Ei2Lf3fP_6I",
            "https://youtube.com/shorts/abcdef123",
        ):
            res = fetch_reference.detect_platform(url)
            self.assertEqual(res["platform"], "youtube")
            self.assertEqual(res["source_type"], "url")

    def test_instagram_facebook_other_urls(self) -> None:
        self.assertEqual(fetch_reference.detect_platform("https://www.instagram.com/reel/XYZ/")["platform"], "instagram")
        self.assertEqual(fetch_reference.detect_platform("https://fb.watch/abc123/")["platform"], "facebook")
        self.assertEqual(fetch_reference.detect_platform("https://vimeo.com/123456")["platform"], "vimeo")
        self.assertEqual(fetch_reference.detect_platform("https://example.com/clip.mp4")["platform"], "direct_url")

    def test_tiktok_video_vs_photo_carousel(self) -> None:
        vid = fetch_reference.detect_platform("https://www.tiktok.com/@canal/video/123456789")
        self.assertEqual(vid["platform"], "tiktok")
        self.assertFalse(vid["is_photo_carousel"])

        photo = fetch_reference.detect_platform("https://www.tiktok.com/@canal/photo/123456789")
        self.assertEqual(photo["platform"], "tiktok")
        self.assertTrue(photo["is_photo_carousel"])

    def test_local_file_detection(self) -> None:
        res = fetch_reference.detect_platform("./raw/meu_video.mov")
        self.assertEqual(res["source_type"], "local_file")
        self.assertTrue(res["valid_extension"])

    def test_error_classification(self) -> None:
        self.assertEqual(
            fetch_reference.classify_ytdlp_error("ERROR: Requested content is not available, login required")["category"],
            "login_required",
        )
        self.assertEqual(
            fetch_reference.classify_ytdlp_error("HTTP Error 403: Forbidden")["category"],
            "http_403_or_signature",
        )
        self.assertEqual(
            fetch_reference.classify_ytdlp_error("This video is private")["category"],
            "private_account",
        )
        self.assertEqual(
            fetch_reference.classify_ytdlp_error("Video not available in your country")["category"],
            "geo_blocked",
        )
        self.assertEqual(
            fetch_reference.classify_ytdlp_error("ERROR: [TikTok] Unsupported URL: /photo/123")["category"],
            "photo_carousel",
        )


class TestSchemasAndTemplates(unittest.TestCase):
    def test_templates_validate_against_schemas(self) -> None:
        pairs = [
            ("character_bible_exemplo.json", "character_bible.schema.json"),
            ("minidrama_exemplo.json", "minidrama_script.schema.json"),
            ("scene_plan_exemplo.json", "scene_plan.schema.json"),
        ]
        for tpl, schema in pairs:
            data = common.load_json(REPO_ROOT / "templates" / tpl)
            errors = common.validate_against_schema(data, schema)
            self.assertEqual(errors, [], f"Template {tpl} falhou no schema {schema}: {errors}")

    def test_blueprint_builder_and_schema(self) -> None:
        meta = {
            "platform": "youtube",
            "source_type": "url",
            "original_url": "https://youtu.be/test",
            "media": {"width": 1080, "height": 1920, "duration_sec": 38.0, "fps": 30.0, "aspect_ratio": "9:16", "has_audio": True},
        }
        bp = analyze_reference.build_blueprint(meta, [4.7, 10.1, 15.1, 21.85, 25.95, 32.3])
        errors = common.validate_against_schema(bp, "style_blueprint.schema.json")
        self.assertEqual(errors, [])
        self.assertTrue(bp["anti_plagiarism_attestation"]["no_verbatim_script"])


class TestAspectAndAssembly(unittest.TestCase):
    def test_aspect_ratio_classifier(self) -> None:
        self.assertEqual(common.classify_aspect_ratio(1080, 1920), "9:16")
        self.assertEqual(common.classify_aspect_ratio(1920, 1080), "16:9")
        self.assertEqual(common.classify_aspect_ratio(1080, 1080), "1:1")
        self.assertEqual(common.classify_aspect_ratio(1080, 1350), "4:5")

    def test_reframe_crop_even_dimensions_no_bars(self) -> None:
        cw, ch, x, y = assemble_video.compute_reframe_crop(1920, 1080, 1080, 1920, focus_x=0.5)
        self.assertEqual(ch, 1080)
        self.assertEqual(cw % 2, 0)
        self.assertEqual(x % 2, 0)
        self.assertEqual(y, 0)
        self.assertAlmostEqual(cw / ch, 9 / 16, places=2)

    def test_chapters_text(self) -> None:
        txt = assemble_video.build_chapters_text([(0.0, "Intro"), (12.4, "História"), (75.2, "Conclusão")])
        self.assertTrue(txt.startswith("00:00 Intro\n"))
        self.assertIn("00:12 História\n", txt)
        self.assertIn("01:15 Conclusão\n", txt)


class TestQueueAndAnalytics(unittest.TestCase):
    def test_social_queue_add_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            qpath = tmp / "queue.json"
            item = social_queue.add_item(
                qpath,
                title="Teste Short",
                media_path="out/teste.mp4",
                platform="youtube",
                scheduled_for="2026-12-28T18:00:00-03:00",
                mode="local_only",
            )
            self.assertEqual(item["status"], "queued")
            queue = common.load_json(qpath)
            ics_path = tmp / "cal.ics"
            csv_path = tmp / "cal.csv"
            social_queue.export_ics(queue, ics_path)
            social_queue.export_csv(queue, csv_path)
            self.assertIn("BEGIN:VCALENDAR", ics_path.read_text(encoding="utf-8"))
            self.assertIn("Teste Short", csv_path.read_text(encoding="utf-8"))

    def test_publish_adapter_blocks_without_gate(self) -> None:
        with self.assertRaises(PermissionError):
            publish_adapters.publish_youtube(
                {"title": "Sem aprovação", "media_path": "out/x.mp4", "gate_approved_by_user": False},
                dry_run=True,
            )

    def test_analytics_loop_sample_csv(self) -> None:
        videos = analytics_loop.load_metrics_csv(REPO_ROOT / "analytics" / "sample_metrics.example.csv")
        report = analytics_loop.analyze_metrics(videos)
        errors = common.validate_against_schema(report, "metrics_report.schema.json")
        self.assertEqual(errors, [])
        self.assertEqual(report["summary"]["total_videos"], 3)
        self.assertGreater(report["summary"]["total_views"], 0)
        md = analytics_loop.render_learnings_md(report)
        self.assertIn("Aprendizados Ativos", md)


@unittest.skipUnless(HAS_IMAGING, "Pillow/NumPy não instalados neste ambiente")
class TestImagingAndAudio(unittest.TestCase):
    def test_extract_last_frame_fallback_from_black(self) -> None:
        import extract_last_frame

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            sharp_path = tmp / "f1.png"
            img = Image.new("RGB", (128, 128), (40, 40, 40))
            draw = ImageDraw.Draw(img)
            for i in range(0, 128, 8):
                draw.line([(i, 0), (i, 127)], fill=(240, 240, 240), width=2)
                draw.line([(0, i), (127, i)], fill=(240, 240, 240), width=2)
            img.save(sharp_path)

            black_path = tmp / "f2.png"
            Image.new("RGB", (128, 128), (0, 0, 0)).save(black_path)

            selected, report = extract_last_frame.select_best_tail_frame([sharp_path, black_path])
            self.assertEqual(selected, sharp_path)
            self.assertTrue(report["fallback_used"])

    def test_sfx_synthesis_has_no_nan(self) -> None:
        import build_audio

        for kind in ("whoosh", "whoosh_long", "marker", "paper_land", "sub_hit", "horn_distant", "chalk", "click"):
            sig = build_audio.synthesize_sfx(kind)
            self.assertGreater(len(sig), 0)
            self.assertTrue(np.isfinite(sig).all(), f"NaN/Inf detectado em SFX {kind}")


import fetch_media  # noqa: E402
import qa_check  # noqa: E402
import run_pipeline  # noqa: E402


class TestMediaQAAndRunner(unittest.TestCase):
    def test_fetch_media_license_filter(self) -> None:
        self.assertTrue(fetch_media.is_license_allowed("Public Domain"))
        self.assertTrue(fetch_media.is_license_allowed("CC BY 2.0"))
        self.assertTrue(fetch_media.is_license_allowed("CC0"))
        self.assertFalse(fetch_media.is_license_allowed("CC BY-NC 4.0"))
        self.assertFalse(fetch_media.is_license_allowed("CC BY-ND 3.0"))
        self.assertFalse(fetch_media.is_license_allowed("Fair Use"))
        self.assertFalse(fetch_media.is_license_allowed(""))

    def test_qa_check_pass_and_fail(self) -> None:
        good_meta = {
            "video_codec": "h264",
            "pix_fmt": "yuv420p",
            "color_space": "bt709",
            "aspect_ratio": "9:16",
            "has_audio": True,
            "audio_codec": "aac",
            "sample_rate": 48000,
        }
        good = qa_check.evaluate_media_qa(good_meta, {"integrated_lufs": -14.2, "true_peak_db": -1.0}, expected_format="9:16")
        self.assertTrue(good["passed"])

        bad_meta = dict(good_meta, pix_fmt="yuvj420p", color_space="bt470bg")
        bad = qa_check.evaluate_media_qa(bad_meta, {"integrated_lufs": -22.0, "true_peak_db": -0.1}, expected_format="9:16")
        self.assertFalse(bad["passed"])

    def test_run_pipeline_auto_vs_gated(self) -> None:
        proj = REPO_ROOT / "templates" / "project_suez.json"
        scr = REPO_ROOT / "templates" / "roteiro_suez_exemplo.md"
        scene = REPO_ROOT / "templates" / "scene_map_base.html"
        gated = run_pipeline.build_pipeline_steps(
            project_path=proj, script_path=scr, scene_path=scene, work_dir=REPO_ROOT / "work", out_mp4=REPO_ROOT / "out.mp4", auto=False
        )
        auto_steps = run_pipeline.build_pipeline_steps(
            project_path=proj, script_path=scr, scene_path=scene, work_dir=REPO_ROOT / "work", out_mp4=REPO_ROOT / "out.mp4", auto=True
        )
        prev_gated = next(s for s in gated if s["id"] == "preview")
        prev_auto = next(s for s in auto_steps if s["id"] == "preview")
        self.assertTrue(prev_gated["gate_after"])
        self.assertFalse(prev_auto["gate_after"])
        self.assertEqual([s["id"] for s in auto_steps], ["voice", "assets", "audio", "preview", "render", "qa"])


import ass_captions  # noqa: E402
import fetch_broll  # noqa: E402
import podcast_cutter  # noqa: E402


class TestV2Modules(unittest.TestCase):
    def test_style_catalog_and_youtube_template_schemas(self) -> None:
        catalog = common.load_json(REPO_ROOT / "assets" / "styles" / "paletas_e_estilos.json")
        self.assertEqual(common.validate_against_schema(catalog, "style_catalog.schema.json"), [])
        self.assertGreaterEqual(len(catalog.get("styles", [])), 6)

        yt = common.load_json(REPO_ROOT / "templates" / "youtube_longo_exemplo.json")
        self.assertEqual(common.validate_against_schema(yt, "youtube_long_script.schema.json"), [])
        self.assertEqual(len(yt.get("title_options", [])), 3)

    def test_fetch_broll_orientation_and_parsers(self) -> None:
        self.assertTrue(fetch_broll.matches_orientation(1080, 1920, "portrait"))
        self.assertFalse(fetch_broll.matches_orientation(1920, 1080, "portrait"))
        self.assertTrue(fetch_broll.matches_orientation(1920, 1080, "landscape"))
        self.assertTrue(fetch_broll.matches_orientation(1080, 1080, "square"))

        pexels_payload = {
            "videos": [
                {
                    "id": 99,
                    "url": "https://www.pexels.com/video/99/",
                    "duration": 12,
                    "user": {"name": "Alice"},
                    "video_files": [
                        {"file_type": "video/mp4", "width": 1080, "height": 1920, "link": "https://cdn.example/p.mp4"},
                        {"file_type": "video/mp4", "width": 1920, "height": 1080, "link": "https://cdn.example/l.mp4"},
                    ],
                }
            ]
        }
        p_res = fetch_broll.parse_pexels_videos(pexels_payload, orientation="portrait")
        self.assertEqual(len(p_res), 1)
        self.assertEqual(p_res[0]["source"], "pexels")
        self.assertEqual(p_res[0]["height"], 1920)

        pixabay_payload = {
            "hits": [
                {
                    "id": 42,
                    "pageURL": "https://pixabay.com/videos/42/",
                    "duration": 8,
                    "user": "Bob",
                    "videos": {"large": {"url": "https://cdn.example/pix.mp4", "width": 1920, "height": 1080}},
                }
            ]
        }
        px_res = fetch_broll.parse_pixabay_videos(pixabay_payload, orientation="landscape")
        self.assertEqual(len(px_res), 1)
        self.assertEqual(px_res[0]["source"], "pixabay")

    def test_ass_captions_srt_and_karaoke(self) -> None:
        self.assertEqual(ass_captions.format_ass_time(65.34), "0:01:05.34")
        self.assertEqual(ass_captions.hex_to_ass_bgr("#E5D64B"), "&H004BD6E5")
        srt = "1\n00:00:00,000 --> 00:00:02,000\nCanal de Suez travou\n"
        words = ass_captions.parse_srt(srt)
        self.assertEqual(len(words), 4)
        ass_txt = ass_captions.build_ass_karaoke(words, highlight_hex="#E5D64B")
        self.assertIn("[V4+ Styles]", ass_txt)
        self.assertIn(r"{\kf", ass_txt)
        self.assertIn("Suez", ass_txt)

    def test_podcast_cutter_silencedetect_and_edl_schema(self) -> None:
        stderr = (
            "[silencedetect @ 0x1] silence_start: 1.000\n"
            "[silencedetect @ 0x1] silence_end: 2.000 | silence_duration: 1.000\n"
            "[silencedetect @ 0x1] silence_start: 3.500\n"
        )
        silences = podcast_cutter.parse_silencedetect(stderr, total_duration=4.0)
        self.assertEqual(len(silences), 2)
        keeps = podcast_cutter.compute_keep_segments(silences, total_duration=4.0, pad_sec=0.08, min_keep_sec=0.25)
        self.assertEqual(len(keeps), 2)
        self.assertAlmostEqual(keeps[0]["start"], 0.0, places=3)
        self.assertAlmostEqual(keeps[0]["end"], 1.08, places=3)

        edl = {
            "schema_version": "1.0.0",
            "source_video": "sample.mp4",
            "source_duration_sec": 4.0,
            "silence_threshold_db": -35.0,
            "min_silence_sec": 0.55,
            "silences_detected": silences,
            "keep_segments": keeps,
            "clips": [
                {
                    "id": "clip_01",
                    "title": "Gancho principal",
                    "start": 0.0,
                    "end": 4.0,
                    "viral_score": podcast_cutter.score_viral_candidate(20, 22, 18, 17),
                    "focus_x": 0.5,
                    "rubric": {
                        "hook_strength": 20,
                        "clarity_standalone": 22,
                        "emotional_tension": 18,
                        "payoff_or_twist": 17,
                    },
                }
            ],
        }
        self.assertEqual(common.validate_against_schema(edl, "podcast_edl.schema.json"), [])


import build_comic_cover  # noqa: E402
import build_comic_prompts  # noqa: E402
import render_comic_reel  # noqa: E402


class TestComicStory2D(unittest.TestCase):
    def test_comic_schema_template_and_catalog_style(self) -> None:
        sb = common.load_json(REPO_ROOT / "templates" / "comic_story_exemplo.json")
        self.assertEqual(common.validate_against_schema(sb, "comic_storyboard.schema.json"), [])
        self.assertGreaterEqual(len(sb["scenes"]), 5)

        catalog = common.load_json(REPO_ROOT / "assets" / "styles" / "paletas_e_estilos.json")
        self.assertIn("comic_story_2d", [s["id"] for s in catalog["styles"]])

    def test_comic_prompt_pack_and_loopback_guard(self) -> None:
        sb = common.load_json(REPO_ROOT / "templates" / "comic_story_exemplo.json")
        pack = build_comic_prompts.build_prompt_pack(sb)
        self.assertEqual(pack["scene_count"], len(sb["scenes"]))
        self.assertIn("Dona Marta", pack["prompts"][1]["positive_prompt"])
        md = build_comic_prompts.render_prompts_markdown(pack)
        self.assertIn("prompts", md.lower())

        self.assertTrue(build_comic_prompts.is_local_url("http://127.0.0.1:8188"))
        self.assertTrue(build_comic_prompts.is_local_url("http://localhost:8188"))
        self.assertFalse(build_comic_prompts.is_local_url("https://example.com/api"))
        with self.assertRaises(PermissionError):
            build_comic_prompts.dispatch_local_comfyui(
                "https://example.com", REPO_ROOT / "templates" / "comic_story_exemplo.json", pack
            )

    def test_comic_cover_ass_and_zoompan_motions(self) -> None:
        ass = build_comic_cover.build_comic_cover_ass("Nem Perdeu", "O Fôlego!", onomatopoeia="VUUUSH!")
        self.assertIn("NEM PERDEU", ass)
        self.assertIn("O FÔLEGO!", ass)
        self.assertIn("VUUUSH!", ass)
        self.assertIn("CoverAccent", ass)

        for motion in ("zoom_in", "zoom_out", "pan_left", "pan_right", "punch_shake", "hold_breathe"):
            z, x, y = render_comic_reel.build_zoompan_expr(motion, 90)
            self.assertTrue(z and x and y)

    def test_render_comic_reel_dry_run(self) -> None:
        sb_path = REPO_ROOT / "templates" / "comic_story_exemplo.json"
        plan = render_comic_reel.render_storyboard(sb_path, REPO_ROOT / "out" / "dry.mp4", dry_run=True)
        self.assertEqual(plan["width"], 1080)
        self.assertEqual(plan["height"], 1920)
        self.assertGreater(plan["total_duration_sec"], 10.0)


if __name__ == "__main__":
    unittest.main()
