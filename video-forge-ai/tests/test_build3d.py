#!/usr/bin/env python3
"""Testes stdlib do módulo aditivo build3d (sem Playwright, Pillow ou NumPy)."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build3d_guard  # noqa: E402
import common  # noqa: E402
import render_build3d  # noqa: E402
import viral_preset  # noqa: E402

EXAMPLE_SB_PATH = REPO_ROOT / "templates" / "build3d_exemplo.json"
TEMPLATE_HTML_PATH = REPO_ROOT / "templates" / "scene_build3d_base.html"
VENDOR_THREE_DIR = REPO_ROOT / "assets" / "vendor" / "three"


class TestBuild3DModule(unittest.TestCase):
    def setUp(self) -> None:
        self.sb = common.load_json(EXAMPLE_SB_PATH)
        self.tpl_html = TEMPLATE_HTML_PATH.read_text(encoding="utf-8")

    def test_vendor_three_assets_complete_and_imports_resolve(self) -> None:
        self.assertTrue((VENDOR_THREE_DIR / "LICENSE").is_file())
        self.assertTrue((VENDOR_THREE_DIR / "three.module.js").is_file())
        self.assertTrue((VENDOR_THREE_DIR / "three.core.js").is_file())
        mod_txt = (VENDOR_THREE_DIR / "three.module.js").read_text(encoding="utf-8", errors="replace")
        rel_imports = set(re.findall(r'from\s*["\'](\./[^"\']+)["\']', mod_txt))
        for imp in rel_imports:
            self.assertTrue((VENDOR_THREE_DIR / imp.lstrip("./")).is_file(), f"Import ausente: {imp}")

    def test_example_storyboard_passes_schema_and_guard(self) -> None:
        schema_errs = common.validate_against_schema(self.sb, "build3d_storyboard.schema.json")
        self.assertEqual(schema_errs, [])

        checks, warnings = build3d_guard.check_build3d_storyboard(
            self.sb,
            template_html=self.tpl_html,
            strict=True,
        )
        failed = [c for c in checks if not c["passed"]]
        self.assertEqual(failed, [], f"Checks falharam: {failed}")
        self.assertEqual(warnings, [])

    def test_guard_duration_range_and_allow_short(self) -> None:
        short_sb = copy.deepcopy(self.sb)
        short_sb["beats"] = short_sb["beats"][:2]
        short_sb["beats"][0]["duration_sec"] = 3.0
        short_sb["beats"][1]["duration_sec"] = 3.0

        checks_strict, _ = build3d_guard.check_build3d_storyboard(short_sb, allow_short=False)
        by_name = {c["check"]: c for c in checks_strict}
        self.assertFalse(by_name["duration_in_range"]["passed"])

        checks_short, _ = build3d_guard.check_build3d_storyboard(short_sb, allow_short=True)
        by_name_short = {c["check"]: c for c in checks_short}
        self.assertTrue(by_name_short["duration_in_range"]["passed"])
        self.assertTrue(by_name_short["beat_chain_alternates"]["passed"])

    def test_guard_rejects_invalid_sfx_pop_and_broken_chain_and_collisions(self) -> None:
        bad = copy.deepcopy(self.sb)
        bad["beats"][0]["sfx_cue"] = "pop"  # não existe em build_audio.py
        bad["beats"][1]["kind"] = "problem"
        bad["beats"][2]["kind"] = "problem"  # dois problem seguidos agora devem reprovar
        bad["beats"][1]["label"]["y_ratio"] = 0.78  # colide mesmo com margin_v menor
        bad["beats"][2]["parts_add"][0]["id"] = "casa"  # ID duplicado
        bad["caption_zone"]["margin_v"] = 200  # abaixo de 320px em 9:16
        bad["cta_question"] = "Veja https://cdn.exemplo.com/algo"

        checks, _ = build3d_guard.check_build3d_storyboard(bad)
        by_name = {c["check"]: c["passed"] for c in checks}
        self.assertFalse(by_name["valid_sfx_cues"])
        self.assertFalse(by_name["beat_chain_alternates"])
        self.assertFalse(by_name["label_outside_caption_zone"])
        self.assertFalse(by_name["no_duplicate_part_ids"])
        self.assertFalse(by_name["caption_zone_safe"])
        self.assertFalse(by_name["no_external_urls"])

    def test_guard_rejects_unknown_part_unlabeled_part_and_payoff_without_number(self) -> None:
        bad = copy.deepcopy(self.sb)
        bad["beats"][2]["parts_add"][0]["type"] = "painel_inexistente"
        bad["beats"][4]["label"] = {"text": ""}
        bad["beats"][-1]["narration"] = "Sistema pronto para economia real o ano inteiro."
        bad["beats"][-1]["label"]["metric"] = "SISTEMA PRONTO"

        checks, _ = build3d_guard.check_build3d_storyboard(bad)
        by_name = {c["check"]: c["passed"] for c in checks}
        self.assertFalse(by_name["valid_part_types"])
        self.assertFalse(by_name["every_part_labeled"])
        self.assertFalse(by_name["payoff_has_number"])

    def test_schema_guard_and_template_part_types_are_synced(self) -> None:
        schema = common.load_json(REPO_ROOT / "schemas" / "build3d_storyboard.schema.json")
        enum_types = set(schema["properties"]["beats"]["items"]["properties"]["parts_add"]["items"]["properties"]["type"]["enum"])
        self.assertEqual(enum_types, set(build3d_guard.VALID_PART_TYPES))
        for ptype in sorted(enum_types):
            self.assertRegex(self.tpl_html, rf"\b{re.escape(ptype)}\(spec\)", f"Builder ausente no template: {ptype}")

    def test_skill_uses_same_viral_preset_across_all_three_stages(self) -> None:
        skill_txt = (REPO_ROOT / "skills" / "construtor-3d" / "SKILL.md").read_text(encoding="utf-8")
        presets = re.findall(r"--viral-preset\s+([a-z_]+)", skill_txt)
        self.assertGreaterEqual(len(presets), 3)
        self.assertEqual(set(presets), {"ritmo_narracao"})

    def test_guard_rejects_empty_first_beat(self) -> None:
        bad = copy.deepcopy(self.sb)
        bad["beats"][0]["parts_add"] = []
        checks, _ = build3d_guard.check_build3d_storyboard(bad)
        by_name = {c["check"]: c["passed"] for c in checks}
        self.assertFalse(by_name["no_empty_first_beat"])

    def test_resolve_beat_timeline_and_trigger_word_alignment(self) -> None:
        beats = [
            {
                "id": "b1",
                "kind": "hook",
                "narration": "A chuva cai forte no telhado",
                "duration_sec": 4.0,
                "trigger_word": "telhado",
                "sfx_cue": "sub_hit",
                "sfx_gain_db": -16.0,
            },
            {
                "id": "b2",
                "kind": "solution",
                "narration": "Então a pressão empurra a água",
                "duration_sec": 4.0,
                "trigger_word": "pressao",  # sem acento deve casar com "Pressão!"
                "sfx_cue": "paper_land",
            },
            {
                "id": "b3",
                "kind": "payoff",
                "narration": "Sistema pronto sem desperdício",
                "duration_sec": 3.0,
                "sfx_cue": "none",
            },
        ]
        words = [
            {"text": "A", "start": 0.0, "end": 0.2},
            {"text": "chuva", "start": 0.2, "end": 0.5},
            {"text": "cai", "start": 0.5, "end": 0.8},
            {"text": "forte", "start": 0.8, "end": 1.1},
            {"text": "no", "start": 1.1, "end": 1.3},
            {"text": "Telhado.", "start": 1.35, "end": 1.9},
            {"text": "Então", "start": 2.2, "end": 2.5},
            {"text": "a", "start": 2.5, "end": 2.6},
            {"text": "Pressão!", "start": 2.65, "end": 3.2},
            {"text": "empurra", "start": 3.2, "end": 3.6},
            {"text": "a", "start": 3.6, "end": 3.7},
            {"text": "água", "start": 3.7, "end": 4.1},
            {"text": "Sistema", "start": 4.4, "end": 4.8},
            {"text": "pronto", "start": 4.8, "end": 5.2},
            {"text": "sem", "start": 5.2, "end": 5.5},
            {"text": "desperdício", "start": 5.5, "end": 6.1},
        ]
        tl = render_build3d.resolve_beat_timeline(beats, words=words)
        self.assertEqual(len(tl), 3)
        self.assertEqual(tl[0]["trigger_source"], "trigger_word")
        self.assertAlmostEqual(tl[0]["trigger_time_sec"], 1.35, places=3)
        self.assertEqual(tl[1]["trigger_source"], "trigger_word")
        self.assertAlmostEqual(tl[1]["trigger_time_sec"], 2.65, places=3)

        events = render_build3d.derive_build3d_sfx_events(beats, tl)
        self.assertEqual(len(events), 2)  # b3 tem sfx_cue='none'
        self.assertEqual(events[0]["type"], "sub_hit")
        self.assertAlmostEqual(events[0]["time"], 1.35, places=3)
        self.assertEqual(events[1]["type"], "paper_land")
        self.assertAlmostEqual(events[1]["time"], 2.65, places=3)

    def test_template_html_is_deterministic_offline_and_clean(self) -> None:
        self.assertIn("<!-- VF_BUILD3D_CONFIG -->", self.tpl_html)
        self.assertIn("window.prewarm", self.tpl_html)
        self.assertIn("window.renderAt", self.tpl_html)
        self.assertIn("window.getLabelBounds", self.tpl_html)
        self.assertIn("./vendor/three/three.module.js", self.tpl_html)
        self.assertIn("./fonts/Oswald[wght].ttf", self.tpl_html)
        self.assertNotRegex(self.tpl_html, r"https?://")
        self.assertNotIn("Math.random", self.tpl_html)
        self.assertNotIn("Date.now", self.tpl_html)
        self.assertNotIn("performance.now", self.tpl_html)
        self.assertNotIn("backdrop-filter", self.tpl_html)
        self.assertNotIn("BUILDERS[spec.type] || BUILDERS.box", self.tpl_html)
        self.assertIn("throw new Error(", self.tpl_html)
        self.assertIn("function updateCharacter(", self.tpl_html)

    def test_stage_bundle_and_explicit_js_mime_server(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vf_b3d_stage_") as td:
            stage = Path(td) / ".render_stage"
            injected = render_build3d.inject_build3d_config_html(self.tpl_html, {"storyboard": self.sb, "timeline": []})
            self.assertIn("window.__BUILD3D_CONFIG__", injected)
            self.assertNotIn("<!-- VF_BUILD3D_CONFIG -->", injected)

            info = render_build3d.stage_build3d_bundle(stage, injected)
            self.assertIn("three.module.js", info["vendor_three_files"])
            self.assertIn("three.core.js", info["vendor_three_files"])
            self.assertIn("Oswald[wght].ttf", info["fonts"])
            self.assertIn("Anton-Regular.ttf", info["fonts"])
            self.assertIn("Inter[opsz,wght].ttf", info["fonts"])

            handler = render_build3d.make_mime_handler(stage)
            import http.server

            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/vendor/three/three.module.js", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    ctype = r.headers.get("Content-Type", "")
                    self.assertIn("javascript", ctype.lower())
                    self.assertGreater(len(r.read()), 1000)
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/fonts/Anton-Regular.ttf", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertIn("font/ttf", r.headers.get("Content-Type", "").lower())
                    self.assertGreater(len(r.read()), 1000)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_route_interception_mime_offline_and_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vf_b3d_route_") as td:
            stage = Path(td) / ".render_stage"
            injected = render_build3d.inject_build3d_config_html(self.tpl_html, {"storyboard": self.sb, "timeline": []})
            render_build3d.stage_build3d_bundle(stage, injected)

            r_html = render_build3d.resolve_stage_route_response(stage, f"{render_build3d.STAGE_ORIGIN}/")
            self.assertIsNotNone(r_html)
            assert r_html is not None
            self.assertEqual(r_html[0], 200)
            self.assertIn("text/html", r_html[1])

            r_js = render_build3d.resolve_stage_route_response(
                stage, f"{render_build3d.STAGE_ORIGIN}/vendor/three/three.module.js"
            )
            assert r_js is not None
            self.assertEqual(r_js[0], 200)
            self.assertIn("application/javascript", r_js[1])
            self.assertGreater(len(r_js[2]), 1000)

            r_ttf = render_build3d.resolve_stage_route_response(
                stage, f"{render_build3d.STAGE_ORIGIN}/fonts/Anton-Regular.ttf"
            )
            assert r_ttf is not None
            self.assertEqual(r_ttf[0], 200)
            self.assertEqual(r_ttf[1], "font/ttf")

            r_missing = render_build3d.resolve_stage_route_response(stage, f"{render_build3d.STAGE_ORIGIN}/nao_existe.js")
            assert r_missing is not None
            self.assertEqual(r_missing[0], 404)

            r_trav = render_build3d.resolve_stage_route_response(stage, f"{render_build3d.STAGE_ORIGIN}/../../etc/passwd")
            assert r_trav is not None
            self.assertEqual(r_trav[0], 403)

            # URL externa deve retornar None (aciona route.abort() estrito no Playwright)
            self.assertIsNone(render_build3d.resolve_stage_route_response(stage, "https://cdn.exemplo.com/three.js"))

    def test_resolve_chromium_path_cli_and_env(self) -> None:
        import os
        from unittest import mock

        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(render_build3d.resolve_chromium_path(None))
            self.assertEqual(render_build3d.resolve_chromium_path("/opt/chrome"), "/opt/chrome")

        with mock.patch.dict(os.environ, {"PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH": "/env/pw"}, clear=True):
            self.assertEqual(render_build3d.resolve_chromium_path(None), "/env/pw")
        with mock.patch.dict(
            os.environ,
            {"CHROMIUM_PATH": "/env/ch", "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH": "/env/pw"},
            clear=True,
        ):
            self.assertEqual(render_build3d.resolve_chromium_path(None), "/env/ch")
        with mock.patch.dict(
            os.environ,
            {"VF_CHROMIUM_PATH": "/env/vf", "CHROMIUM_PATH": "/env/ch"},
            clear=True,
        ):
            self.assertEqual(render_build3d.resolve_chromium_path(None), "/env/vf")
            self.assertEqual(render_build3d.resolve_chromium_path("/cli/bin"), "/cli/bin")

    def test_dry_run_and_emit_project_cli(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vf_b3d_dry_") as td:
            out_mp4 = Path(td) / "ep3d.mp4"
            proj_json = Path(td) / "project.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "render_build3d.py"),
                    "--storyboard",
                    str(EXAMPLE_SB_PATH),
                    "--out",
                    str(out_mp4),
                    "--dry-run",
                    "--emit-project",
                    str(proj_json),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}")
            plan_path = out_mp4.with_suffix(".plan.json")
            self.assertTrue(plan_path.is_file())
            self.assertTrue(proj_json.is_file())
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            self.assertTrue(plan["guard_passed"])
            self.assertEqual(plan["flow"], "build3d")
            self.assertEqual(plan["viral_preset"], "ritmo_narracao")
            self.assertEqual(len(plan["timeline"]), 9)
            proj = json.loads(proj_json.read_text(encoding="utf-8"))
            self.assertFalse(proj["audio_bed"]["enabled"])
            self.assertEqual(proj["target_lufs"], -14.0)
            self.assertEqual(len(proj["sfx_events"]), 9)

    def test_build_ffmpeg_command_bt709_and_ass(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vf_b3d_ff_") as td:
            ass = Path(td) / "caps.ass"
            ass.write_text("[Script Info]\n", encoding="utf-8")
            cmd = render_build3d.build_ffmpeg_command(
                "ffmpeg",
                out_path=Path(td) / "out.mp4",
                fps=30,
                duration_sec=12.0,
                audio_path=None,
                ass_path=ass,
                png_pipe=True,
            )
            joined = " ".join(cmd)
            self.assertIn("libx264", joined)
            self.assertIn("yuv420p", joined)
            self.assertIn("bt709", joined)
            self.assertIn("color_range tv", joined)
            self.assertIn("ass=", joined)

    def test_resolve_viral_preset_accepts_build3d_flow(self) -> None:
        cfg = viral_preset.resolve_viral_preset("retencao_dinamica", flow="build3d")
        self.assertEqual(cfg["flow"], "build3d")
        self.assertTrue(cfg["kinetic_captions"])

    def test_generic_template_features_and_ndc_z_guard(self) -> None:
        self.assertIn("THREE.TextureLoader", self.tpl_html)
        self.assertIn("pendingTexturePromises", self.tpl_html)
        self.assertIn("Promise.all(pendingTexturePromises)", self.tpl_html)
        self.assertIn("inFrustumZ = _proj.z >= -1 && _proj.z <= 1", self.tpl_html)
        self.assertIn("anchorInFrame", self.tpl_html)
        self.assertIn("animDelaySec", self.tpl_html)
        # updateBillboards deve rodar depois de updateCamera e antes de renderer.render
        cam_pos = self.tpl_html.index("updateCamera(beatIdx, t);")
        bb_pos = self.tpl_html.index("updateBillboards();", cam_pos)
        rnd_pos = self.tpl_html.index("renderer.render(scene, camera);", bb_pos)
        self.assertTrue(cam_pos < bb_pos < rnd_pos)
        # renderer.compile deve rodar depois do await das texturas
        await_pos = self.tpl_html.index("await Promise.all(pendingTexturePromises);")
        comp_pos = self.tpl_html.index("renderer.compile(scene, camera);", await_pos)
        self.assertLess(await_pos, comp_pos)

    def test_assets_valid_staging_no_collision_and_webp_mime(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vf_b3d_assets_") as td:
            sb_dir = Path(td)
            (sb_dir / "a").mkdir()
            (sb_dir / "b").mkdir()
            (sb_dir / "a" / "sprite.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
            (sb_dir / "b" / "sprite.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x01" * 64)
            (sb_dir / "icon.webp").write_bytes(b"RIFF\x24\x00\x00\x00WEBP" + b"\x02" * 32)
            # Symlink escapando da pasta do storyboard deve reprovar
            outside = Path(td).parent / f"vf_ext_{sb_dir.name}.png"
            outside.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x03" * 16)
            try:
                sym = sb_dir / "escape.png"
                sym.symlink_to(outside)

                good = copy.deepcopy(self.sb)
                good["beats"][1].setdefault("parts_add", []).append(
                    {"id": "img_a", "type": "image_plane", "params": {"asset": "a/sprite.png", "width": 2.0, "billboard": True}}
                )
                good["beats"][2].setdefault("parts_add", []).append(
                    {"id": "img_b", "type": "image_plane", "params": {"asset": "b/sprite.png", "width": 1.8}}
                )
                good["beats"][3].setdefault("parts_add", []).append(
                    {"id": "img_w", "type": "image_plane", "params": {"asset": "icon.webp"}}
                )
                checks, _ = build3d_guard.check_build3d_storyboard(good, storyboard_dir=sb_dir)
                by_name = {c["check"]: c for c in checks}
                self.assertTrue(by_name["assets_valid"]["passed"], by_name["assets_valid"]["detail"])

                staged, url_map, errs, _ = build3d_guard.collect_storyboard_assets(good, storyboard_dir=sb_dir)
                self.assertEqual(errs, [])
                self.assertEqual(len(staged), 3)
                self.assertNotEqual(url_map["a/sprite.png"], url_map["b/sprite.png"])

                stage = sb_dir / ".render_stage"
                injected = render_build3d.inject_build3d_config_html(
                    self.tpl_html, {"storyboard": good, "timeline": [], "assetUrlMap": url_map}
                )
                info = render_build3d.stage_build3d_bundle(stage, injected, assets=staged)
                self.assertEqual(len(info["assets"]), 3)
                r_webp = render_build3d.resolve_stage_route_response(
                    stage, f"{render_build3d.STAGE_ORIGIN}/assets/icon.webp"
                )
                assert r_webp is not None
                self.assertEqual(r_webp[0], 200)
                self.assertEqual(r_webp[1], "image/webp")

                # Rejeita .., data:, URL externa, extensão inválida e symlink fora da pasta
                for bad_ref in ("../fora.png", "data:image/png;base64,AAA", "https://x.com/a.png", "doc.pdf", "escape.png"):
                    bad = copy.deepcopy(self.sb)
                    bad["beats"][1].setdefault("parts_add", []).append({"id": "bad_img", "type": "image_plane", "params": {"asset": bad_ref}})
                    c_bad, _ = build3d_guard.check_build3d_storyboard(bad, storyboard_dir=sb_dir)
                    bn = {c["check"]: c["passed"] for c in c_bad}
                    self.assertFalse(bn["assets_valid"], f"Deveria reprovar asset={bad_ref!r}")

                # Arquivo > 4 MB reprova; > 2 MB avisa
                big = sb_dir / "big.png"
                big.write_bytes(b"\x00" * (2 * 1024 * 1024 + 10))
                warn_sb = copy.deepcopy(self.sb)
                warn_sb["beats"][1].setdefault("parts_add", []).append({"id": "big_ok", "type": "image_plane", "params": {"asset": "big.png"}})
                c_warn, warns = build3d_guard.check_build3d_storyboard(warn_sb, storyboard_dir=sb_dir, strict=False)
                self.assertTrue({c["check"]: c["passed"] for c in c_warn}["assets_valid"])
                self.assertTrue(any("> 2 MB" in w for w in warns))

                huge = sb_dir / "huge.png"
                huge.write_bytes(b"\x00" * (4 * 1024 * 1024 + 10))
                huge_sb = copy.deepcopy(self.sb)
                huge_sb["beats"][1].setdefault("parts_add", []).append({"id": "huge_bad", "type": "image_plane", "params": {"asset": "huge.png"}})
                c_huge, _ = build3d_guard.check_build3d_storyboard(huge_sb, storyboard_dir=sb_dir)
                self.assertFalse({c["check"]: c["passed"] for c in c_huge}["assets_valid"])
            finally:
                if outside.exists():
                    outside.unlink()

    def test_pipe_run_repeat_label_anchor_and_anim_delay_checks(self) -> None:
        good = copy.deepcopy(self.sb)
        good["beats"][1].setdefault("parts_add", []).append(
            {
                "id": "duto_l",
                "type": "pipe_run",
                "params": {"points": [[0, 0, 0], [0, 2, 0], [3, 2, 0]], "radius": 0.14},
            }
        )
        good["beats"][2].setdefault("parts_add", []).append(
            {
                "id": "fileira_caixas",
                "type": "box",
                "anim": "scale_pop",
                "anim_delay_sec": 0.8,
                "params": {"repeat": {"count": 4, "step": [2.0, 0.0, 0.0]}},
            }
        )
        checks, _ = build3d_guard.check_build3d_storyboard(good)
        by_name = {c["check"]: c for c in checks}
        self.assertTrue(by_name["pipe_run_valid"]["passed"], by_name["pipe_run_valid"]["detail"])
        self.assertTrue(by_name["repeat_valid"]["passed"], by_name["repeat_valid"]["detail"])
        self.assertTrue(by_name["label_anchor_valid"]["passed"], by_name["label_anchor_valid"]["detail"])

        # pipe_run com segmento zero ou radius <= 0
        bad_pipe = copy.deepcopy(self.sb)
        bad_pipe["beats"][1].setdefault("parts_add", []).append(
            {"id": "p_zero", "type": "pipe_run", "params": {"points": [[1, 1, 1], [1, 1, 1]], "radius": 0.1}}
        )
        bp = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_pipe)[0]}
        self.assertFalse(bp["pipe_run_valid"])

        bad_rad = copy.deepcopy(self.sb)
        bad_rad["beats"][1].setdefault("parts_add", []).append(
            {"id": "p_rad", "type": "pipe_run", "params": {"points": [[0, 0, 0], [1, 0, 0]], "radius": 0}}
        )
        br = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_rad)[0]}
        self.assertFalse(br["pipe_run_valid"])

        # repeat > 64 e repeat > 1 em singleton dynamicHandles (tank)
        bad_rep = copy.deepcopy(self.sb)
        bad_rep["beats"][1].setdefault("parts_add", []).append(
            {"id": "rep_65", "type": "box", "params": {"repeat": {"count": 65, "step": [1, 0, 0]}}}
        )
        bad_rep["beats"][2].setdefault("parts_add", []).append(
            {"id": "rep_tank", "type": "tank", "params": {"repeat": {"count": 2, "step": [4, 0, 0]}}}
        )
        brep = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_rep)[0]}
        self.assertFalse(brep["repeat_valid"])

        # label_anchor_valid: peça inexistente ou ocultada no mesmo beat
        bad_anc = copy.deepcopy(self.sb)
        bad_anc["beats"][1].setdefault("parts_add", []).append({"id": "temp_part", "type": "box"})
        bad_anc["beats"][1]["parts_hide"] = ["temp_part"]
        bad_anc["beats"][1]["label"]["anchor_part"] = "temp_part"
        banc = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_anc)[0]}
        self.assertFalse(banc["label_anchor_valid"])

        # anim_delay_sec >= beat duration gera aviso (e erro com --strict)
        bad_delay = copy.deepcopy(self.sb)
        bad_delay["beats"][1]["duration_sec"] = 3.0
        bad_delay["beats"][1].setdefault("parts_add", []).append({"id": "late_box", "type": "box", "anim_delay_sec": 3.5})
        cd_soft, d_warns = build3d_guard.check_build3d_storyboard(bad_delay, allow_short=True, strict=False)
        self.assertTrue(d_warns)
        self.assertTrue({c["check"]: c["passed"] for c in cd_soft}["anim_delay_in_beat"])
        cd_strict, _ = build3d_guard.check_build3d_storyboard(bad_delay, allow_short=True, strict=True)
        self.assertFalse({c["check"]: c["passed"] for c in cd_strict}["anim_delay_in_beat"])

        # resolve_preview_timestamp deve esperar anim_delay_sec + anim_duration_sec
        ts = render_build3d.resolve_preview_timestamp(
            {"parts_add": [{"anim": "drop", "anim_delay_sec": 1.2, "anim_duration_sec": 0.6}]},
            {"start_sec": 0.0, "end_sec": 5.0, "trigger_time_sec": 1.0},
        )
        self.assertGreaterEqual(ts, 2.9)
        self.assertLessEqual(ts, 4.9)

    def test_contact_sheet_preview_markdown_and_ffmpeg_montage_fallback(self) -> None:
        import contact_sheet

        with tempfile.TemporaryDirectory(prefix="vf_b3d_prev_") as td:
            d = Path(td)
            md_path = contact_sheet.write_preview_markdown(
                [
                    {
                        "beat": "b1",
                        "kind": "hook",
                        "t_sec": 1.25,
                        "label": "ENERGIA (2,2 kWh)",
                        "parts_added": ["base", "painel"],
                        "anchorInFrame": True,
                        "overlapsCaption": False,
                        "narration": "Veja como montar um sistema simples.",
                    },
                    {
                        "beat": "b2",
                        "kind": "problem",
                        "t_sec": 4.5,
                        "label": "PERDA",
                        "parts_added": ["duto"],
                        "anchorInFrame": False,
                        "overlapsCaption": True,
                        "narration": "Sem conexão correta há desperdício.",
                    },
                ],
                d / "preview.md",
            )
            txt = md_path.read_text(encoding="utf-8")
            self.assertIn("`b1`", txt)
            self.assertIn("ENERGIA (2,2 kWh)", txt)
            self.assertIn("FORA", txt)
            self.assertIn("COLIDE", txt)

            if common.find_ffmpeg():
                imgs = []
                for idx, color in enumerate(("steelblue", "darkorange")):
                    p = d / f"f{idx}.png"
                    subprocess.run(
                        [common.find_ffmpeg(), "-y", "-f", "lavfi", "-i", f"color=c={color}:s=180x320:d=1", "-frames:v", "1", str(p)],
                        check=True,
                        capture_output=True,
                    )
                    imgs.append(p)
                out_png = contact_sheet.build_grid_from_images(
                    imgs,
                    d / "preview_montage.png",
                    cols=2,
                    tile_width=180,
                    captions=["#1 b1 [hook]\nTexto A", "#2 b2 [problem]\nTexto B"],
                )
                self.assertTrue(out_png.is_file())
                self.assertGreater(out_png.stat().st_size, 500)

    def test_item0_unknown_fields_ghost_hide_and_singletons(self) -> None:
        # unknown_fields: aviso sem --strict, erro com --strict nomeando o caminho
        sb_unk = copy.deepcopy(self.sb)
        sb_unk["campo_fantasma"] = 123
        c_soft, warns = build3d_guard.check_build3d_storyboard(sb_unk, strict=False)
        self.assertTrue({c["check"]: c["passed"] for c in c_soft}["unknown_fields"])
        self.assertTrue(any("campo_fantasma" in w for w in warns))
        c_strict, _ = build3d_guard.check_build3d_storyboard(sb_unk, strict=True)
        by_s = {c["check"]: c for c in c_strict}
        self.assertFalse(by_s["unknown_fields"]["passed"])
        self.assertIn("campo_fantasma", by_s["unknown_fields"]["detail"])

        # parts_hide fantasma
        sb_hide = copy.deepcopy(self.sb)
        sb_hide["beats"][1]["parts_hide"] = ["peca_inexistente"]
        bh = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(sb_hide)[0]}
        self.assertFalse(bh["parts_hide_valid"])

        # singleton duplicado (tank com dois IDs diferentes)
        sb_dup = copy.deepcopy(self.sb)
        sb_dup["beats"][1].setdefault("parts_add", []).append({"id": "tank_a", "type": "tank"})
        sb_dup["beats"][2].setdefault("parts_add", []).append({"id": "tank_b", "type": "tank"})
        bdup = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(sb_dup)[0]}
        self.assertFalse(bdup["no_duplicate_singletons"])

        # scene.character.enabled + parts_add character emite aviso
        sb_char = copy.deepcopy(self.sb)
        sb_char.setdefault("scene", {}).setdefault("character", {})["enabled"] = True
        sb_char["beats"][1].setdefault("parts_add", []).append({"id": "ator_extra", "type": "character"})
        _, cw = build3d_guard.check_build3d_storyboard(sb_char, strict=False)
        self.assertTrue(any("character" in w for w in cw))

    def test_item1_temporal_preview_rhythm_and_clip(self) -> None:
        import contact_sheet

        slots_1 = render_build3d.resolve_preview_timestamps(
            self.sb["beats"][0], {"start_sec": 0.0, "end_sec": 6.0, "trigger_time_sec": 1.0}, frames_per_beat=1
        )
        self.assertEqual(len(slots_1), 1)
        self.assertEqual(slots_1[0][0], "settled")

        slots_3 = render_build3d.resolve_preview_timestamps(
            self.sb["beats"][0], {"start_sec": 2.0, "end_sec": 8.0, "trigger_time_sec": 3.0}, frames_per_beat=3
        )
        self.assertEqual([s[0] for s in slots_3], ["start", "mid", "end"])
        self.assertLess(slots_3[0][1], slots_3[1][1])
        self.assertLess(slots_3[1][1], slots_3[2][1])

        # Hook verdadeiramente estático falha em --strict
        static_sb = copy.deepcopy(self.sb)
        static_sb["hook_card"] = {}
        static_sb["scene"]["character"] = {"enabled": False}
        static_sb["beats"][0]["camera"].pop("move", None)
        static_sb["beats"][0].pop("motions", None)
        static_sb["beats"][0].pop("character", None)
        static_sb["beats"][1].pop("character", None)
        for p in static_sb["beats"][0].get("parts_add") or []:
            p["anim"] = "none"
        static_sb["beats"][0]["duration_sec"] = 7.0
        static_sb["beats"][1]["duration_sec"] = 7.0
        static_sb["beats"][1]["parts_add"] = []
        static_sb["beats"][1]["camera"]["pos"] = list(static_sb["beats"][0]["camera"]["pos"])
        static_sb["beats"][1]["camera"]["fov"] = static_sb["beats"][0]["camera"]["fov"]
        static_sb["beats"][1]["camera"].pop("move", None)
        static_sb["beats"][1].pop("motions", None)
        static_sb["beats"][1]["sfx_cue"] = "none"
        cs, _ = build3d_guard.check_build3d_storyboard(static_sb, allow_short=True, strict=True)
        by_n = {c["check"]: c["passed"] for c in cs}
        self.assertFalse(by_n["hook_sem_movimento"])
        self.assertFalse(by_n["beat_sem_evento"])
        self.assertFalse(by_n["camera_parada"])

        # Alternância implícita de kind sem character declarado NÃO conta como evento
        st_rhythm = build3d_guard.compute_rhythm_report(static_sb)
        self.assertIn(static_sb["beats"][1]["id"], st_rhythm["static_beats"])
        self.assertEqual(st_rhythm["beats"][1]["event_count"], 0)
        self.assertTrue(st_rhythm["beats"][1]["gesture"].endswith("(auto)"))

        # Garantir que hook_card + scene.character.enabled + gesto idle sozinhos NÃO passam no gancho
        fake_hook = copy.deepcopy(static_sb)
        fake_hook["hook_card"] = {"line_top": "TÍTULO", "line_accent": "PARADO"}
        fake_hook["scene"]["character"] = {"enabled": True}
        fake_hook["beats"][0]["character"] = {"gesture": "idle"}
        cfh, _ = build3d_guard.check_build3d_storyboard(fake_hook, allow_short=True, strict=True)
        self.assertFalse({c["check"]: c["passed"] for c in cfh}["hook_sem_movimento"])

        # Movimento atrasado (> 2s) no hook também falha
        late_hook = copy.deepcopy(fake_hook)
        late_hook["beats"][0].pop("character", None)
        late_hook["beats"][0]["camera"]["move"] = {"to_pos": [8, 5, 8], "delay_sec": 3.0, "duration_sec": 2.0}
        clh, _ = build3d_guard.check_build3d_storyboard(late_hook, allow_short=True, strict=True)
        self.assertFalse({c["check"]: c["passed"] for c in clh}["hook_sem_movimento"])

        # Storyboard com cobertura baixa (< 30%) falha em cobertura_minima sob --strict
        low_cov = copy.deepcopy(self.sb)
        for b in low_cov["beats"]:
            b.pop("character", None)
            b["camera"].pop("move", None)
        low_rhythm = build3d_guard.compute_rhythm_report(low_cov)
        self.assertLess(low_rhythm["pct_time_with_event"], 30.0)
        self.assertTrue(low_rhythm["below_min_coverage"])
        cl, _ = build3d_guard.check_build3d_storyboard(low_cov, strict=True)
        self.assertFalse({c["check"]: c["passed"] for c in cl}["cobertura_minima"])

        # Garantir ausência da flag removida -vsync em encode_preview_clip
        cs_src = (REPO_ROOT / "scripts" / "contact_sheet.py").read_text(encoding="utf-8")
        self.assertNotIn('"-vsync"', cs_src)

        rhythm = build3d_guard.compute_rhythm_report(self.sb)
        self.assertIn("pct_time_with_event", rhythm)
        self.assertFalse(rhythm["below_min_coverage"])
        self.assertTrue(rhythm["hook_has_motion"])

        with tempfile.TemporaryDirectory(prefix="vf_b3d_rhythm_") as td:
            d = Path(td)
            md_path = contact_sheet.write_preview_markdown(
                [{"beat": "b1", "kind": "hook", "t_sec": 1.0, "label": "OK", "parts_added": [], "narration": "Teste"}],
                d / "preview.md",
                temporal_montage_name="preview_temporal.png",
                clip_name="preview_clip.mp4",
                rhythm=rhythm,
            )
            txt = md_path.read_text(encoding="utf-8")
            self.assertIn("## Ritmo Visual", txt)
            self.assertIn("preview_temporal.png", txt)
            self.assertIn("preview_clip.mp4", txt)

            if common.find_ffmpeg():
                imgs = []
                for idx, color in enumerate(("navy", "teal")):
                    p = d / f"c{idx}.png"
                    subprocess.run(
                        [common.find_ffmpeg(), "-y", "-f", "lavfi", "-i", f"color=c={color}:s=180x320:d=1", "-frames:v", "1", str(p)],
                        check=True,
                        capture_output=True,
                    )
                    imgs.append(p)
                mp4 = contact_sheet.encode_preview_clip(imgs, d / "preview_clip.mp4", fps=12, width=180, height=320)
                self.assertTrue(mp4.is_file())
                self.assertGreater(mp4.stat().st_size, 500)

    def test_item2_camera_move_shake_and_drift_validation(self) -> None:
        good = copy.deepcopy(self.sb)
        good["beats"][1]["camera"]["drift_amp"] = 0.0
        good["beats"][1]["camera"]["move"] = {
            "to_pos": [10, 6, 12],
            "to_look_at": [0, 2, 0],
            "to_fov": 36,
            "duration_sec": 2.0,
            "ease": "back_out",
            "arc_height": 1.5,
        }
        good["beats"][1]["camera"]["shake"] = {"amplitude": 0.3, "duration_sec": 0.35}
        cg = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(good)[0]}
        self.assertTrue(cg["camera_valid"])

        # Shake proibido no beat 0
        bad0 = copy.deepcopy(self.sb)
        bad0["beats"][0]["camera"]["shake"] = {"amplitude": 0.25, "duration_sec": 0.3}
        cb0 = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad0)[0]}
        self.assertFalse(cb0["camera_valid"])

        # to_fov inválido + duração overflow
        bad_mv = copy.deepcopy(self.sb)
        bad_mv["beats"][1]["duration_sec"] = 3.0
        bad_mv["beats"][1]["camera"]["move"] = {"to_pos": [5, 5, 5], "to_fov": 99, "duration_sec": 5.0}
        cbm = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_mv)[0]}
        self.assertFalse(cbm["camera_valid"])

    def test_item3_motions_and_repeat_stagger_validation(self) -> None:
        good = copy.deepcopy(self.sb)
        first_part = good["beats"][0]["parts_add"][0]["id"]
        good["beats"][1]["motions"] = [
            {
                "part_id": first_part,
                "duration_sec": 2.0,
                "loop": "pingpong",
                "ease": "ease_in_out",
                "keyframes": [
                    {"at": 0.0, "pos_offset": [0, 0, 0], "opacity": 1.0},
                    {"at": 1.0, "pos_offset": [0, 1.0, 0], "opacity": 0.5},
                ],
            }
        ]
        good["beats"][2].setdefault("parts_add", []).append(
            {"id": "stagger_row", "type": "box", "anim": "drop", "params": {"repeat": {"count": 3, "step": [1.5, 0, 0], "stagger_sec": 0.25}}}
        )
        cg = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(good)[0]}
        self.assertTrue(cg["motions_valid"])
        self.assertTrue(cg["repeat_valid"])

        # Conflito de mesmo canal no mesmo beat
        bad_conf = copy.deepcopy(self.sb)
        bad_conf["beats"][1]["motions"] = [
            {"part_id": first_part, "duration_sec": 2.0, "keyframes": [{"at": 0, "pos_offset": [0, 0, 0]}, {"at": 1, "pos_offset": [1, 0, 0]}]},
            {"part_id": first_part, "delay_sec": 0.5, "duration_sec": 2.0, "keyframes": [{"at": 0, "pos_offset": [0, 0, 0]}, {"at": 1, "pos_offset": [0, 1, 0]}]},
        ]
        cbc = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_conf)[0]}
        self.assertFalse(cbc["motions_valid"])

        # Conflito motion + parts_hide no mesmo beat
        bad_hide = copy.deepcopy(self.sb)
        bad_hide["beats"][1]["parts_hide"] = [first_part]
        bad_hide["beats"][1]["motions"] = [
            {"part_id": first_part, "duration_sec": 1.5, "keyframes": [{"at": 0, "opacity": 1}, {"at": 1, "opacity": 0}]}
        ]
        cbh = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_hide)[0]}
        self.assertFalse(cbh["motions_valid"])

        # Aviso ao rotacionar billboard
        warn_bb = copy.deepcopy(self.sb)
        warn_bb["beats"][1].setdefault("parts_add", []).append(
            {"id": "bb_img", "type": "image_plane", "params": {"asset": "x.png", "billboard": True}}
        )
        warn_bb["beats"][1]["motions"] = [
            {"part_id": "bb_img", "duration_sec": 1.0, "keyframes": [{"at": 0, "rot_y_deg": 0}, {"at": 1, "rot_y_deg": 90}]}
        ]
        _, bb_warns = build3d_guard.check_build3d_storyboard(warn_bb, strict=False)
        self.assertTrue(any("billboard" in w for w in bb_warns))

    def test_item4_character_actor_validation(self) -> None:
        good = copy.deepcopy(self.sb)
        first_part = good["beats"][0]["parts_add"][0]["id"]
        good["scene"].setdefault("character", {})["scale"] = 1.1
        good["beats"][1]["character"] = {
            "gesture": "inspect",
            "target_part": first_part,
            "pos": [-2.0, 0.0, 3.0],
            "rot_y": 0.4,
            "move_duration_sec": 1.5,
            "at": "trigger",
        }
        cg = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(good)[0]}
        self.assertTrue(cg["character_valid"])

        bad = copy.deepcopy(self.sb)
        bad["beats"][1]["character"] = {"gesture": "danca_maluca", "target_part": "peca_futura", "move_duration_sec": 99}
        cb = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad)[0]}
        self.assertFalse(cb["character_valid"])

    def test_item5_pipe_flow_and_particles_budget(self) -> None:
        good = copy.deepcopy(self.sb)
        b2_id = good["beats"][2]["id"]
        good["beats"][1].setdefault("parts_add", []).append(
            {
                "id": "cano_fluxo",
                "type": "pipe_run",
                "params": {
                    "points": [[0, 0, 0], [0, 2, 0], [2, 2, 0]],
                    "radius": 0.14,
                    "flow": {"enabled_from_beat": b2_id, "speed": 1.5, "direction": 1, "color": "#38BDF8"},
                },
            }
        )
        good["beats"][2].setdefault("parts_add", []).append(
            {"id": "vapor", "type": "particles", "params": {"rate": 15, "life_sec": 2.0, "velocity": [0, 2, 0]}}
        )
        cg = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(good)[0]}
        self.assertTrue(cg["flow_valid"])
        self.assertTrue(cg["particles_valid"])

        # enabled_from_beat anterior ao nascimento do cano
        bad_flow = copy.deepcopy(self.sb)
        bad_flow["beats"][2].setdefault("parts_add", []).append(
            {
                "id": "cano_cedo",
                "type": "pipe_run",
                "params": {
                    "points": [[0, 0, 0], [1, 0, 0]],
                    "radius": 0.1,
                    "flow": {"enabled_from_beat": bad_flow["beats"][0]["id"], "direction": 2},
                },
            }
        )
        cbf = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_flow)[0]}
        self.assertFalse(cbf["flow_valid"])

        # Orçamento global > 800 partículas
        bad_pt = copy.deepcopy(self.sb)
        bad_pt["beats"][1].setdefault("parts_add", []).append(
            {"id": "p1", "type": "particles", "params": {"rate": 250, "life_sec": 2.0}}
        )
        bad_pt["beats"][2].setdefault("parts_add", []).append(
            {"id": "p2", "type": "particles", "params": {"rate": 250, "life_sec": 2.0}}
        )
        cbp = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_pt)[0]}
        self.assertFalse(cbp["particles_valid"])

    def test_item6_highlight_and_counter_validation(self) -> None:
        good = copy.deepcopy(self.sb)
        first_part = good["beats"][0]["parts_add"][0]["id"]
        good["beats"][1].setdefault("effects", {})["highlight_part"] = first_part
        good["beats"][1]["effects"]["highlight_style"] = "ring"
        good["beats"][1]["label"]["enter"] = "stamp"
        good["beats"][1]["label"]["count_from"] = 0
        good["beats"][1]["label"]["count_to"] = 1250.5
        good["beats"][1]["label"]["count_decimals"] = 1
        good["beats"][1]["label"]["count_prefix"] = "R$ "
        cg = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(good)[0]}
        self.assertTrue(cg["highlight_valid"])

        bad = copy.deepcopy(self.sb)
        bad["beats"][1].setdefault("effects", {})["highlight_part"] = "nao_existe"
        bad["beats"][1]["effects"]["highlight_style"] = "strobe"
        cb = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad)[0]}
        self.assertFalse(cb["highlight_valid"])

    def test_item7_unified_sfx_clock_and_transitions(self) -> None:
        # sfx_events[] com part:<id> respeitando anim_delay_sec
        beats = [
            {
                "id": "b0",
                "duration_sec": 3.0,
                "sfx_cue": "whoosh",
                "parts_add": [{"id": "base", "type": "base"}],
            },
            {
                "id": "b1",
                "duration_sec": 4.0,
                "parts_add": [{"id": "bloco", "type": "box", "anim_delay_sec": 0.7}],
                "sfx_events": [
                    {"cue": "click", "at": "part:bloco", "offset_sec": 0.1, "gain_db": -16},
                    {"cue": "sub_hit", "at": "beat_start"},
                ],
            },
        ]
        tl = [
            {"id": "b0", "start_sec": 0.0, "end_sec": 3.0, "duration_sec": 3.0, "trigger_time_sec": 0.5, "trigger_source": "test"},
            {"id": "b1", "start_sec": 3.0, "end_sec": 7.0, "duration_sec": 4.0, "trigger_time_sec": 4.0, "trigger_source": "test"},
        ]
        evs = render_build3d.derive_build3d_sfx_events(beats, tl)
        self.assertEqual(len(evs), 3)
        self.assertAlmostEqual(evs[0]["time"], 0.5, places=3)  # legado b0
        self.assertAlmostEqual(evs[1]["time"], 3.0, places=3)  # beat_start b1
        self.assertAlmostEqual(evs[2]["time"], 4.8, places=3)  # 4.0 + 0.7 + 0.1

        # Rejeita "pop" no guard e no derive
        bad_sfx = copy.deepcopy(self.sb)
        bad_sfx["beats"][1]["sfx_events"] = [{"cue": "pop", "at": "trigger"}]
        cbs = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_sfx)[0]}
        self.assertFalse(cbs["sfx_events_valid"])
        with self.assertRaises(ValueError):
            render_build3d.derive_build3d_sfx_events([{"id": "x", "sfx_events": [{"cue": "pop", "at": "trigger"}]}], [tl[0]])

        # dip proibido no beat 0, permitido nos demais
        good_tr = copy.deepcopy(self.sb)
        good_tr["beats"][1]["transition"] = {"type": "dip", "duration_sec": 0.35}
        cgt = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(good_tr)[0]}
        self.assertTrue(cgt["transition_valid"])

        bad_tr = copy.deepcopy(self.sb)
        bad_tr["beats"][0]["transition"] = {"type": "dip", "duration_sec": 0.35}
        cbt = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(bad_tr)[0]}
        self.assertFalse(cbt["transition_valid"])

    def test_item8_sprite_sheet_dimensions_validation(self) -> None:
        import struct

        def _fake_png(w: int, h: int) -> bytes:
            return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x06\x00\x00\x00"

        with tempfile.TemporaryDirectory(prefix="vf_b3d_sprite_") as td:
            d = Path(td)
            p_ok = d / "sheet_ok.png"
            p_ok.write_bytes(_fake_png(512, 256))
            self.assertEqual(build3d_guard.read_image_dimensions(p_ok), (512, 256))

            good = copy.deepcopy(self.sb)
            good["beats"][1].setdefault("parts_add", []).append(
                {
                    "id": "anim_sprite",
                    "type": "image_plane",
                    "params": {"asset": "sheet_ok.png", "frames": {"cols": 4, "rows": 2, "count": 8, "fps": 10, "loop": True}},
                }
            )
            cg = {c["check"]: c["passed"] for c in build3d_guard.check_build3d_storyboard(good, storyboard_dir=d)[0]}
            self.assertTrue(cg["assets_valid"])

            # Não divisível: 510 não divide por 4
            p_bad = d / "sheet_bad.png"
            p_bad.write_bytes(_fake_png(510, 256))
            bad = copy.deepcopy(self.sb)
            bad["beats"][1].setdefault("parts_add", []).append(
                {
                    "id": "anim_bad",
                    "type": "image_plane",
                    "params": {"asset": "sheet_bad.png", "frames": {"cols": 4, "rows": 2}},
                }
            )
            checks_bad, _ = build3d_guard.check_build3d_storyboard(bad, storyboard_dir=d)
            asset_chk = {c["check"]: c for c in checks_bad}["assets_valid"]
            self.assertFalse(asset_chk["passed"])
            self.assertIn("510x256", asset_chk["detail"])
            self.assertIn("4x2", asset_chk["detail"])

    def test_template_contains_motion_runtime_markers(self) -> None:
        markers = [
            "particles(spec)",
            "evalEase(",
            "staggerChildren",
            "leftLeg",
            "rightLeg",
            "flowEntries",
            "particleEmitters",
            "updateHighlight(",
            "updateSprites(",
            "updateMotions(",
            "dip-overlay",
            "PAL.label_bg_hex",
            "PAL.label_text_hex",
            "ClampToEdgeWrapping",
            "formatPtBrNumber",
            "window.setRenderScale = setRenderScale",
            "opacity: hasFlow ? 0.32 : 1.0",
            "toneMapped: false",
            "inst.renderOrder = 2",
        ]
        for mk in markers:
            self.assertIn(mk, self.tpl_html, f"Marcador ausente em scene_build3d_base.html: {mk}")


if __name__ == "__main__":
    unittest.main()
