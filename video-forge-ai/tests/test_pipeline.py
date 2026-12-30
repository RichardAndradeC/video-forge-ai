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


class TestBugFixesV22(unittest.TestCase):
    def test_format_ass_time_carry_overflow(self) -> None:
        self.assertEqual(ass_captions.format_ass_time(59.996), "0:01:00.00")
        self.assertEqual(ass_captions.format_ass_time(3599.999), "1:00:00.00")
        self.assertEqual(ass_captions.format_ass_time(0.0), "0:00:00.00")
        self.assertEqual(ass_captions.format_ass_time(-2.5), "0:00:00.00")
        self.assertEqual(ass_captions.format_ass_time(65.344), "0:01:05.34")

    def test_two_pass_loudnorm_parser_and_filter(self) -> None:
        sample_stderr = (
            "[Parsed_loudnorm_0 @ 0x1]\n"
            "{\n"
            '  "input_i" : "-21.40",\n'
            '  "input_tp" : "-6.20",\n'
            '  "input_lra" : "4.10",\n'
            '  "input_thresh" : "-31.50",\n'
            '  "target_offset" : "0.15"\n'
            "}\n"
        )
        stats = common.parse_loudnorm_json(sample_stderr)
        self.assertIsNotNone(stats)
        flt = common.build_two_pass_loudnorm_filter(Path("dummy.wav"), fallback_stats=stats)
        self.assertIn("measured_I=-21.40", flt)
        self.assertIn("linear=true", flt)
        self.assertIn("offset=0.15", flt)

        silent_stderr = '{\n  "input_i" : "-inf",\n  "input_tp" : "-inf"\n}'
        self.assertIsNone(common.parse_loudnorm_json(silent_stderr))

    def test_bundled_ofl_fonts_and_fontsdir_filter(self) -> None:
        fonts_dir = REPO_ROOT / "assets" / "fonts"
        for name in ("Bangers-Regular.ttf", "Anton-Regular.ttf", "Inter[opsz,wght].ttf", "Oswald[wght].ttf"):
            self.assertTrue((fonts_dir / name).exists(), f"Fonte ausente: {name}")
        flt = common.build_ass_filter(Path("/tmp/test.ass"))
        self.assertIn("fontsdir=", flt)
        self.assertIn("assets/fonts", flt)

    def test_static_cover_no_fade_and_bangers_font(self) -> None:
        ass = build_comic_cover.build_comic_cover_ass("Teste", "Capa!", is_static_cover=True)
        self.assertIn("Bangers", ass)
        self.assertIn("Anton", ass)
        self.assertNotIn(r"\fad(", ass)

    def test_sync_scene_durations_from_words(self) -> None:
        scenes = [
            {"id": "s1", "duration_sec": 1.0, "narration": "um dois tres"},
            {"id": "s2", "duration_sec": 1.0, "narration": "quatro cinco seis"},
        ]
        words = [
            {"text": "um", "start": 0.0, "end": 0.4},
            {"text": "dois", "start": 0.4, "end": 0.8},
            {"text": "tres", "start": 0.8, "end": 1.3},
            {"text": "quatro", "start": 1.5, "end": 2.0},
            {"text": "cinco", "start": 2.0, "end": 2.5},
            {"text": "seis", "start": 2.5, "end": 3.1},
        ]
        synced = render_comic_reel.sync_scene_durations_from_words(scenes, words, tail_pad_sec=0.4)
        total = round(sum(s["duration_sec"] for s in synced), 3)
        self.assertGreaterEqual(total, 3.45)
        self.assertAlmostEqual(synced[0]["duration_sec"], 1.48, places=2)


import extract_last_frame  # noqa: E402
import render_map_short  # noqa: E402


class TestBugFixesV23(unittest.TestCase):
    def test_extract_last_frame_rejects_relative_fade_out(self) -> None:
        # Simula fade-out de baseline 125 caindo para 20.8 (acima de min_luma=12 absoluto!)
        candidates = [
            (Path("f1.png"), {"file": "f1.png", "sharpness": 120.0, "mean_luma": 125.0, "std_luma": 40.0}),
            (Path("f2.png"), {"file": "f2.png", "sharpness": 120.0, "mean_luma": 124.0, "std_luma": 39.0}),
            (Path("f3.png"), {"file": "f3.png", "sharpness": 115.0, "mean_luma": 122.0, "std_luma": 38.0}),
            (Path("f4.png"), {"file": "f4.png", "sharpness": 90.0, "mean_luma": 65.0, "std_luma": 25.0}),
            (Path("f5.png"), {"file": "f5.png", "sharpness": 75.0, "mean_luma": 20.8, "std_luma": 15.0}),
        ]
        selected, report = extract_last_frame.select_best_from_metrics(candidates, min_luma=12.0, min_luma_ratio=0.65)
        self.assertEqual(selected.name, "f3.png")
        self.assertTrue(report["fallback_used"])
        self.assertTrue(report["candidates"][-1]["is_relative_fade"])
        self.assertFalse(report["candidates"][-1]["is_valid"])

    def test_render_map_short_marker_injection_and_asset_sync(self) -> None:
        html = "<html><head><title>x</title></head><body><!-- VF_CONFIG --><script>console.log(1)</script></body></html>"
        out = render_map_short.inject_config_html(html, {"note": "</script>safe"})
        self.assertIn("window.__CONFIG__", out)
        self.assertIn(r"<\/script>safe", out)
        self.assertNotIn("<!-- VF_CONFIG -->", out)

        html_no_marker = "<html><head><title>x</title></head><body><script>1</script></body></html>"
        out2 = render_map_short.inject_config_html(html_no_marker, {"ok": True})
        self.assertIn("<script>window.__CONFIG__", out2)
        self.assertLess(out2.index("window.__CONFIG__"), out2.index("</head>"))

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            src = tmp / "src_assets"
            dst = tmp / "stage_assets"
            src.mkdir()
            dst.mkdir()
            (src / "new.png").write_bytes(b"new")
            (dst / "stale.png").write_bytes(b"old")
            render_map_short.sync_stage_assets(src, dst)
            self.assertTrue((dst / "new.png").exists())
            self.assertFalse((dst / "stale.png").exists())

    def test_fetch_media_licence_british_spelling_allowed(self) -> None:
        self.assertTrue(fetch_media.is_license_allowed("CC BY 4.0 Open Government Licence"))
        self.assertTrue(fetch_media.is_license_allowed("Public Domain Licence"))
        self.assertTrue(fetch_media.is_license_allowed("CC BY 3.0 (standard licence)"))
        self.assertFalse(fetch_media.is_license_allowed("CC BY-NC 4.0"))
        self.assertFalse(fetch_media.is_license_allowed("CC-BY-ND 3.0"))
        self.assertFalse(fetch_media.is_license_allowed("Non-Commercial"))
        self.assertFalse(fetch_media.is_license_allowed("CC BY-NC-SA"))
        self.assertFalse(fetch_media.is_license_allowed("Fair Use"))

    def test_ass_captions_overlap_sanitization_punctuation_and_pause_gap(self) -> None:
        raw_words = [
            {"text": "Olha", "start": 0.0, "end": 0.5},
            {"text": "isso!", "start": 0.35, "end": 0.8},  # overlap proposital
            {"text": "Espera", "start": 0.9, "end": 1.2},
            {"text": "agora.", "start": 1.55, "end": 2.0},  # pausa interna de 0.35s (< 0.45 quebra)
            {"text": "Final", "start": 2.05, "end": 2.4},
        ]
        cleaned = ass_captions.sanitize_words(raw_words)
        for i in range(1, len(cleaned)):
            self.assertGreaterEqual(cleaned[i]["start"], cleaned[i - 1]["end"])

        ass_txt = ass_captions.build_ass_karaoke(raw_words)
        dialogue_lines = [ln for ln in ass_txt.splitlines() if ln.startswith("Dialogue:")]
        # Quebrou após "isso!" e após "agora."
        self.assertEqual(len(dialogue_lines), 3)
        # Inseriu tag \k de pausa interna entre "Espera" e "agora."
        self.assertIn(r"{\k35}", dialogue_lines[1])
        # Verifica que nenhuma linha se sobrepõe à seguinte
        parsed_ranges: list[tuple[str, str]] = []
        for ln in dialogue_lines:
            parts = ln.split(",")
            parsed_ranges.append((parts[1], parts[2]))
        self.assertLessEqual(parsed_ranges[0][1], parsed_ranges[1][0])
        self.assertLessEqual(parsed_ranges[1][1], parsed_ranges[2][0])

    def test_social_queue_ics_escaping_and_naive_timezone(self) -> None:
        esc = social_queue.escape_ics_text("Título, parte 1; final\\teste\nlinha 2")
        self.assertEqual(esc, r"Título\, parte 1\; final\\teste\nlinha 2")

        # Naive datetime deve usar o timezone da fila (America/Bahia = UTC-3)
        try:
            dt_bahia = social_queue.parse_scheduled_datetime("2026-12-28T18:00:00", tz_name="America/Bahia")
            self.assertEqual(dt_bahia.utcoffset().total_seconds(), -3 * 3600)
        except ValueError as exc:
            # Em sistemas sem tzdata instalado, erro explícito é comportamento correto
            self.assertIn("tzdata", str(exc))

        with tempfile.TemporaryDirectory() as tmpdir:
            qpath = Path(tmpdir) / "q.json"
            social_queue.add_item(
                qpath,
                title="Roteiro, gancho; final!",
                media_path="out/a;b,c.mp4",
                platform="youtube",
                scheduled_for="2026-12-28T18:00:00-03:00",
            )
            ics_path = Path(tmpdir) / "cal.ics"
            social_queue.export_ics(common.load_json(qpath), ics_path)
            ics = ics_path.read_text(encoding="utf-8")
            self.assertIn(r"SUMMARY:[YOUTUBE] Roteiro\, gancho\; final!", ics)
            self.assertIn("DTSTART:20261228T210000Z", ics)

    def test_podcast_cutter_transcript_scoring(self) -> None:
        strong = podcast_cutter.score_transcript_window(
            "Por que ninguém te conta o segredo desse erro de 10 milhões? "
            "Na crise real o resultado foi absurdo e a lição mudou tudo.",
            duration_sec=10.0,
        )
        weak = podcast_cutter.score_transcript_window(
            "Então tipo assim né é meio complicado falar disso agora",
            duration_sec=10.0,
        )
        self.assertEqual(strong["score_source"], "transcript_heuristic")
        self.assertGreater(strong["viral_score"], weak["viral_score"])

        no_tx = podcast_cutter.build_candidate_clips(duration=60.0, words=None)
        self.assertEqual(no_tx[0]["score_source"], "default_no_transcript")
        self.assertNotEqual(no_tx[0]["viral_score"], 70.0)


@unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
class TestFFmpegIntegration(unittest.TestCase):
    def _make_tone_wav(self, ffmpeg: str, path: Path, duration: float, volume: float = 0.08) -> None:
        common.run_cmd(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:duration={duration:.3f}",
                "-af",
                f"volume={volume}",
                "-ar",
                "48000",
                "-ac",
                "2",
                str(path),
            ],
            check=True,
        )

    def _make_color_clip(self, ffmpeg: str, path: Path, w: int, h: int, video_dur: float, audio_dur: float) -> None:
        common.run_cmd(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c=0x114466:s={w}x{h}:r=30:d={video_dur:.3f}",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=330:duration={audio_dur:.3f}",
                "-af",
                "volume=0.06",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-ac",
                "2",
                str(path),
            ],
            check=True,
        )

    def test_build_comic_cover_bg_single_frame(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            bg = tmp / "bg.png"
            out_png = tmp / "cover.png"
            common.run_cmd(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=0x0B4F7A:s=540x960:d=1", "-frames:v", "1", "-update", "1", str(bg)],
                check=True,
            )
            build_comic_cover.render_cover_png(
                out_png,
                line_top="TESTE",
                line_accent="CAPA!",
                background=bg,
                width=540,
                height=960,
                margin_top_px=120,
            )
            self.assertTrue(out_png.exists())
            self.assertGreater(out_png.stat().st_size, 1000)

    def test_render_comic_reel_shorter_audio_and_qa_pass(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            sb = {
                "schema_version": "1.0.0",
                "project_id": "smoke_comic",
                "style_id": "comic_story_2d",
                "title": "Smoke Test",
                "width": 360,
                "height": 640,
                "fps": 24,
                "characters": [
                    {
                        "id": "sailor",
                        "name": "Marinheiro",
                        "role": "protagonista",
                        "visual_anchor": "young Brazilian sailor, blue jacket, yellow cap, bold ink outline",
                    }
                ],
                "art_direction": {
                    "global_style_prompt": "flat 2D comic book illustration, clean bold ink lines, cel shading, vibrant colors",
                    "negative_prompt": "photorealistic, 3d render, blurry, watermark, text, distorted hands",
                    "palette": {
                        "bg_hex": "#0B4F7A",
                        "bg_secondary_hex": "#072D4A",
                        "accent_hex": "#FF8A1E",
                        "primary_text_hex": "#FFF4DC",
                        "ink_hex": "#141416",
                    },
                },
                "cover": {"line_top": "SMOKE", "line_accent": "TEST!", "duration_sec": 1.0, "margin_top_px": 90},
                "scenes": [
                    {
                        "id": "s1",
                        "duration_sec": 1.0,
                        "narration": "Um teste rapido",
                        "characters_in_scene": ["sailor"],
                        "prompt_en": "Cartoon ocean ship bright comic ink lines",
                        "camera_motion": "zoom_in",
                    },
                    {
                        "id": "s2",
                        "duration_sec": 1.0,
                        "narration": "Sem cortar video",
                        "characters_in_scene": ["sailor"],
                        "prompt_en": "Cartoon sailor smiling bright comic ink lines",
                        "camera_motion": "zoom_out",
                    },
                ],
            }
            sb_path = tmp / "sb.json"
            common.save_json(sb_path, sb)
            wav = tmp / "short.wav"
            self._make_tone_wav(ffmpeg, wav, duration=1.2, volume=0.05)
            out_mp4 = tmp / "comic.mp4"
            res = render_comic_reel.render_storyboard(sb_path, out_mp4, audio_path=wav)
            meta = common.probe_media(out_mp4)
            self.assertGreaterEqual(meta["duration_sec"], 1.95)
            self.assertEqual(meta["color_space"], "bt709")
            self.assertEqual(meta["color_range"], "tv")
            self.assertTrue(res["qa"]["passed"], f"QA falhou: {res['qa']['checks']}")

    def test_assemble_normalize_clip_mismatched_audio(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            src = tmp / "src.mp4"
            dst = tmp / "norm.mp4"
            self._make_color_clip(ffmpeg, src, 640, 360, video_dur=3.0, audio_dur=1.2)
            assemble_video.normalize_clip(src, dst, width=360, height=640, fps=30, target_lufs=-14.0)
            meta = common.probe_media(dst)
            self.assertGreaterEqual(meta["duration_sec"], 2.95)
            self.assertEqual(meta["color_space"], "bt709")
            self.assertEqual(meta["color_range"], "tv")
            self.assertEqual(meta["pix_fmt"], "yuv420p")

    def test_podcast_cutter_silence_detect_and_cut(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            src = tmp / "pod.mp4"
            out_mp4 = tmp / "cut.mp4"
            # 1s tom + 1.2s silêncio + 1s tom
            common.run_cmd(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=0x223344:s=640x360:r=30:d=3.2",
                    "-f",
                    "lavfi",
                    "-i",
                    "aevalsrc='if(between(t,1.0,2.2),0,0.2*sin(2*PI*440*t))':s=48000:d=3.2",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    str(src),
                ],
                check=True,
            )
            dur, silences = podcast_cutter.detect_silences(src, threshold_db=-35.0, min_silence_sec=0.5)
            self.assertGreaterEqual(len(silences), 1)
            keeps = podcast_cutter.compute_keep_segments(silences, dur)
            self.assertGreaterEqual(len(keeps), 2)
            podcast_cutter.render_tight_vertical_cut(src, keeps, out_mp4, width=360, height=640)
            meta = common.probe_media(out_mp4)
            self.assertLess(meta["duration_sec"], 2.6)
            self.assertEqual(meta["color_range"], "tv")
            self.assertEqual(meta["color_space"], "bt709")

    def test_ass_captions_burn_with_bundled_fonts(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        if not render_comic_reel.detect_libass(ffmpeg):
            self.skipTest("FFmpeg sem suporte a libass")
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            src = tmp / "in.mp4"
            out_mp4 = tmp / "sub.mp4"
            ass_path = tmp / "cap.ass"
            self._make_color_clip(ffmpeg, src, 360, 640, video_dur=2.0, audio_dur=2.0)
            ass_txt = ass_captions.build_ass_karaoke(
                [
                    {"text": "Teste", "start": 0.1, "end": 0.6},
                    {"text": "karaokê", "start": 0.85, "end": 1.6},
                ],
                width=360,
                height=640,
                font_size=32,
                margin_v=80,
            )
            ass_path.write_text(ass_txt, encoding="utf-8")
            ass_captions.burn_ass_into_video(src, ass_path, out_mp4)
            meta = common.probe_media(out_mp4)
            self.assertEqual(meta["color_range"], "tv")
            self.assertEqual(meta["color_space"], "bt709")


class TestBugFixesV24(unittest.TestCase):
    def test_load_project_env_reads_dotenv_without_override(self) -> None:
        import os

        with tempfile.TemporaryDirectory() as tmpdir:
            env_file = Path(tmpdir) / ".env"
            env_file.write_text(
                "# comentario\n"
                "VF_TEST_KEY_A=\"valor_com_aspas\"\n"
                "export VF_TEST_KEY_B='valor_simples'\n"
                "VF_TEST_EXISTING=do_arquivo\n",
                encoding="utf-8",
            )
            os.environ["VF_TEST_EXISTING"] = "do_ambiente"
            os.environ.pop("VF_TEST_KEY_A", None)
            os.environ.pop("VF_TEST_KEY_B", None)
            try:
                loaded = common.load_project_env(env_file)
                self.assertEqual(loaded, [env_file])
                self.assertEqual(os.environ.get("VF_TEST_KEY_A"), "valor_com_aspas")
                self.assertEqual(os.environ.get("VF_TEST_KEY_B"), "valor_simples")
                self.assertEqual(os.environ.get("VF_TEST_EXISTING"), "do_ambiente")
            finally:
                for k in ("VF_TEST_KEY_A", "VF_TEST_KEY_B", "VF_TEST_EXISTING"):
                    os.environ.pop(k, None)

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_short_audio_loudnorm_pad_before_trim_after(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            for dur, trim_dur in ((0.9, 1.5), (1.2, 2.0)):
                wav = tmp / f"short_{dur}.wav"
                out_wav = tmp / f"norm_{dur}.wav"
                common.run_cmd(
                    [
                        ffmpeg,
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        f"sine=frequency=440:duration={dur}",
                        "-af",
                        "volume=0.05",
                        "-ar",
                        "48000",
                        "-ac",
                        "2",
                        str(wav),
                    ],
                    check=True,
                )
                flt = common.build_two_pass_loudnorm_filter(wav, target_lufs=-14.0, trim_to_sec=trim_dur)
                self.assertIn("apad=whole_dur=", flt)
                self.assertIn(f"atrim=0:{trim_dur:.3f}", flt)
                common.run_cmd(
                    [ffmpeg, "-y", "-i", str(wav), "-af", flt, "-ar", "48000", "-ac", "2", str(out_wav)],
                    check=True,
                )
                eb = qa_check.measure_loudness_ebur128(out_wav)
                self.assertIsNotNone(eb["integrated_lufs"])
                self.assertLessEqual(
                    abs(float(eb["integrated_lufs"]) - (-14.0)),
                    2.0,
                    f"Loudness fora do alvo para {dur}s->{trim_dur}s: {eb}",
                )

    def test_qa_gate_exit_code_propagation(self) -> None:
        from unittest import mock

        fail_qa = {"passed": False, "checks": [{"check": "loudness_target", "passed": False, "detail": "I=-24"}]}
        with mock.patch.object(render_comic_reel, "render_storyboard", return_value={"qa": fail_qa}):
            with mock.patch("sys.argv", ["render_comic_reel.py", "dummy.json"]):
                self.assertEqual(render_comic_reel.main(), 1)
            with mock.patch("sys.argv", ["render_comic_reel.py", "dummy.json", "--force"]):
                self.assertEqual(render_comic_reel.main(), 0)

        with mock.patch.object(assemble_video, "concat_from_manifest", return_value={"output": "x.mp4", "clips_count": 1, "duration_sec": 1.0}):
            with mock.patch.object(assemble_video, "run_media_qa", return_value=fail_qa):
                with mock.patch("sys.argv", ["assemble_video.py", "concat", "--manifest", "m.json", "--out", "x.mp4"]):
                    self.assertEqual(assemble_video.main(), 1)
                with mock.patch("sys.argv", ["assemble_video.py", "concat", "--manifest", "m.json", "--out", "x.mp4", "--force"]):
                    self.assertEqual(assemble_video.main(), 0)

        with mock.patch.object(podcast_cutter, "load_json", return_value={"keep_segments": []}):
            with mock.patch.object(podcast_cutter, "render_tight_vertical_cut", return_value=Path("x.mp4")):
                with mock.patch.object(podcast_cutter, "run_media_qa", return_value=fail_qa):
                    with mock.patch("sys.argv", ["podcast_cutter.py", "cut", "in.mp4", "--edl", "e.json", "--out", "x.mp4"]):
                        self.assertEqual(podcast_cutter.main(), 1)
                    with mock.patch("sys.argv", ["podcast_cutter.py", "cut", "in.mp4", "--edl", "e.json", "--out", "x.mp4", "--force"]):
                        self.assertEqual(podcast_cutter.main(), 0)


class TestDocsAndAdaptersV25(unittest.TestCase):
    def test_ass_captions_wraps_into_two_balanced_lines(self) -> None:
        import ass_captions

        words = [
            {"text": "Extraordinário", "start": 0.0, "end": 0.4},
            {"text": "experimento", "start": 0.45, "end": 0.9},
            {"text": "científico", "start": 1.15, "end": 1.6},
            {"text": "brasileiro", "start": 1.6, "end": 2.1},
        ]
        wrapped = ass_captions.split_chunk_two_lines(words, max_chars_per_line=22)
        self.assertEqual(len(wrapped), 2)
        self.assertEqual(
            [w["text"] for w in wrapped[0]],
            ["Extraordinário", "experimento"],
        )
        self.assertEqual(
            [w["text"] for w in wrapped[1]],
            ["científico", "brasileiro"],
        )

        ass_text = ass_captions.build_ass_karaoke(words, width=1080, height=1920)
        self.assertIn("WrapStyle: 2", ass_text)
        dialogues = [ln for ln in ass_text.splitlines() if ln.startswith("Dialogue:")]
        self.assertEqual(len(dialogues), 1)
        self.assertEqual(dialogues[0].count(r"\N"), 1)
        self.assertIn(r"\kf40", dialogues[0])
        # Pausa interna de 0.25s entre 'experimento' (0.9) e 'científico' (1.15) preservada após \N
        self.assertIn(r"\k25", dialogues[0])

    def test_tiktok_chunk_plan_rules(self) -> None:
        mib = 1024 * 1024
        self.assertEqual(publish_adapters.compute_tiktok_chunk_plan(10_000_000), (10_000_000, 1))
        self.assertEqual(publish_adapters.compute_tiktok_chunk_plan(64 * mib), (64 * mib, 1))
        self.assertEqual(publish_adapters.compute_tiktok_chunk_plan(155 * mib), (10 * mib, 15))
        with self.assertRaises(ValueError):
            publish_adapters.compute_tiktok_chunk_plan(0)

    def test_youtube_dry_run_category_thumb_and_publish_at(self) -> None:
        item = {
            "platform": "youtube",
            "title": "Teste YouTube",
            "media_path": "out/video.mp4",
            "mode": "scheduled",
            "scheduled_for": "2026-08-10T18:30:00",
            "category_id": "28",
            "thumbnail_path": "out/thumb.png",
            "gate_approved_by_user": True,
        }
        res = publish_adapters.publish_youtube(item, dry_run=True)
        self.assertEqual(res["categoryId"], "28")
        self.assertEqual(res["thumbnail_path"], "out/thumb.png")
        self.assertEqual(res["privacyStatus"], "private")
        self.assertIsNotNone(res["publishAt"])
        self.assertIn("-03:00", res["publishAt"])

    def test_tiktok_full_flow_mocked(self) -> None:
        import os
        import types
        from unittest import mock

        class FakeResponse:
            def __init__(self, payload: dict[str, object]) -> None:
                self._payload = payload

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict[str, object]:
                return self._payload

        calls: list[tuple[str, str, dict[str, object]]] = []

        def fake_post(url: str, **kwargs: object) -> FakeResponse:
            calls.append(("POST", url, kwargs))
            if url.endswith("/init/"):
                return FakeResponse({"data": {"upload_url": "https://upload.tiktok.example/put", "publish_id": "pub_123"}})
            if url.endswith("/status/fetch/"):
                return FakeResponse({"data": {"status": "PUBLISH_COMPLETE"}})
            raise AssertionError(f"Unexpected POST URL: {url}")

        def fake_put(url: str, **kwargs: object) -> FakeResponse:
            calls.append(("PUT", url, kwargs))
            return FakeResponse({})

        fake_requests = types.SimpleNamespace(post=fake_post, put=fake_put)
        with tempfile.TemporaryDirectory() as tmpdir:
            video = Path(tmpdir) / "clip.mp4"
            video.write_bytes(b"0123456789abcdef")
            item = {
                "platform": "tiktok",
                "title": "Teste TikTok",
                "media_path": str(video),
                "gate_approved_by_user": True,
            }
            with mock.patch.dict(os.environ, {"TIKTOK_ACCESS_TOKEN": "tok", "TIKTOK_POST_MODE": "direct_post"}):
                with mock.patch.dict(sys.modules, {"requests": fake_requests}):
                    res = publish_adapters.publish_tiktok(item, dry_run=False, poll_interval_sec=0.0, max_poll_attempts=2)

        self.assertEqual(res["publish_id"], "pub_123")
        self.assertEqual(res["chunks_uploaded"], 1)
        self.assertEqual(res["status"]["status"], "PUBLISH_COMPLETE")
        self.assertEqual([c[0] for c in calls], ["POST", "PUT", "POST"])
        put_headers = calls[1][2]["headers"]
        assert isinstance(put_headers, dict)
        self.assertEqual(put_headers["Content-Range"], "bytes 0-15/16")

    def test_instagram_full_flow_mocked(self) -> None:
        import os
        import types
        from unittest import mock

        class FakeResponse:
            def __init__(self, payload: dict[str, object]) -> None:
                self._payload = payload

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict[str, object]:
                return self._payload

        def make_fake_requests(statuses: list[str]) -> types.SimpleNamespace:
            idx = {"i": 0}
            seq: list[tuple[str, str]] = []

            def fake_post(url: str, **kwargs: object) -> FakeResponse:
                seq.append(("POST", url))
                if url.endswith("/media"):
                    return FakeResponse({"id": "container_42"})
                if url.endswith("/media_publish"):
                    return FakeResponse({"id": "ig_post_99"})
                raise AssertionError(f"Unexpected POST URL: {url}")

            def fake_get(url: str, **kwargs: object) -> FakeResponse:
                seq.append(("GET", url))
                st = statuses[min(idx["i"], len(statuses) - 1)]
                idx["i"] += 1
                return FakeResponse({"status_code": st})

            return types.SimpleNamespace(post=fake_post, get=fake_get, seq=seq)

        env = {
            "INSTAGRAM_ACCESS_TOKEN": "tok",
            "INSTAGRAM_IG_USER_ID": "1784",
            "INSTAGRAM_PUBLIC_MEDIA_BASE_URL": "https://cdn.example.com/videos",
        }
        item = {
            "platform": "instagram",
            "title": "Teste Reels",
            "media_path": "out/reel.mp4",
            "gate_approved_by_user": True,
        }
        fake_ok = make_fake_requests(["IN_PROGRESS", "FINISHED"])
        with mock.patch.dict(os.environ, env):
            with mock.patch.dict(sys.modules, {"requests": fake_ok}):
                res = publish_adapters.publish_instagram(item, dry_run=False, poll_interval_sec=0.0, max_poll_attempts=4)
        self.assertTrue(res["published"])
        self.assertEqual(res["external_post_id"], "ig_post_99")
        self.assertEqual([m for m, _ in fake_ok.seq], ["POST", "GET", "GET", "POST"])

        fake_err = make_fake_requests(["ERROR"])
        with mock.patch.dict(os.environ, env):
            with mock.patch.dict(sys.modules, {"requests": fake_err}):
                with self.assertRaises(RuntimeError):
                    publish_adapters.publish_instagram(item, dry_run=False, poll_interval_sec=0.0, max_poll_attempts=2)


class TestSchemaAndVoiceV26(unittest.TestCase):
    def test_schema_fallback_catches_nested_errors(self) -> None:
        schema = common.load_json(common.SCHEMAS_DIR / "comic_storyboard.schema.json")
        broken = {
            "schema_version": "1.0.0",
            "project_id": "p",
            "style_id": "comic_story_2d",
            "title": "T",
            "characters": [],
            "art_direction": {"palette": {"bg_hex": "#000000", "ink_hex": "#111111", "primary_text_hex": "#FFFFFF", "accent_hex": "#FF0000"}},
            "cover": {"line_top": "A", "line_accent": "B"},
            "scenes": [
                {"id": "s1", "duration_sec": 1.0, "narration": "x", "camera_motion": "zoom_in"},
                {"id": "s2", "duration_sec": 1.0, "narration": "y", "camera_motion": "invalid_motion"},
            ],
        }
        errs = common._validate_schema_fallback(broken, schema)
        joined = "\n".join(errs)
        self.assertIn("global_style_prompt", joined)
        self.assertIn("negative_prompt", joined)
        self.assertIn("mínimo exigido é 1", joined)
        self.assertIn("prompt_en", joined)
        self.assertIn("invalid_motion", joined)

    def test_generate_voice_ssl_helpers_and_classification(self) -> None:
        import ssl

        import generate_voice

        self.assertEqual(generate_voice.classify_tts_error(ImportError("No module named edge_tts")), "missing_dependency")
        self.assertEqual(
            generate_voice.classify_tts_error(ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED")),
            "ssl",
        )
        self.assertEqual(generate_voice.classify_tts_error(ConnectionError("network unreachable")), "network")

        safe_ctx = generate_voice.build_ssl_context(insecure_ssl=False)
        self.assertEqual(safe_ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(safe_ctx.check_hostname)

        insecure_ctx = generate_voice.build_ssl_context(insecure_ssl=True)
        self.assertEqual(insecure_ctx.verify_mode, ssl.CERT_NONE)
        self.assertFalse(insecure_ctx.check_hostname)

        est = generate_voice.estimate_word_timestamps("Olá mundo novo", 3.0)
        self.assertEqual(len(est), 3)
        self.assertAlmostEqual(float(est[-1]["end"]), 3.0, places=3)

    def test_generate_voice_auto_fallback_and_audio_in(self) -> None:
        import ssl
        from unittest import mock

        import generate_voice

        ffmpeg = common.find_ffmpeg()
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            script = tmp / "roteiro.md"
            script.write_text("## Narração\nUm teste curto sem internet.\n", encoding="utf-8")
            out_dir = tmp / "out"

            def fake_espeak(text: str, out_wav: Path, **kwargs: object) -> str:
                if ffmpeg:
                    common.run_cmd(
                        [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2", str(out_wav)],
                        check=True,
                    )
                else:
                    out_wav.write_bytes(b"RIFF")
                return "espeak-ng"

            with mock.patch.object(
                generate_voice,
                "synthesize_edge_tts",
                side_effect=ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED"),
            ):
                with mock.patch.object(generate_voice, "synthesize_piper", side_effect=RuntimeError("piper ausente")):
                    with mock.patch.object(generate_voice, "synthesize_espeak", side_effect=fake_espeak):
                        with mock.patch.object(generate_voice, "try_transcribe_words_whisper", return_value=None):
                            with mock.patch(
                                "sys.argv",
                                ["generate_voice.py", "--script", str(script), "--out", str(out_dir), "--engine", "auto"],
                            ):
                                if ffmpeg:
                                    rc = generate_voice.main()
                                    self.assertEqual(rc, 0)
                                    data = common.load_json(out_dir / "palavras.json")
                                    self.assertEqual(data["engine"], "espeak-ng")
                                    self.assertTrue(data["fallback"])
                                    self.assertIn("ssl:", data["fallback_reason"])
                                    self.assertEqual(data["timing_source"], "estimated_linear")
                                    self.assertEqual(len(data["words"]), 5)

            if ffmpeg:
                ext = tmp / "ext.wav"
                common.run_cmd(
                    [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=1.5", str(ext)],
                    check=True,
                )
                out_ext = tmp / "out_ext"
                with mock.patch.object(generate_voice, "try_transcribe_words_whisper", return_value=None):
                    with mock.patch(
                        "sys.argv",
                        ["generate_voice.py", "--script", str(script), "--out", str(out_ext), "--audio-in", str(ext)],
                    ):
                        self.assertEqual(generate_voice.main(), 0)
                ext_data = common.load_json(out_ext / "palavras.json")
                self.assertEqual(ext_data["engine"], "external_audio")
                self.assertEqual(ext_data["timing_source"], "estimated_linear")
                self.assertTrue((out_ext / "voz.wav").exists())

    def test_edge_stream_cleans_empty_mp3_on_failure(self) -> None:
        import asyncio
        import types

        import generate_voice

        class FailingCommunicate:
            def __init__(self, **kwargs: object) -> None:
                pass

            async def stream(self):
                raise RuntimeError("boom before first byte")
                yield  # pragma: no cover

        fake_edge = types.SimpleNamespace(Communicate=FailingCommunicate)
        with tempfile.TemporaryDirectory() as tmpdir:
            mp3 = Path(tmpdir) / "voz.mp3"
            with self.assertRaises(RuntimeError):
                asyncio.run(generate_voice._run_edge_stream(fake_edge, {}, mp3))
            self.assertFalse(mp3.exists())

    @unittest.skipUnless(HAS_IMAGING, "Pillow/NumPy não instalados neste ambiente")
    def test_build_audio_exact_sample_alignment(self) -> None:
        import wave

        import build_audio

        for dur in (8.261, 9.357, 16.618):
            expected = int(round(dur * build_audio.SAMPLE_RATE))
            bed = build_audio.build_music_bed(dur)
            self.assertEqual(len(bed), expected)
            voice = np.zeros(expected, dtype=np.float32)
            ducked = build_audio.apply_ducking(bed[:-1], voice)
            self.assertEqual(len(ducked), expected)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            voice_wav = tmp / "voz.wav"
            with wave.open(str(voice_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(build_audio.SAMPLE_RATE)
                wf.writeframes(np.zeros(build_audio.SAMPLE_RATE, dtype=np.int16).tobytes())
            for dur in (8.261, 9.357, 16.618):
                out_dir = tmp / f"out_{dur}"
                res = build_audio.mix_project_audio(voice_wav, out_dir, duration_sec=dur)
                self.assertAlmostEqual(res["duration_sec"], dur, places=3)

    def test_synthesize_edge_tts_proxy_and_scoped_ssl_ctx(self) -> None:
        import asyncio
        import os
        import ssl
        import types
        from unittest import mock

        import generate_voice

        orig_ctx = object()
        seen: dict[str, object] = {}

        fake_comm = types.SimpleNamespace(SSL_CTX=orig_ctx)

        class FakeCommunicate:
            def __init__(
                self,
                text: str,
                voice: str,
                rate: str = "+0%",
                pitch: str = "+0Hz",
                boundary: str = "WordBoundary",
                proxy: str | None = None,
            ) -> None:
                seen["proxy"] = proxy
                seen["ctx_during_init"] = fake_comm.SSL_CTX

            async def stream(self):
                seen["ctx_during_stream"] = fake_comm.SSL_CTX
                yield {"type": "audio", "data": b"ID3"}

        fake_edge = types.SimpleNamespace(Communicate=FakeCommunicate, communicate=fake_comm)
        ca_ctx = ssl.create_default_context()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ca_file = tmp / "proxy-ca.pem"
            ca_file.write_text("dummy", encoding="utf-8")
            mp3 = tmp / "voz.mp3"

            # Com proxy + CA customizada: passa proxy e troca SSL_CTX de forma escopada
            env = {
                "https_proxy": "http://proxy.internal:3128",
                "SSL_CERT_FILE": str(ca_file),
            }
            with mock.patch.dict(os.environ, env, clear=True):
                with mock.patch.dict(sys.modules, {"edge_tts": fake_edge}):
                    with mock.patch.object(generate_voice, "build_ssl_context", return_value=ca_ctx):
                        asyncio.run(
                            generate_voice.synthesize_edge_tts(
                                "Olá", mp3, voice="pt-BR-AntonioNeural", rate="+0%", pitch="+0Hz"
                            )
                        )
            self.assertEqual(seen["proxy"], "http://proxy.internal:3128")
            self.assertIs(seen["ctx_during_init"], ca_ctx)
            self.assertIs(seen["ctx_during_stream"], ca_ctx)
            self.assertIs(fake_comm.SSL_CTX, orig_ctx)

            # Sem proxy e sem CA customizada: comportamento padrão intacto
            seen.clear()
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch.dict(sys.modules, {"edge_tts": fake_edge}):
                    asyncio.run(
                        generate_voice.synthesize_edge_tts(
                            "Olá", mp3, voice="pt-BR-AntonioNeural", rate="+0%", pitch="+0Hz"
                        )
                    )
            self.assertIsNone(seen["proxy"])
            self.assertIs(seen["ctx_during_stream"], orig_ctx)
            self.assertIs(fake_comm.SSL_CTX, orig_ctx)

            # Restaura SSL_CTX mesmo se stream() levantar exceção
            class BrokenCommunicate(FakeCommunicate):
                async def stream(self):
                    raise RuntimeError("boom")
                    yield  # pragma: no cover

            fake_edge_err = types.SimpleNamespace(Communicate=BrokenCommunicate, communicate=fake_comm)
            with mock.patch.dict(os.environ, env, clear=True):
                with mock.patch.dict(sys.modules, {"edge_tts": fake_edge_err}):
                    with mock.patch.object(generate_voice, "build_ssl_context", return_value=ca_ctx):
                        with self.assertRaises(RuntimeError):
                            asyncio.run(
                                generate_voice.synthesize_edge_tts(
                                    "Olá", mp3, voice="pt-BR-AntonioNeural", rate="+0%", pitch="+0Hz"
                                )
                            )
            self.assertIs(fake_comm.SSL_CTX, orig_ctx)
            self.assertFalse(mp3.exists())

    def test_synthesize_edge_tts_retry_behavior(self) -> None:
        import asyncio
        import ssl
        from unittest import mock

        import generate_voice

        with tempfile.TemporaryDirectory() as tmpdir:
            mp3 = Path(tmpdir) / "voz.mp3"
            attempts = {"n": 0}
            sleeps: list[float] = []

            async def fake_synth(*args: object, **kwargs: object):
                attempts["n"] += 1
                if attempts["n"] < 3:
                    raise TimeoutError("socket read timed out")
                return [{"text": "Olá", "start": 0.0, "end": 0.3, "duration": 0.3}]

            async def fake_sleep(sec: float) -> None:
                sleeps.append(sec)

            with mock.patch.object(generate_voice, "synthesize_edge_tts", side_effect=fake_synth):
                with mock.patch.object(asyncio, "sleep", side_effect=fake_sleep):
                    res = asyncio.run(
                        generate_voice.synthesize_edge_tts_with_retry(
                            "Olá",
                            mp3,
                            voice="pt-BR-AntonioNeural",
                            rate="+0%",
                            pitch="+0Hz",
                            retries=3,
                            retry_delay_sec=1.5,
                        )
                    )
            self.assertEqual(attempts["n"], 3)
            self.assertEqual(sleeps, [1.5, 3.0])
            self.assertEqual(len(res), 1)

            # Erro SSL não deve fazer retry
            ssl_attempts = {"n": 0}

            async def fake_ssl_fail(*args: object, **kwargs: object):
                ssl_attempts["n"] += 1
                raise ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED")

            with mock.patch.object(generate_voice, "synthesize_edge_tts", side_effect=fake_ssl_fail):
                with self.assertRaises(ssl.SSLCertVerificationError):
                    asyncio.run(
                        generate_voice.synthesize_edge_tts_with_retry(
                            "Olá",
                            mp3,
                            voice="pt-BR-AntonioNeural",
                            rate="+0%",
                            pitch="+0Hz",
                            retries=3,
                            retry_delay_sec=1.0,
                        )
                    )
            self.assertEqual(ssl_attempts["n"], 1)


class TestViralPresetV28(unittest.TestCase):
    def test_viral_preset_resolution_and_golden_off(self) -> None:
        import viral_preset

        p_off = viral_preset.resolve_viral_preset("off", flow="minidrama")
        self.assertFalse(p_off["kinetic_captions"])
        self.assertFalse(p_off["auto_sfx"])
        self.assertFalse(p_off["hook_punch"])
        self.assertFalse(p_off["room_tone"])
        self.assertEqual(p_off["sfx_rule"], "none")

        p_dyn_mini = viral_preset.resolve_viral_preset("retencao_dinamica", flow="minidrama")
        self.assertTrue(p_dyn_mini["kinetic_captions"])
        self.assertEqual(p_dyn_mini["sfx_rule"], "location_change_only")
        self.assertLessEqual(p_dyn_mini["hook_zoom_max"], 1.07)

        p_dyn_comic = viral_preset.resolve_viral_preset("retencao_dinamica", flow="comic")
        self.assertEqual(p_dyn_comic["sfx_rule"], "scene_boundaries")
        self.assertTrue(p_dyn_comic["comic_cover_overlay"])

        self.assertRaises(ValueError, viral_preset.resolve_viral_preset, "invalido")

        # Golden off: saída ASS padrão idêntica ao formato legado (sem pop nem override de cor)
        words = [
            {"text": "Segredo", "start": 0.0, "end": 0.5},
            {"text": "10", "start": 0.5, "end": 1.0},
            {"text": "FINAL", "start": 1.0, "end": 1.6},
        ]
        ass_off = ass_captions.build_ass_karaoke(words)
        self.assertNotIn(r"\fscx92", ass_off)
        self.assertNotIn(r"\1c", ass_off)
        self.assertIn("Style: Default,Inter,58,&H00E8F0F4,&H004BD6E5,&H001C1816,", ass_off)
        self.assertIn(",380,1", ass_off)

    def test_kinetic_ass_captions_snapshot_safe_zone_and_power_word_limit(self) -> None:
        words = [
            {"text": "Nunca", "start": 0.0, "end": 0.45},
            {"text": "pense", "start": 0.45, "end": 0.85},
            {"text": "em", "start": 0.85, "end": 1.05},
            {"text": "100%", "start": 1.05, "end": 1.55},
            {"text": "AGORA", "start": 2.2, "end": 2.65},
            {"text": "acabou", "start": 2.65, "end": 3.05},
            {"text": "tudo", "start": 3.05, "end": 3.45},
            {"text": "segredo", "start": 3.45, "end": 3.90},
        ]
        ass_txt = ass_captions.build_ass_karaoke(
            words,
            width=1080,
            height=1920,
            primary_hex="#FFFFFF",
            highlight_hex="#FFE135",
            outline_hex="#000000",
            margin_v=380,
            kinetic=True,
            power_word_hex="#FF6B6B",
        )
        self.assertIn("WrapStyle: 2", ass_txt)
        self.assertIn(",96,96,380,1", ass_txt)
        self.assertIn("&H00FFFFFF,&H0035E1FF,&H00000000", ass_txt)
        dialogues = [ln for ln in ass_txt.splitlines() if ln.startswith("Dialogue:")]
        self.assertEqual(len(dialogues), 2)
        for dl in dialogues:
            self.assertIn(r"{\fscx92\fscy92\t(0,90,\fscx103\fscy103)\t(90,160,\fscx100\fscy100)}", dl)
            self.assertLessEqual(dl.count(r"\N"), 1)
            # No máximo 1 power word por bloco (cada uma abre e fecha \1c&\2c uma única vez)
            self.assertEqual(dl.count(r"\1c&H006B6BFF&\2c&H006B6BFF&"), 1)
            self.assertEqual(dl.count(r"\1c&H00FFFFFF&\2c&H0035E1FF&"), 1)
        # Bloco 1 prioriza 100% (número) sobre Nunca (lista); Bloco 2 prioriza AGORA (CAIXA ALTA) sobre segredo
        self.assertIn(r"{\1c&H006B6BFF&\2c&H006B6BFF&}{\kf50}100%", dialogues[0])
        self.assertIn(r"{\1c&H006B6BFF&\2c&H006B6BFF&}{\kf45}AGORA", dialogues[1])

    def test_auto_sfx_planner_suppression_and_minidrama_locations(self) -> None:
        import viral_preset

        manifest_scenes = [
            {"scene_id": "s01", "location_id": "sala", "target_duration_sec": 3.0},
            {"scene_id": "s02", "location_id": "sala", "target_duration_sec": 3.0},  # mesmo ambiente -> sem SFX
            {"scene_id": "s03", "location_id": "rua", "target_duration_sec": 4.0},   # troca de ambiente -> whoosh
        ]
        cuts = viral_preset.derive_cut_times_from_manifest(manifest_scenes, only_location_change=True)
        self.assertEqual(cuts, [6.0])

        manual = [{"type": "horn_distant", "time": 5.85, "gain_db": -18.0, "note": "buzina"}]
        plan = viral_preset.plan_auto_sfx(
            cut_times=cuts + [8.0],
            manual_events=manual,
            tension_window=(7.8, 9.5),
            duration_sec=10.0,
            include_hook=True,
            suppress_radius_sec=0.3,
        )
        # manual a 5.85 suprime cut em 6.0 (distância 0.15 <= 0.30); tension_window 7.8 suprime whoosh em 8.0
        by_note = {(e.get("source"), e.get("note")): e for e in plan}
        self.assertIn(("manual", "buzina"), by_note)
        self.assertIn(("auto", "auto_hook"), by_note)
        self.assertIn(("auto", "auto_tension_window"), by_note)
        self.assertEqual(by_note[("auto", "auto_hook")]["gain_db"], -20.0)
        self.assertFalse(any(e.get("source") == "auto" and abs(e["time"] - 6.0) < 0.01 for e in plan))
        self.assertFalse(any(e.get("source") == "auto" and abs(e["time"] - 8.0) < 0.01 for e in plan))

        # Sem conflito manual em 3.5 -> whoosh -24 dB presente
        plan2 = viral_preset.plan_auto_sfx(cut_times=[3.5], manual_events=[], duration_sec=6.0)
        self.assertTrue(any(e["type"] == "whoosh" and e["gain_db"] == -24.0 and e["source"] == "auto" for e in plan2))

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_comic_reel_fast_hook_preserves_duration_cover_and_qa(self) -> None:
        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            sb = {
                "schema_version": "1.0.0",
                "project_id": "comic_viral_smoke",
                "style_id": "comic_story_2d",
                "title": "Smoke Viral",
                "width": 360,
                "height": 640,
                "fps": 24,
                "characters": [
                    {
                        "id": "ana",
                        "name": "Ana",
                        "role": "protagonista",
                        "visual_anchor": "young Brazilian woman in blue jacket, bold ink outline",
                    }
                ],
                "art_direction": {
                    "global_style_prompt": "flat 2D comic book illustration, clean bold ink lines, cel shading, vibrant colors",
                    "negative_prompt": "photorealistic, 3d render, blurry, watermark, text, distorted hands",
                    "palette": {
                        "bg_hex": "#0B4F7A",
                        "bg_secondary_hex": "#072D4A",
                        "accent_hex": "#FF8A1E",
                        "primary_text_hex": "#FFF4DC",
                        "ink_hex": "#141416",
                    },
                },
                "cover": {"line_top": "NUNCA DIGA", "line_accent": "100%!", "duration_sec": 2.4, "margin_top_px": 90},
                "scenes": [
                    {
                        "id": "s1",
                        "duration_sec": 2.6,
                        "narration": "Nunca subestime 100 por cento.",
                        "characters_in_scene": ["ana"],
                        "prompt_en": "Cartoon swimmer looking stunned in bright indoor pool",
                        "camera_motion": "hold_breathe",
                    },
                    {
                        "id": "s2",
                        "duration_sec": 2.0,
                        "narration": "Agora tudo mudou.",
                        "characters_in_scene": ["ana"],
                        "prompt_en": "Cartoon swimmer smiling gliding fast in teal lane",
                        "camera_motion": "zoom_in",
                    },
                ],
            }
            sb_path = tmp / "sb.json"
            common.save_json(sb_path, sb)
            wav_path = tmp / "audio.wav"
            common.run_cmd(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4.6", "-af", "volume=0.08", "-ar", "48000", "-ac", "2", str(wav_path)],
                check=True,
            )
            words_path = tmp / "palavras.json"
            common.save_json(
                words_path,
                {
                    "words": [
                        {"text": "Nunca", "start": 0.1, "end": 0.6},
                        {"text": "subestime", "start": 0.6, "end": 1.3},
                        {"text": "100", "start": 1.3, "end": 1.8},
                        {"text": "AGORA", "start": 2.7, "end": 3.4},
                        {"text": "mudou", "start": 3.4, "end": 4.2},
                    ]
                },
            )

            dry_off = render_comic_reel.render_storyboard(
                sb_path, tmp / "off.mp4", audio_path=wav_path, words_path=words_path, viral_preset="off", dry_run=True
            )
            dry_on = render_comic_reel.render_storyboard(
                sb_path, tmp / "on.mp4", audio_path=wav_path, words_path=words_path, viral_preset="retencao_dinamica", dry_run=True
            )
            self.assertEqual(dry_off["total_duration_sec"], dry_on["total_duration_sec"])

            out_mp4 = tmp / "comic_viral.mp4"
            cover_png = tmp / "cover.png"
            res = render_comic_reel.render_storyboard(
                sb_path,
                out_mp4,
                audio_path=wav_path,
                words_path=words_path,
                cover_out=cover_png,
                viral_preset="retencao_dinamica",
            )
            self.assertTrue(out_mp4.is_file())
            self.assertTrue(cover_png.is_file() and cover_png.stat().st_size > 1000)
            meta = common.probe_media(out_mp4)
            self.assertAlmostEqual(float(meta["duration_sec"]), dry_on["total_duration_sec"], delta=0.25)
            self.assertTrue(res["qa"]["passed"], f"QA falhou: {res['qa']['checks']}")

    def test_room_tone_filter_and_hook_zoom_guardrails(self) -> None:
        import viral_preset

        zoom_vf = viral_preset.build_hook_zoom_filter(360, 640, fps=24, zoom_max=1.15, duration_sec=2.2)
        self.assertIn("zoompan=", zoom_vf)
        self.assertIn("1+0.0700*", zoom_vf)  # teto duro <= 1.07x
        self.assertIn(":d=1:s=360x640:fps=24", zoom_vf)

        rt_graph = viral_preset.build_ffmpeg_room_tone_filter_graph("0:a", duration_sec=5.0)
        self.assertIn("anoisesrc=color=pink", rt_graph)
        self.assertIn("highpass=f=80,lowpass=f=1200", rt_graph)
        self.assertIn("volume=-50.0dB", rt_graph)
        self.assertIn("afade=t=in:st=0:d=0.300", rt_graph)

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_podcast_cutter_room_tone_with_ffmpeg(self) -> None:
        import podcast_cutter
        import qa_check

        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            src = tmp / "pod.mp4"
            common.run_cmd(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=size=640x360:rate=24:duration=2.4",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=220:duration=2.4",
                    "-af",
                    "volume=0.05",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    str(src),
                ],
                check=True,
            )
            out = tmp / "pod_9x16_viral.mp4"
            podcast_cutter.render_tight_vertical_cut(
                src,
                [{"start": 0.0, "end": 2.2}],
                out,
                width=360,
                height=640,
                viral_preset="retencao_dinamica",
            )
            self.assertTrue(out.is_file())
            qa = qa_check.run_media_qa(out)
            self.assertTrue(qa["passed"], f"QA falhou no corte de podcast: {qa['checks']}")

    @unittest.skipUnless(HAS_IMAGING, "Pillow/NumPy não instalados neste ambiente")
    def test_build_audio_room_tone_only_without_bed_and_sfx_sources(self) -> None:
        import wave

        import build_audio

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            voice_wav = tmp / "voz.wav"
            with wave.open(str(voice_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(build_audio.SAMPLE_RATE)
                wf.writeframes(np.zeros(build_audio.SAMPLE_RATE * 2, dtype=np.int16).tobytes())

            res_no_bed = build_audio.mix_project_audio(
                voice_wav,
                tmp / "no_bed",
                duration_sec=3.0,
                cut_times=[1.5],
                sfx_events=[{"type": "click", "time": 1.4, "gain_db": -22.0, "note": "manual"}],
                viral_preset="retencao_dinamica",
                use_bed=False,
            )
            self.assertTrue(res_no_bed["room_tone_applied"])
            sources = {ev["source"] for ev in res_no_bed["events"]}
            self.assertEqual(sources, {"manual", "auto"})

            res_with_bed = build_audio.mix_project_audio(
                voice_wav,
                tmp / "with_bed",
                duration_sec=3.0,
                cut_times=[1.5],
                viral_preset="retencao_dinamica",
                use_bed=True,
            )
            self.assertFalse(res_with_bed["room_tone_applied"])

    def test_build_audio_resolves_tension_window_from_audio_bed_and_ass_flow_cli(self) -> None:
        import subprocess
        import viral_preset

        suez = common.load_json(REPO_ROOT / "templates" / "project_suez.json")
        tw = viral_preset.resolve_tension_window(suez)
        self.assertEqual(tw, [26.0, 32.6])

        # Fallback quando tension_window está só na raiz do projeto
        self.assertEqual(viral_preset.resolve_tension_window({"tension_window": [10.0, 14.0]}), [10.0, 14.0])
        self.assertIsNone(viral_preset.resolve_tension_window({}))

        # Garante que build_audio.py realmente chama resolve_tension_window(project)
        ba_src = (SCRIPTS_DIR / "build_audio.py").read_text(encoding="utf-8")
        self.assertIn("resolve_tension_window(project)", ba_src)

        # Com tension_window resolvida de audio_bed, o sub_hit da virada em 26.0s é planejado
        plan = viral_preset.plan_auto_sfx(cut_times=[15.0], tension_window=tw, duration_sec=35.0)
        self.assertTrue(
            any(ev["type"] == "sub_hit" and ev["note"] == "auto_tension_window" and abs(ev["time"] - 26.0) < 0.01 for ev in plan)
        )

        # --flow no CLI de ass_captions aceita fluxo explícito sem falhar
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            w_path = tmp / "words.json"
            out_ass = tmp / "out.ass"
            common.save_json(w_path, {"words": [{"text": "NUNCA", "start": 0.0, "end": 0.6}]})
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "ass_captions.py"),
                    str(w_path),
                    "--out-ass",
                    str(out_ass),
                    "--viral-preset",
                    "retencao_dinamica",
                    "--flow",
                    "comic",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("kinetic=True", proc.stdout)
            self.assertIn(r"\fscx92", out_ass.read_text(encoding="utf-8"))

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_comic_reel_golden_off_matches_default_mp4_bit_for_bit(self) -> None:
        import hashlib

        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            sb = {
                "schema_version": "1.0.0",
                "project_id": "comic_golden_off",
                "style_id": "comic_story_2d",
                "title": "Golden Off",
                "width": 360,
                "height": 640,
                "fps": 24,
                "characters": [
                    {
                        "id": "ana",
                        "name": "Ana",
                        "role": "protagonista",
                        "visual_anchor": "young swimmer in blue jacket, clean ink outline",
                    }
                ],
                "art_direction": {
                    "global_style_prompt": "flat 2D comic book illustration, cel shading",
                    "negative_prompt": "photorealistic, 3d render, watermark",
                    "palette": {
                        "bg_hex": "#0B4F7A",
                        "bg_secondary_hex": "#072D4A",
                        "accent_hex": "#FF8A1E",
                        "primary_text_hex": "#FFF4DC",
                        "ink_hex": "#141416",
                    },
                },
                "cover": {"line_top": "GOLDEN", "line_accent": "CHECK", "duration_sec": 2.4, "margin_top_px": 90},
                "scenes": [
                    {
                        "id": "s1",
                        "duration_sec": 2.2,
                        "narration": "Cena um curta.",
                        "characters_in_scene": ["ana"],
                        "prompt_en": "Cartoon swimmer looking forward",
                        "camera_motion": "hold_breathe",
                    },
                    {
                        "id": "s2",
                        "duration_sec": 2.0,
                        "narration": "Cena dois curta.",
                        "characters_in_scene": ["ana"],
                        "prompt_en": "Cartoon swimmer smiling",
                        "camera_motion": "zoom_in",
                    },
                ],
            }
            sb_path = tmp / "sb.json"
            common.save_json(sb_path, sb)
            wav_path = tmp / "audio.wav"
            common.run_cmd(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4.2", "-af", "volume=0.08", "-ar", "48000", "-ac", "2", str(wav_path)],
                check=True,
            )
            words_path = tmp / "words.json"
            common.save_json(words_path, {"words": [{"text": "Cena", "start": 0.2, "end": 0.8}, {"text": "dois.", "start": 2.4, "end": 3.0}]})

            out_default = tmp / "default.mp4"
            out_off = tmp / "off.mp4"
            render_comic_reel.render_storyboard(sb_path, out_default, audio_path=wav_path, words_path=words_path)
            render_comic_reel.render_storyboard(sb_path, out_off, audio_path=wav_path, words_path=words_path, viral_preset="off")
            sha_default = hashlib.sha256(out_default.read_bytes()).hexdigest()
            sha_off = hashlib.sha256(out_off.read_bytes()).hexdigest()
            self.assertEqual(sha_default, sha_off)

    def test_sfx_cuts_sync_to_words_doc_starts_and_throttle_gaps(self) -> None:
        import viral_preset

        # 1) Storyboard comic com duração nominal errada (4.0s), mas fala real termina em 6.8s -> corte real em 6.98s
        scenes = [
            {"id": "s1", "duration_sec": 4.0, "narration": "Dois tokens"},
            {"id": "s2", "duration_sec": 4.0, "narration": "Mais dois"},
        ]
        words = [
            {"text": "Dois", "start": 0.2, "end": 3.0},
            {"text": "tokens", "start": 3.1, "end": 6.8},
            {"text": "Mais", "start": 7.0, "end": 8.0},
            {"text": "dois", "start": 8.1, "end": 9.2},
        ]
        cuts = viral_preset.derive_cut_times_from_storyboard(scenes, words=words)
        self.assertEqual(cuts, [6.98])
        synced = render_comic_reel.sync_scene_durations_from_words(scenes, words)
        self.assertEqual(cuts, [round(synced[0]["duration_sec"], 3)])

        # 2) Doc (project_suez.json): usa start/end reais em vez de cair em 0.1s
        suez = common.load_json(REPO_ROOT / "templates" / "project_suez.json")
        self.assertEqual(
            viral_preset.derive_cut_times_from_storyboard(suez["scenes"]),
            [4.7, 10.1, 15.1, 21.85, 25.95, 32.3],
        )

        # 3) Minidrama com words: alinha fronteira de mudança de location_id ao timestamp real
        m_scenes = [
            {"scene_id": "s1", "location_id": "sala", "target_duration_sec": 3.0},
            {"scene_id": "s2", "location_id": "rua", "target_duration_sec": 3.0},
        ]
        m_cuts = viral_preset.derive_cut_times_from_manifest(
            m_scenes,
            only_location_change=True,
            words=words,
            dialogue_token_counts={"s1": 2, "s2": 2},
        )
        self.assertEqual(m_cuts, [6.9])  # ponto médio entre tokens@6.8 e Mais@7.0

        # 4) Fallback sem storyboard/manifesto com 18 pausas de >=0.55s: limita a no máximo 1 a cada >=6s
        many_words: list[dict[str, object]] = []
        t = 0.0
        for i in range(19):
            many_words.append({"text": f"p{i}", "start": round(t, 2), "end": round(t + 1.8, 2)})
            t += 2.45  # 0.65s de pausa a cada 2.45s (~18 pausas em ~46s)
        throttled = viral_preset.derive_cut_times_from_word_gaps(many_words, min_gap_sec=0.55, min_spacing_sec=6.0)
        self.assertGreaterEqual(len(throttled), 2)
        self.assertLessEqual(len(throttled), 8)
        for a, b in zip(throttled, throttled[1:]):
            self.assertGreaterEqual(b - a, 6.0 - 1e-6)

    def test_golden_pre_preset_ass_pinned_hash(self) -> None:
        import hashlib

        words = [
            {"text": "Nunca", "start": 0.10, "end": 0.55},
            {"text": "deixe", "start": 0.55, "end": 0.95},
            {"text": "o", "start": 0.95, "end": 1.15},
            {"text": "SEGREDO", "start": 1.15, "end": 1.75},
            {"text": "sumir", "start": 1.95, "end": 2.45},
            {"text": "em", "start": 2.45, "end": 2.70},
            {"text": "10", "start": 2.70, "end": 3.15},
            {"text": "segundos.", "start": 3.15, "end": 3.75},
        ]
        ass_txt = ass_captions.build_ass_karaoke(words, width=1080, height=1920, margin_v=380)
        self.assertEqual(
            hashlib.sha256(ass_txt.encode("utf-8")).hexdigest(),
            "701bd1d4a1ec69c36daddc5c78c346bc76cea9b1d7608a0c6af826b78e89292f",
        )

    def test_golden_matches_pre_preset_commit_061483e_when_git_present(self) -> None:
        import hashlib
        import io
        import subprocess
        import tarfile

        git_root = REPO_ROOT.parent if (REPO_ROOT.parent / ".git").exists() else REPO_ROOT
        has_commit = subprocess.run(
            ["git", "-C", str(git_root), "rev-parse", "--verify", "061483e^{commit}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if has_commit.returncode != 0 or not common.find_ffmpeg():
            self.skipTest("Commit pré-preset 061483e ou FFmpeg não disponível neste ambiente")

        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            arch = subprocess.run(
                ["git", "-C", str(git_root), "archive", "061483e"],
                capture_output=True,
                check=True,
            )
            legacy_repo = tmp / "legacy_061483e"
            legacy_repo.mkdir()
            with tarfile.open(fileobj=io.BytesIO(arch.stdout), mode="r:*") as tf:
                tf.extractall(legacy_repo)
            legacy_scripts = legacy_repo / "video-forge-ai" / "scripts"
            if not legacy_scripts.is_dir():
                legacy_scripts = legacy_repo / "scripts"

            sb = {
                "schema_version": "1.0.0",
                "project_id": "comic_golden_061483e",
                "style_id": "comic_story_2d",
                "title": "Golden 061483e",
                "width": 360,
                "height": 640,
                "fps": 24,
                "characters": [
                    {"id": "ana", "name": "Ana", "role": "protagonista", "visual_anchor": "young swimmer in blue jacket"}
                ],
                "art_direction": {
                    "global_style_prompt": "flat 2D comic book illustration",
                    "negative_prompt": "blurry",
                    "palette": {
                        "bg_hex": "#0B4F7A",
                        "bg_secondary_hex": "#072D4A",
                        "accent_hex": "#FF8A1E",
                        "primary_text_hex": "#FFF4DC",
                        "ink_hex": "#141416",
                    },
                },
                "cover": {"line_top": "GOLDEN", "line_accent": "LEGADO", "duration_sec": 2.4, "margin_top_px": 90},
                "scenes": [
                    {
                        "id": "s1",
                        "duration_sec": 2.2,
                        "narration": "Cena um curta.",
                        "characters_in_scene": ["ana"],
                        "prompt_en": "Cartoon swimmer looking forward",
                        "camera_motion": "hold_breathe",
                    },
                    {
                        "id": "s2",
                        "duration_sec": 2.0,
                        "narration": "Cena dois curta.",
                        "characters_in_scene": ["ana"],
                        "prompt_en": "Cartoon swimmer smiling",
                        "camera_motion": "zoom_in",
                    },
                ],
            }
            sb_path = tmp / "sb.json"
            common.save_json(sb_path, sb)
            wav_path = tmp / "audio.wav"
            common.run_cmd(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4.2", "-af", "volume=0.08", "-ar", "48000", "-ac", "2", str(wav_path)],
                check=True,
            )
            words_path = tmp / "words.json"
            common.save_json(words_path, {"words": [{"text": "Cena", "start": 0.2, "end": 0.8}, {"text": "dois.", "start": 2.4, "end": 3.0}]})

            out_legacy = tmp / "legacy_061483e.mp4"
            subprocess.run(
                [
                    sys.executable,
                    str(legacy_scripts / "render_comic_reel.py"),
                    str(sb_path),
                    "--audio",
                    str(wav_path),
                    "--words",
                    str(words_path),
                    "--out",
                    str(out_legacy),
                ],
                check=True,
            )
            out_off = tmp / "current_off.mp4"
            render_comic_reel.render_storyboard(sb_path, out_off, audio_path=wav_path, words_path=words_path, viral_preset="off")
            self.assertEqual(
                hashlib.sha256(out_legacy.read_bytes()).hexdigest(),
                hashlib.sha256(out_off.read_bytes()).hexdigest(),
            )


class TestAudioRhythmFase2(unittest.TestCase):
    def _write_tone_and_gaps_wav(self, out_wav: Path, segments: list[tuple[float, float, int]], sr: int = 48000) -> None:
        """Grava WAV PCM16 mono a partir de segmentos `(duration_sec, amp, freq_hz)`."""
        import array
        import math
        import wave

        buf = array.array("h")
        for dur, amp, freq in segments:
            n = int(round(dur * sr))
            for i in range(n):
                if amp <= 0.0:
                    buf.append(0)
                else:
                    # Envelope curto (10 ms) evita degrau no próprio tom de teste
                    env = 1.0
                    edge = min(int(0.01 * sr), max(1, n // 4))
                    if i < edge:
                        env = i / edge
                    elif i >= n - edge:
                        env = (n - 1 - i) / edge
                    val = int(round(32767.0 * amp * env * math.sin(2.0 * math.pi * freq * (i / sr))))
                    buf.append(max(-32768, min(32767, val)))
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(buf.tobytes())

    def test_shift_timeline_monotonic_sfx_clamp_and_zero_gap_insert(self) -> None:
        import audio_rhythm

        words = [
            {"text": "Ola", "start": 0.1, "end": 0.5, "duration": 0.4},
            {"text": "mundo", "start": 1.4, "end": 1.9, "duration": 0.5},  # gap de 0.9s antes (corte -0.45s em [0.7, 1.15])
            {"text": "agora", "start": 1.9, "end": 2.4, "duration": 0.5},  # gap 0.0s antes (inserção +0.18s em 1.9)
        ]
        edits = [
            {"kind": "cut_silence", "start_sec": 0.70, "end_sec": 1.15, "delta_sec": -0.45},
            {"kind": "insert_pause", "start_sec": 1.90, "end_sec": 1.90, "delta_sec": 0.18},
        ]
        scenes = [
            {"id": "s1", "start": 0.0, "end": 1.25},
            {"id": "s2", "start": 1.25, "end": 2.60},
        ]
        sfx_events = [
            {"type": "whoosh", "time": 0.95, "note": "dentro_do_corte"},
            {"type": "sub_hit", "time": 2.00, "note": "depois_do_insert"},
        ]
        res = audio_rhythm.shift_timeline(
            edits,
            words=words,
            scenes=scenes,
            sfx_events=sfx_events,
            tension_window=[1.30, 2.30],
            duration_sec=2.60,
        )
        self.assertAlmostEqual(res["total_delta_sec"], -0.27, places=4)
        self.assertAlmostEqual(res["duration_sec"], 2.33, places=4)

        nw = res["words"]
        # Palavra "mundo" desloca -0.45s; seu end (1.90) FICA antes da pausa inserida em 1.90; "agora" avança +0.18s
        self.assertAlmostEqual(nw[1]["start"], 0.95, places=3)
        self.assertAlmostEqual(nw[1]["end"], 1.45, places=3)
        self.assertAlmostEqual(nw[2]["start"], 1.63, places=3)
        self.assertAlmostEqual(nw[2]["end"], 2.13, places=3)
        for a, b in zip(nw, nw[1:]):
            self.assertLessEqual(a["start"], b["start"])
            self.assertLessEqual(a["end"], b["start"] + 1e-6)

        # SFX dentro do corte (0.95 em [0.70, 1.15]) é clampado para 0.70 e nunca inverte ordem com "mundo"@0.95
        nsfx = res["sfx_events"]
        self.assertAlmostEqual(nsfx[0]["time"], 0.70, places=3)
        self.assertEqual(nsfx[0]["clamped_from_sec"], 0.95)
        self.assertLessEqual(nsfx[0]["time"], nw[1]["start"])
        self.assertAlmostEqual(nsfx[1]["time"], 1.73, places=3)
        self.assertEqual(res["tension_window"], [0.85, 2.03])

    def test_timing_source_gate_blocks_estimated_and_missing(self) -> None:
        import audio_rhythm

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            wav = tmp / "voz.wav"
            self._write_tone_and_gaps_wav(wav, [(0.4, 0.25, 330), (0.9, 0.0, 0), (0.4, 0.25, 440)])
            orig_bytes = wav.read_bytes()

            for idx, payload in enumerate(
                [
                    {
                        "timing_source": "estimated_linear",
                        "text": "Inicio. Fim.",
                        "words": [{"text": "Inicio", "start": 0.0, "end": 0.4}, {"text": "Fim", "start": 1.3, "end": 1.7}],
                    },
                    {
                        "text": "Inicio. Fim.",
                        "words": [{"text": "Inicio", "start": 0.0, "end": 0.4}, {"text": "Fim", "start": 1.3, "end": 1.7}],
                    },
                ]
            ):
                wp = tmp / f"palavras_{idx}.json"
                common.save_json(wp, payload)
                rep = audio_rhythm.apply_prosody_to_narration(wav, wp)
                self.assertFalse(rep["applied"])
                self.assertIn("unsupported_timing_source", rep["skipped_reason"])
                self.assertTrue(rep.get("warning"))
                self.assertEqual(wav.read_bytes(), orig_bytes)

    def test_prosody_real_wav_cut_and_insert_no_click_and_rms_guard(self) -> None:
        import audio_rhythm

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            wav = tmp / "voz.wav"
            # [0.00-0.50] fala1 | [0.50-1.40] silêncio 900ms (cortar para 450ms)
            # [1.40-1.90] fala2 | [1.90-2.80] ruído alto 900ms (-20dBFS -> NÃO cortar)
            # [2.80-3.30] fala3 ("tres.") | [3.30-3.33] gap 30ms (<120ms -> inserir 180ms)
            # [3.33-3.83] fala4
            self._write_tone_and_gaps_wav(
                wav,
                [
                    (0.50, 0.25, 330),
                    (0.90, 0.0, 0),
                    (0.50, 0.25, 440),
                    (0.90, 0.14, 180),  # ~ -20 dBFS -> deve bloquear corte
                    (0.50, 0.25, 392),
                    (0.03, 0.0, 0),
                    (0.50, 0.25, 523),
                ],
            )
            wp = tmp / "palavras.json"
            common.save_json(
                wp,
                {
                    "timing_source": "word_boundary",
                    "text": "Um dois tres. Quatro.",  # pontuação só no roteiro, ausente em word["text"]
                    "words": [
                        {"text": "Um", "start": 0.00, "end": 0.50},
                        {"text": "dois", "start": 1.40, "end": 1.90},
                        {"text": "tres", "start": 2.80, "end": 3.30},
                        {"text": "Quatro", "start": 3.33, "end": 3.83},
                    ],
                },
            )
            proj = tmp / "project.json"
            common.save_json(
                proj,
                {
                    "duration_sec": 3.83,
                    "audio_bed": {"tension_window": [2.75, 3.60]},
                    "scenes": [{"id": "s1", "start": 0.0, "end": 2.0}, {"id": "s2", "start": 2.0, "end": 3.83}],
                    "sfx_events": [{"type": "whoosh", "time": 0.95, "note": "inside_cut"}],
                },
            )

            rep = audio_rhythm.apply_prosody_to_narration(
                wav,
                wp,
                out_wav=tmp / "voz_out.wav",
                out_words_json=tmp / "palavras_out.json",
                project_json_path=proj,
                out_project_json=tmp / "project_out.json",
            )
            self.assertTrue(rep["applied"])
            self.assertEqual(rep["cuts_count"], 1)
            self.assertEqual(rep["inserts_count"], 1)
            self.assertEqual(len(rep["skipped_edits"]), 1)
            self.assertIn("rms_acima_limite", rep["skipped_edits"][0]["reason"])
            self.assertLess(rep["max_splice_jump"], 0.05)  # micro-crossfade sem clique
            # Duração real do WAV bate com duration_before + total_delta
            out_samples, out_sr, out_ch = audio_rhythm.read_pcm16_wav(tmp / "voz_out.wav")
            measured_dur = (len(out_samples) // out_ch) / float(out_sr)
            self.assertAlmostEqual(measured_dur, rep["duration_after_sec"], places=3)
            self.assertAlmostEqual(rep["duration_after_sec"] - rep["duration_before_sec"], rep["total_delta_sec"], places=3)
            # Checa propagação em project_out.json
            p_out = common.load_json(tmp / "project_out.json")
            self.assertEqual(len(p_out["sfx_events"]), 1)
            self.assertIn("clamped_from_sec", p_out["sfx_events"][0])
            self.assertLess(p_out["audio_bed"]["tension_window"][0], 2.75)

    def test_comic_j_cut_preserves_total_duration_floor_and_aligns_whoosh(self) -> None:
        import viral_preset

        scenes = [
            {"id": "s1", "duration_sec": 3.0, "narration": "Dois tokens"},
            {"id": "s2", "duration_sec": 2.5, "narration": "Mais dois"},
            {"id": "s3", "duration_sec": 1.0, "narration": "Fim"},
        ]
        words = [
            {"text": "Dois", "start": 0.1, "end": 1.2},
            {"text": "tokens", "start": 1.3, "end": 2.0},
            {"text": "Mais", "start": 2.35, "end": 3.1},
            {"text": "dois", "start": 3.2, "end": 4.1},
            {"text": "Fim", "start": 4.35, "end": 4.75},  # cena s3 curta (~0.92s) -> J-cut encolhe para manter >=0.8s
        ]
        base = viral_preset.sync_scene_durations_from_words(scenes, words, j_cut_sec=0.0)
        jcut = viral_preset.sync_scene_durations_from_words(scenes, words, j_cut_sec=0.30, min_scene_dur_sec=0.8)
        self.assertAlmostEqual(sum(s["duration_sec"] for s in base), sum(s["duration_sec"] for s in jcut), places=3)
        # Corte 1 atrasa para next_start(2.35) + 0.30 = 2.65
        self.assertAlmostEqual(jcut[0]["duration_sec"], 2.65, places=3)
        # Cena 3 mantém piso >= 0.8s mesmo após ceder J-cut
        self.assertGreaterEqual(jcut[2]["duration_sec"], 0.8 - 1e-3)

        cuts = viral_preset.derive_cut_times_from_storyboard(scenes, words=words, j_cut_sec=0.30)
        sfx = viral_preset.plan_auto_sfx(cut_times=cuts, duration_sec=sum(s["duration_sec"] for s in jcut))
        whooshes = [e for e in sfx if e["type"] == "whoosh"]
        self.assertAlmostEqual(whooshes[0]["time"], 2.65, places=2)

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_comic_ritmo_narracao_real_ffmpeg_qa(self) -> None:
        import audio_rhythm

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            wav = tmp / "voz.wav"
            self._write_tone_and_gaps_wav(wav, [(0.8, 0.15, 330), (0.9, 0.0, 0), (1.0, 0.15, 440), (0.04, 0.0, 0), (1.0, 0.15, 392)])
            wp = tmp / "palavras.json"
            common.save_json(
                wp,
                {
                    "timing_source": "word_boundary",
                    "text": "Primeiro bloco. Segundo bloco continua.",
                    "words": [
                        {"text": "Primeiro", "start": 0.0, "end": 0.4},
                        {"text": "bloco", "start": 0.4, "end": 0.8},
                        {"text": "Segundo", "start": 1.7, "end": 2.2},
                        {"text": "bloco", "start": 2.2, "end": 2.7},
                        {"text": "continua", "start": 2.74, "end": 3.74},
                    ],
                },
            )
            rep = audio_rhythm.apply_prosody_to_narration(wav, wp)
            self.assertTrue(rep["applied"])

            sb = {
                "schema_version": "1.0.0",
                "project_id": "comic_fase2_smoke",
                "style_id": "comic_story_2d",
                "title": "Fase 2 Smoke",
                "width": 360,
                "height": 640,
                "fps": 24,
                "characters": [{"id": "ana", "name": "Ana", "role": "protagonista", "visual_anchor": "swimmer"}],
                "art_direction": {
                    "global_style_prompt": "flat 2D comic",
                    "negative_prompt": "blurry",
                    "palette": {
                        "bg_hex": "#0B4F7A",
                        "bg_secondary_hex": "#072D4A",
                        "accent_hex": "#FF8A1E",
                        "primary_text_hex": "#FFF4DC",
                        "ink_hex": "#141416",
                    },
                },
                "cover": {"line_top": "RITMO", "line_accent": "REAL", "duration_sec": 2.2, "margin_top_px": 90},
                "scenes": [
                    {
                        "id": "s1",
                        "duration_sec": 2.0,
                        "narration": "Primeiro bloco",
                        "characters_in_scene": ["ana"],
                        "prompt_en": "pool",
                        "camera_motion": "hold_breathe",
                    },
                    {
                        "id": "s2",
                        "duration_sec": 2.0,
                        "narration": "Segundo bloco continua",
                        "characters_in_scene": ["ana"],
                        "prompt_en": "lane",
                        "camera_motion": "zoom_in",
                    },
                ],
            }
            sb_path = tmp / "sb.json"
            common.save_json(sb_path, sb)
            out_mp4 = tmp / "comic_ritmo.mp4"
            res = render_comic_reel.render_storyboard(
                sb_path,
                out_mp4,
                audio_path=wav,
                words_path=wp,
                viral_preset="ritmo_narracao",
            )
            self.assertEqual(res["viral_preset"], "ritmo_narracao")
            self.assertEqual(res["j_cut_sec"], 0.3)
            self.assertTrue(res["qa"]["passed"], f"QA falhou: {res['qa']['checks']}")

    def test_prosody_flow_guard_blocks_dialogue_minidrama_podcast(self) -> None:
        import audio_rhythm

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            wav = tmp / "voz.wav"
            self._write_tone_and_gaps_wav(wav, [(0.6, 0.15, 330), (1.0, 0.0, 0), (0.6, 0.15, 440)])
            raw_before = wav.read_bytes()
            wp = tmp / "palavras.json"
            common.save_json(
                wp,
                {
                    "timing_source": "word_boundary",
                    "text": "Espera. Agora.",
                    "words": [
                        {"text": "Espera", "start": 0.0, "end": 0.6},
                        {"text": "Agora", "start": 1.6, "end": 2.2},
                    ],
                },
            )
            for blocked in ("minidrama", "dialogue", "podcast"):
                rep = audio_rhythm.apply_prosody_to_narration(wav, wp, flow=blocked)
                self.assertFalse(rep["applied"])
                self.assertEqual(rep["skipped_reason"], f"blocked_flow:{blocked}")
                self.assertIn("warning", rep)
                self.assertEqual(rep["total_delta_sec"], 0.0)
                self.assertEqual(wav.read_bytes(), raw_before)

    def test_faster_whisper_confidence_gate_missing_low_and_per_word(self) -> None:
        import audio_rhythm

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            wav = tmp / "voz.wav"
            self._write_tone_and_gaps_wav(
                wav,
                [(0.5, 0.15, 330), (0.9, 0.0, 0), (0.5, 0.15, 392), (0.9, 0.0, 0), (0.5, 0.15, 440)],
            )
            raw_before = wav.read_bytes()

            # 1) Sem metadado de confiança -> bloqueado
            wp_missing = tmp / "missing.json"
            common.save_json(
                wp_missing,
                {
                    "timing_source": "faster_whisper",
                    "text": "Um. Dois. Três.",
                    "words": [
                        {"text": "Um", "start": 0.0, "end": 0.5},
                        {"text": "Dois", "start": 1.4, "end": 1.9},
                        {"text": "Três", "start": 2.8, "end": 3.3},
                    ],
                },
            )
            rep_missing = audio_rhythm.apply_prosody_to_narration(wav, wp_missing)
            self.assertFalse(rep_missing["applied"])
            self.assertEqual(rep_missing["skipped_reason"], "missing_whisper_confidence")
            self.assertEqual(wav.read_bytes(), raw_before)

            # 2) Média abaixo de 0.70 -> bloqueado
            wp_low = tmp / "low.json"
            common.save_json(
                wp_low,
                {
                    "timing_source": "faster_whisper",
                    "text": "Um. Dois. Três.",
                    "words": [
                        {"text": "Um", "start": 0.0, "end": 0.5, "probability": 0.55},
                        {"text": "Dois", "start": 1.4, "end": 1.9, "probability": 0.60},
                        {"text": "Três", "start": 2.8, "end": 3.3, "probability": 0.62},
                    ],
                },
            )
            rep_low = audio_rhythm.apply_prosody_to_narration(wav, wp_low)
            self.assertFalse(rep_low["applied"])
            self.assertTrue(rep_low["skipped_reason"].startswith("low_whisper_confidence:"))
            self.assertEqual(wav.read_bytes(), raw_before)

            # 3) Média >= 0.70 com uma fronteira baixa -> pula só a fronteira baixa
            wp_mixed = tmp / "mixed.json"
            common.save_json(
                wp_mixed,
                {
                    "timing_source": "faster_whisper",
                    "text": "Um. Dois. Três.",
                    "words": [
                        {"text": "Um", "start": 0.0, "end": 0.5, "probability": 0.50},
                        {"text": "Dois", "start": 1.4, "end": 1.9, "probability": 0.95},
                        {"text": "Três", "start": 2.8, "end": 3.3, "probability": 0.92},
                    ],
                },
            )
            rep_mixed = audio_rhythm.apply_prosody_to_narration(
                wav,
                wp_mixed,
                out_wav=tmp / "mixed_out.wav",
                out_words_json=tmp / "mixed_out.json",
            )
            self.assertTrue(rep_mixed["applied"])
            self.assertEqual(rep_mixed["cuts_count"], 1)
            self.assertEqual(rep_mixed["edits"][0]["word_index"], 1)
            self.assertTrue(any(s.get("reason") == "low_word_confidence" and s.get("word_index") == 0 for s in rep_mixed["skipped_edits"]))

    def test_cross_stage_preset_consistency_warnings(self) -> None:
        import viral_preset

        # Mismatch retencao_dinamica -> ritmo_narracao sem prosódia
        w1 = viral_preset.check_preset_consistency(
            {"viral_preset": "retencao_dinamica"},
            "ritmo_narracao",
            stage="render_comic_reel",
        )
        self.assertEqual(len(w1), 2)
        self.assertTrue(any("retencao_dinamica" in m and "ritmo_narracao" in m for m in w1))
        self.assertTrue(any("prosódia 3.1" in m for m in w1))

        # ritmo_narracao sem rhythm_prosody.applied
        w2 = viral_preset.check_preset_consistency(
            {"timing_source": "word_boundary"},
            "ritmo_narracao",
            stage="build_audio",
        )
        self.assertEqual(len(w2), 1)
        self.assertIn("build_audio", w2[0])

        # Prosódia aplicada com etapa rodando off
        w3 = viral_preset.check_preset_consistency(
            {"viral_preset": "ritmo_narracao", "rhythm_prosody": {"applied": True}},
            "off",
            stage="render_comic_reel",
        )
        self.assertEqual(len(w3), 2)

        # Alinhado ritmo_narracao + prosódia -> limpo
        self.assertEqual(
            viral_preset.check_preset_consistency(
                {"viral_preset": "ritmo_narracao", "rhythm_prosody": {"applied": True}},
                "ritmo_narracao",
                stage="render_comic_reel",
            ),
            [],
        )

        # Legado off + off -> limpo
        self.assertEqual(
            viral_preset.check_preset_consistency(
                {"timing_source": "word_boundary"},
                "off",
                stage="build_audio",
            ),
            [],
        )


class TestVisualQAGateV30(unittest.TestCase):
    """Testes do Portão de QA Visual anti-erro (Fases A, B, C e D)."""

    def _base_storyboard(self, *, flash_first: bool = False, caption: str = "", line_top: str = "VOCE", line_accent: str = "SABIA?") -> dict:
        return {
            "schema_version": "1.0.0",
            "project_id": "qa_visual_test",
            "style_id": "comic_story_2d",
            "title": "QA Visual Test",
            "width": 360,
            "height": 640,
            "fps": 24,
            "characters": [{"id": "ana", "name": "Ana", "role": "protagonista", "visual_anchor": "swimmer"}],
            "art_direction": {
                "global_style_prompt": "flat 2D comic",
                "negative_prompt": "blurry",
                "palette": {
                    "bg_hex": "#0B4F7A",
                    "bg_secondary_hex": "#072D4A",
                    "accent_hex": "#FF8A1E",
                    "primary_text_hex": "#FFF4DC",
                    "ink_hex": "#141416",
                },
            },
            "cover": {"line_top": line_top, "line_accent": line_accent, "duration_sec": 2.2, "margin_top_px": 90},
            "scenes": [
                {
                    "id": "s1",
                    "duration_sec": 2.2,
                    "narration": "Primeira cena.",
                    "characters_in_scene": ["ana"],
                    "prompt_en": "scene 1",
                    "camera_motion": "zoom_in",
                    "flash_in": flash_first,
                    "comic_caption": caption,
                },
                {
                    "id": "s2",
                    "duration_sec": 2.0,
                    "narration": "Segunda cena.",
                    "characters_in_scene": ["ana"],
                    "prompt_en": "scene 2",
                    "camera_motion": "hold_breathe",
                },
            ],
        }

    def test_storyboard_guard_flash_first_scene(self) -> None:
        import storyboard_guard
        import viral_preset

        sb = self._base_storyboard(flash_first=True)
        cfg = viral_preset.resolve_viral_preset("ritmo_narracao", flow="comic")
        checks, _ = storyboard_guard.check_storyboard(sb, cfg, has_words=True)
        by_name = {c["check"]: c for c in checks}
        self.assertFalse(by_name["no_flash_first_scene"]["passed"])
        self.assertIn("flash_in na cena 1", by_name["no_flash_first_scene"]["detail"])

        # render_storyboard aborta antes do FFmpeg quando force=False
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            sb_path = tmp / "sb.json"
            common.save_json(sb_path, sb)
            with self.assertRaises(ValueError) as ctx:
                render_comic_reel.render_storyboard(sb_path, tmp / "out.mp4", viral_preset="ritmo_narracao")
            self.assertIn("no_flash_first_scene", str(ctx.exception))

    def test_storyboard_guard_comic_caption_with_kinetic(self) -> None:
        import storyboard_guard
        import viral_preset

        sb = self._base_storyboard(caption="EP. 7 — NÃO MORRA!")
        cfg = viral_preset.resolve_viral_preset("ritmo_narracao", flow="comic")
        checks, _ = storyboard_guard.check_storyboard(sb, cfg, has_words=True)
        by_name = {c["check"]: c for c in checks}
        self.assertFalse(by_name["comic_caption_vs_kinetic"]["passed"])
        self.assertIn("s1", by_name["comic_caption_vs_kinetic"]["detail"])

        # Sem palavras.json, karaokê não é queimado -> não dá falso positivo
        checks_no_words, _ = storyboard_guard.check_storyboard(sb, cfg, has_words=False)
        self.assertTrue({c["check"]: c for c in checks_no_words}["comic_caption_vs_kinetic"]["passed"])

    def test_storyboard_guard_ok_without_preset_and_strict_cover(self) -> None:
        import storyboard_guard
        import viral_preset

        sb_legacy = self._base_storyboard(caption="LEGENDA OK SEM PRESET")
        cfg_off = viral_preset.resolve_viral_preset("off", flow="comic")
        checks_off, warns_off = storyboard_guard.check_storyboard(sb_legacy, cfg_off, has_words=True)
        self.assertTrue(all(c["passed"] for c in checks_off))
        self.assertEqual(warns_off, [])

        # Capa vazia (line_top/line_accent): warning sem strict, reprovação com strict
        sb_empty_cover = self._base_storyboard(line_top="  ", line_accent="")
        cfg_viral = viral_preset.resolve_viral_preset("retencao_dinamica", flow="comic")
        checks_w, warns_w = storyboard_guard.check_storyboard(sb_empty_cover, cfg_viral, strict=False)
        self.assertTrue(all(c["passed"] for c in checks_w))
        self.assertEqual(len(warns_w), 1)
        checks_s, _ = storyboard_guard.check_storyboard(sb_empty_cover, cfg_viral, strict=True)
        self.assertFalse({c["check"]: c for c in checks_s}["cover_title_present"]["passed"])

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_render_manifest_captions_burned_and_double_burn_lock(self) -> None:
        import ass_captions
        import qa_check

        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            sb_path = tmp / "sb.json"
            common.save_json(sb_path, self._base_storyboard())
            wav_path = tmp / "audio.wav"
            common.run_cmd(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4.2", "-af", "volume=0.08", "-ar", "48000", "-ac", "2", str(wav_path)],
                check=True,
            )
            words_path = tmp / "palavras.json"
            common.save_json(
                words_path,
                {
                    "timing_source": "word_boundary",
                    "viral_preset": "retencao_dinamica",
                    "words": [
                        {"text": "Primeira", "start": 0.1, "end": 0.8},
                        {"text": "cena", "start": 0.9, "end": 1.6},
                        {"text": "Segunda", "start": 2.3, "end": 3.0},
                        {"text": "cena", "start": 3.1, "end": 3.8},
                    ],
                },
            )

            # 1) Render viral -> manifesto captions_burned: true
            viral_mp4 = tmp / "viral.mp4"
            res_viral = render_comic_reel.render_storyboard(
                sb_path, viral_mp4, audio_path=wav_path, words_path=words_path, viral_preset="retencao_dinamica"
            )
            self.assertTrue(res_viral["captions_burned"])
            manifest = common.read_render_manifest(viral_mp4)
            assert manifest is not None
            self.assertTrue(manifest["captions_burned"])
            self.assertEqual(manifest["caption_style"], "kinetic_karaoke")
            self.assertEqual(manifest["viral_preset"], "retencao_dinamica")

            # 2) QA --expect-no-captions reprova em captions_state_matches
            qa_mismatch = qa_check.run_media_qa(viral_mp4, expect_captions_burned=False, generate_contact_sheet=False)
            by_name = {c["check"]: c for c in qa_mismatch["checks"]}
            self.assertFalse(by_name["captions_state_matches"]["passed"])

            # 3) Tentar queimar ASS sobre o vídeo viral aborta
            ass_file = tmp / "dup.ass"
            ass_file.write_text(ass_captions.build_ass_karaoke([{"text": "Dup", "start": 0.1, "end": 0.8}]), encoding="utf-8")
            with self.assertRaises(RuntimeError) as ctx:
                ass_captions.burn_ass_into_video(viral_mp4, ass_file, tmp / "dup_out.mp4")
            self.assertIn("já tem legenda queimada", str(ctx.exception))

            # 3b) CLI aborta limpo (exit 1, sem Traceback, sem gravar .ass)
            import subprocess

            cli_ass = tmp / "cli_dup.ass"
            proc_dup = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "ass_captions.py"),
                    str(words_path),
                    "--out-ass",
                    str(cli_ass),
                    "--burn-video",
                    str(viral_mp4),
                    "--out-video",
                    str(tmp / "cli_dup_out.mp4"),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_dup.returncode, 1)
            self.assertIn("já tem legenda queimada", proc_dup.stderr)
            self.assertNotIn("Traceback", proc_dup.stderr)
            self.assertFalse(cli_ass.exists())

            # 4) Render off -> captions_burned: false -> queima posterior passa e grava manifesto true
            off_mp4 = tmp / "off.mp4"
            render_comic_reel.render_storyboard(
                sb_path, off_mp4, audio_path=wav_path, words_path=words_path, viral_preset="off"
            )
            off_manifest = common.read_render_manifest(off_mp4)
            assert off_manifest is not None
            self.assertFalse(off_manifest["captions_burned"])
            burned_out = tmp / "off_leg.mp4"
            ass_captions.burn_ass_into_video(off_mp4, ass_file, burned_out)
            self.assertTrue(burned_out.is_file())
            burned_manifest = common.read_render_manifest(burned_out)
            assert burned_manifest is not None
            self.assertTrue(burned_manifest["captions_burned"])

    @unittest.skipUnless(common.find_ffmpeg() and common.find_ffprobe(), "FFmpeg/ffprobe não encontrados")
    def test_first_frame_blank_tv_range_fails_and_content_passes_with_contact_sheet(self) -> None:
        import qa_check

        ffmpeg = common.find_ffmpeg()
        assert ffmpeg is not None
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)

            # Branco e preto em bt709/tv (Y=235 / Y=16) DEVEM reprovar após expansão tv->pc
            for label, color_name in (("white", "white"), ("black", "black")):
                mp4 = tmp / f"{label}_tv.mp4"
                common.run_cmd(
                    [
                        ffmpeg,
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        f"color=c={color_name}:s=360x640:r=24:d=2.2",
                        "-f",
                        "lavfi",
                        "-i",
                        "sine=frequency=440:duration=2.2",
                        "-af",
                        "volume=0.08",
                        "-vf",
                        "format=yuv420p",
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
                        "-c:a",
                        "aac",
                        "-ar",
                        "48000",
                        "-ac",
                        "2",
                        str(mp4),
                    ],
                    check=True,
                )
                rep = qa_check.run_media_qa(mp4, generate_contact_sheet=False)
                by_name = {c["check"]: c for c in rep["checks"]}
                self.assertFalse(by_name["first_frame_not_blank"]["passed"], f"{label}_tv não reprovou: {by_name['first_frame_not_blank']}")
                self.assertFalse(by_name["hook_frame_has_content"]["passed"])
                self.assertFalse(by_name["last_frame_not_blank"]["passed"])
                self.assertFalse(by_name["mid_frames_not_blank"]["passed"])

            # Vídeo com conteúdo (testsrc) passa em todas as checagens de frame e gera folha com frame 0
            good_mp4 = tmp / "good.mp4"
            common.run_cmd(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=size=360x640:rate=24:duration=3.2",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=3.2",
                    "-af",
                    "volume=0.10",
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
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    str(good_mp4),
                ],
                check=True,
            )
            rep_good = qa_check.run_media_qa(good_mp4)
            by_name_good = {c["check"]: c for c in rep_good["checks"]}
            for key in ("first_frame_not_blank", "hook_frame_has_content", "last_frame_not_blank", "mid_frames_not_blank"):
                self.assertTrue(by_name_good[key]["passed"], f"{key} falhou: {by_name_good[key]}")
            self.assertIn("contact_sheet", rep_good)
            self.assertTrue(Path(rep_good["contact_sheet"]).is_file())
            self.assertIn(0.0, rep_good["contact_sheet_timestamps"])


if __name__ == "__main__":
    unittest.main()


