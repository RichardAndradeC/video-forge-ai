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
        for generic in ("base", "panel", "tap", "tree", "character", "house", "box", "cylinder", "pipe"):
            self.assertIn(generic, enum_types)
            self.assertRegex(self.tpl_html, rf"\b{generic}\(spec\)")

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


if __name__ == "__main__":
    unittest.main()
