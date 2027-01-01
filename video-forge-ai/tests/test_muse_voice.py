#!/usr/bin/env python3
"""Testes unitários e de integração do adapter de voz Muse (`--engine muse` / `auto`)."""

from __future__ import annotations

import builtins
import contextlib
import io
import json
import ssl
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
import generate_voice  # noqa: E402


def _make_muse_bundle(
    base_dir: Path,
    *,
    script_text: str,
    text_spoken: str,
    audio_bytes: bytes = b"ID3fake-audio-payload",
    voice_id: str = "muse_natural_ptbr_01",
    voice_label: str = "Muse Voz Natural 1",
    source: str = "muse",
    mp3_sha256: str | None = None,
    text_script_hash: str | None = None,
    audio_name: str = "narracao_muse.mp3",
    meta_name: str | None = None,
) -> tuple[Path, Path]:
    audio_path = base_dir / audio_name
    meta_path = base_dir / (meta_name or f"{Path(audio_name).stem}.json")
    audio_path.write_bytes(audio_bytes)
    sidecar = {
        "voice_id": voice_id,
        "voice_label": voice_label,
        "text_spoken": text_spoken,
        "text_script_hash": text_script_hash
        if text_script_hash is not None
        else generate_voice.compute_text_sha256(script_text),
        "generated_at": "2027-01-01T12:00:00Z",
        "mp3_sha256": mp3_sha256 if mp3_sha256 is not None else generate_voice.compute_file_sha256(audio_path),
        "duration_sec": 3.0,
        "source": source,
    }
    meta_path.write_text(json.dumps(sidecar, ensure_ascii=False, indent=2), encoding="utf-8")
    return audio_path, meta_path


class MuseVoiceAdapterTests(unittest.TestCase):
    def test_canonical_script_hash_matches_markdown_and_ignores_extra_whitespace(self) -> None:
        md = "# Título\n\n## Narração\nSistema   gera\n  2,2 kWh   por dia.\n\n## Notas\nignorar isso"
        plain = "Sistema gera 2,2 kWh por dia."
        extracted = generate_voice.canonicalize_script_text(generate_voice.extract_narration_text(md))
        self.assertEqual(extracted, plain)
        self.assertEqual(
            generate_voice.compute_text_sha256(extracted),
            generate_voice.compute_text_sha256(plain),
        )
        self.assertNotEqual(
            generate_voice.compute_text_sha256("Sistema gera 3,5 kWh por dia."),
            generate_voice.compute_text_sha256(plain),
        )

    def test_audio_in_and_engine_muse_conflict_returns_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            script = tmp / "roteiro.txt"
            script.write_text("Teste de conflito.", encoding="utf-8")
            ext = tmp / "ext.wav"
            ext.write_bytes(b"RIFF")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                with mock.patch(
                    "sys.argv",
                    [
                        "generate_voice.py",
                        "--script",
                        str(script),
                        "--out",
                        str(tmp / "out"),
                        "--engine",
                        "muse",
                        "--audio-in",
                        str(ext),
                    ],
                ):
                    rc = generate_voice.main()
            self.assertEqual(rc, 2)
            self.assertIn("--audio-in", stderr.getvalue())
            self.assertIn("--engine muse", stderr.getvalue())

    def test_muse_missing_file_errors_in_muse_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            script = tmp / "roteiro.txt"
            script.write_text("Um texto curto.", encoding="utf-8")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                with mock.patch(
                    "sys.argv",
                    ["generate_voice.py", "--script", str(script), "--out", str(tmp / "out"), "--engine", "muse"],
                ):
                    rc = generate_voice.main()
            self.assertEqual(rc, 1)
            self.assertIn("incompleto", stderr.getvalue().lower())

    def test_auto_missing_muse_uses_edge_with_fallback_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            script = tmp / "roteiro.txt"
            script.write_text("Olá mundo solar.", encoding="utf-8")
            out_dir = tmp / "out"
            fake_words = [
                {"text": "Olá", "start": 0.0, "end": 0.3, "duration": 0.3},
                {"text": "mundo", "start": 0.35, "end": 0.7, "duration": 0.35},
                {"text": "solar", "start": 0.75, "end": 1.1, "duration": 0.35},
            ]

            async def fake_edge(text, mp3_path, **kwargs):
                mp3_path.write_bytes(b"ID3")
                return fake_words

            with mock.patch.object(generate_voice, "synthesize_edge_tts_with_retry", side_effect=fake_edge):
                with mock.patch.object(generate_voice, "convert_to_wav48k", side_effect=lambda src, dst: dst.write_bytes(b"RIFF")):
                    with mock.patch(
                        "sys.argv",
                        ["generate_voice.py", "--script", str(script), "--out", str(out_dir), "--engine", "auto"],
                    ):
                        rc = generate_voice.main()

            self.assertEqual(rc, 0)
            payload = common.load_json(out_dir / "palavras.json")
            self.assertEqual(payload["engine"], "edge")
            self.assertFalse(payload["fallback"])
            self.assertIsNone(payload["fallback_reason"])
            self.assertEqual(payload["timing_source"], "word_boundary")

    def test_auto_muse_missing_edge_ssl_still_falls_back_offline(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            script = tmp / "roteiro.txt"
            script.write_text("Teste offline fallback.", encoding="utf-8")
            out_dir = tmp / "out"

            def fake_espeak(text, out_wav, **kwargs):
                out_wav.write_bytes(b"RIFF")
                return "espeak-ng"

            with mock.patch.object(
                generate_voice,
                "synthesize_edge_tts",
                side_effect=ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED"),
            ):
                with mock.patch.object(generate_voice, "synthesize_piper", side_effect=RuntimeError("piper ausente")):
                    with mock.patch.object(generate_voice, "synthesize_espeak", side_effect=fake_espeak):
                        with mock.patch.object(generate_voice, "convert_to_wav48k", side_effect=lambda src, dst: dst.write_bytes(b"RIFF")):
                            with mock.patch.object(generate_voice, "try_transcribe_words_whisper", return_value=None):
                                with mock.patch.object(generate_voice, "probe_media", return_value={"duration_sec": 1.2}):
                                    with mock.patch(
                                        "sys.argv",
                                        ["generate_voice.py", "--script", str(script), "--out", str(out_dir), "--engine", "auto"],
                                    ):
                                        rc = generate_voice.main()

            self.assertEqual(rc, 0)
            payload = common.load_json(out_dir / "palavras.json")
            self.assertEqual(payload["engine"], "espeak-ng")
            self.assertTrue(payload["fallback"])
            self.assertIn("ssl:", payload["fallback_reason"])

    def test_auto_partial_muse_bundle_errors_without_fallback(self) -> None:
        for only_audio in (True, False):
            with self.subTest(only_audio=only_audio):
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp = Path(tmpdir)
                    script = tmp / "roteiro.txt"
                    script.write_text("Um roteiro válido.", encoding="utf-8")
                    out_dir = tmp / "out"
                    out_dir.mkdir(parents=True, exist_ok=True)
                    if only_audio:
                        (out_dir / "narracao_muse.mp3").write_bytes(b"ID3")
                    else:
                        (out_dir / "narracao_muse.json").write_text("{}", encoding="utf-8")

                    stderr = io.StringIO()
                    with contextlib.redirect_stderr(stderr):
                        with mock.patch.object(generate_voice, "synthesize_edge_tts_with_retry") as edge_mock:
                            with mock.patch(
                                "sys.argv",
                                ["generate_voice.py", "--script", str(script), "--out", str(out_dir), "--engine", "auto"],
                            ):
                                rc = generate_voice.main()
                    self.assertEqual(rc, 1)
                    edge_mock.assert_not_called()
                    self.assertIn("incompleto", stderr.getvalue().lower())

    def test_muse_hash_mismatch_and_script_hash_mismatch_error_in_auto(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            text = "Painel solar gera energia limpa."
            script = tmp / "roteiro.txt"
            script.write_text(text, encoding="utf-8")

            # 1) MP3 SHA-256 divergente
            out_bad_mp3 = tmp / "bad_mp3"
            out_bad_mp3.mkdir()
            _make_muse_bundle(out_bad_mp3, script_text=text, text_spoken=text, mp3_sha256="0" * 64)
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                with mock.patch(
                    "sys.argv",
                    ["generate_voice.py", "--script", str(script), "--out", str(out_bad_mp3), "--engine", "auto"],
                ):
                    rc = generate_voice.main()
            self.assertEqual(rc, 1)
            self.assertIn("SHA-256", stderr.getvalue())

            # 2) Roteiro alterado (text_script_hash divergente)
            out_bad_script = tmp / "bad_script"
            out_bad_script.mkdir()
            _make_muse_bundle(
                out_bad_script,
                script_text="Outro roteiro diferente.",
                text_spoken=text,
            )
            stderr2 = io.StringIO()
            with contextlib.redirect_stderr(stderr2):
                with mock.patch(
                    "sys.argv",
                    ["generate_voice.py", "--script", str(script), "--out", str(out_bad_script), "--engine", "auto"],
                ):
                    rc2 = generate_voice.main()
            self.assertEqual(rc2, 1)
            self.assertIn("text_script_hash", stderr2.getvalue())

    def test_muse_voice_consistency_warns_and_strict_voice_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            text = "Sistema gera energia limpa."
            audio, meta = _make_muse_bundle(tmp, script_text=text, text_spoken=text, voice_id="muse_voz_b")
            cfg = tmp / "project.json"
            cfg.write_text(json.dumps({"voice": {"muse_voice_id": "muse_voz_a"}}), encoding="utf-8")

            expected = generate_voice.resolve_expected_muse_voice(None, str(cfg))
            self.assertEqual(expected, "muse_voz_a")

            _, warnings = generate_voice.validate_muse_sidecar(
                audio,
                meta,
                text,
                expected_voice_id=expected,
                strict_voice=False,
            )
            self.assertEqual(len(warnings), 1)
            self.assertIn("muse_voz_a", warnings[0])
            self.assertIn("muse_voz_b", warnings[0])

            with self.assertRaises(ValueError) as ctx:
                generate_voice.validate_muse_sidecar(
                    audio,
                    meta,
                    text,
                    expected_voice_id=expected,
                    strict_voice=True,
                )
            self.assertIn("muse_voz_a", str(ctx.exception))
            self.assertIn("muse_voz_b", str(ctx.exception))

    def test_muse_duration_wpm_validated_against_text_spoken_not_script(self) -> None:
        # text_spoken tem 6 palavras faladas; em 2.4s = 150 WPM (válido mesmo se roteiro visual tivesse só 3 tokens)
        wpm, spoken_count = generate_voice.validate_muse_duration_wpm(
            "gera dois virgula dois quilowatts hora",
            2.4,
            min_wpm=120.0,
            max_wpm=220.0,
        )
        self.assertEqual(spoken_count, 6)
        self.assertAlmostEqual(wpm, 150.0, places=1)

        with self.assertRaises(ValueError) as slow_ctx:
            generate_voice.validate_muse_duration_wpm("uma duas tres quatro", 5.0, min_wpm=120.0, max_wpm=220.0)
        self.assertIn("WPM", str(slow_ctx.exception))

        with self.assertRaises(ValueError) as fast_ctx:
            generate_voice.validate_muse_duration_wpm(" ".join(["palavra"] * 30), 4.0, min_wpm=120.0, max_wpm=220.0)
        self.assertIn("WPM", str(fast_ctx.exception))

    def test_muse_valid_bundle_without_faster_whisper_errors_in_muse_and_auto(self) -> None:
        real_import = builtins.__import__

        def block_whisper(name, *args, **kwargs):
            if name == "faster_whisper" or name.startswith("faster_whisper."):
                raise ImportError("No module named 'faster_whisper'")
            return real_import(name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            text = "um dois tres quatro cinco seis"
            script = tmp / "roteiro.txt"
            script.write_text(text, encoding="utf-8")
            out_dir = tmp / "out"
            out_dir.mkdir()
            _make_muse_bundle(out_dir, script_text=text, text_spoken=text)

            for engine in ("muse", "auto"):
                with self.subTest(engine=engine):
                    stderr = io.StringIO()
                    with contextlib.redirect_stderr(stderr):
                        with mock.patch("builtins.__import__", side_effect=block_whisper):
                            with mock.patch.object(
                                generate_voice,
                                "convert_to_wav48k",
                                side_effect=lambda src, dst: dst.write_bytes(b"RIFF"),
                            ):
                                with mock.patch.object(
                                    generate_voice,
                                    "probe_media",
                                    return_value={"duration_sec": 2.4},
                                ):
                                    with mock.patch.object(
                                        generate_voice,
                                        "synthesize_edge_tts_with_retry",
                                    ) as edge_mock:
                                        with mock.patch(
                                            "sys.argv",
                                            [
                                                "generate_voice.py",
                                                "--script",
                                                str(script),
                                                "--out",
                                                str(out_dir),
                                                "--engine",
                                                engine,
                                            ],
                                        ):
                                            rc = generate_voice.main()
                    self.assertEqual(rc, 1)
                    edge_mock.assert_not_called()
                    err_out = stderr.getvalue()
                    self.assertIn("faster-whisper", err_out)
                    self.assertIn("av>=11,<13", err_out)

    def test_muse_bad_alignment_confidence_coverage_and_drift_fail_naming_causes(self) -> None:
        spoken = "painel solar gera energia limpa hoje"
        # Baixa confiança + baixa cobertura + drift alto
        bad_words = [
            {"text": "painel", "start": 0.0, "end": 0.4, "duration": 0.4, "probability": 0.50},
            {"text": "solar", "start": 0.4, "end": 0.8, "duration": 0.4, "probability": 0.55},
        ]
        rep = generate_voice.evaluate_whisper_alignment(
            bad_words,
            spoken,
            audio_duration_sec=4.0,
            min_whisper_prob=0.70,
            min_coverage=0.90,
            max_drift_sec=1.5,
        )
        self.assertFalse(rep["passed"])
        joined = " | ".join(rep["failures"]).lower()
        self.assertIn("confiança", joined)
        self.assertIn("cobertura", joined)
        self.assertIn("drift", joined)

    def test_align_whisper_words_to_script_collapses_1_to_n_and_keeps_unequal_m_to_n(self) -> None:
        # Caso 1: 1:N ("2,2" <- "dois vírgula dois") colapsa com start inicial, end final e min(prob)
        whisper_1n = [
            {"text": "Gera", "start": 0.0, "end": 0.3, "duration": 0.3, "probability": 0.96},
            {"text": "dois", "start": 0.3, "end": 0.55, "duration": 0.25, "probability": 0.91},
            {"text": "vírgula", "start": 0.55, "end": 0.85, "duration": 0.3, "probability": 0.78},
            {"text": "dois", "start": 0.85, "end": 1.1, "duration": 0.25, "probability": 0.94},
            {"text": "por", "start": 1.1, "end": 1.3, "duration": 0.2, "probability": 0.97},
            {"text": "dia", "start": 1.3, "end": 1.6, "duration": 0.3, "probability": 0.95},
        ]
        aligned, unmatched = generate_voice.align_whisper_words_to_script(whisper_1n, "Gera 2,2 por dia.")
        self.assertEqual([w["text"] for w in aligned], ["Gera", "2,2", "por", "dia."])
        self.assertEqual(unmatched, [])
        self.assertAlmostEqual(float(aligned[1]["start"]), 0.3, places=3)
        self.assertAlmostEqual(float(aligned[1]["end"]), 1.1, places=3)
        self.assertAlmostEqual(float(aligned[1]["probability"]), 0.78, places=3)

        # Caso 2: equivalência real ("2,2 kWh" ↔ "dois vírgula dois quilowatts hora" E ↔ "2 ,2 kW hora") colapsa sem delta
        whisper_extenso = [
            {"text": "Gera", "start": 0.0, "end": 0.3, "duration": 0.3, "probability": 0.96},
            {"text": "dois", "start": 0.3, "end": 0.5, "duration": 0.2, "probability": 0.92},
            {"text": "vírgula", "start": 0.5, "end": 0.75, "duration": 0.25, "probability": 0.89},
            {"text": "dois", "start": 0.75, "end": 0.95, "duration": 0.2, "probability": 0.93},
            {"text": "quilowatts", "start": 0.95, "end": 1.3, "duration": 0.35, "probability": 0.88},
            {"text": "hora", "start": 1.3, "end": 1.5, "duration": 0.2, "probability": 0.90},
            {"text": "por", "start": 1.5, "end": 1.7, "duration": 0.2, "probability": 0.97},
            {"text": "dia", "start": 1.7, "end": 2.0, "duration": 0.3, "probability": 0.96},
        ]
        aligned_ext, unmatched_ext = generate_voice.align_whisper_words_to_script(whisper_extenso, "Gera 2,2 kWh por dia.")
        self.assertEqual([w["text"] for w in aligned_ext], ["Gera", "2,2", "kWh", "por", "dia."])
        self.assertEqual(unmatched_ext, [])
        self.assertAlmostEqual(float(aligned_ext[1]["start"]), 0.3, places=3)
        self.assertAlmostEqual(float(aligned_ext[1]["end"]), 0.95, places=3)
        self.assertAlmostEqual(float(aligned_ext[1]["probability"]), 0.89, places=3)
        self.assertAlmostEqual(float(aligned_ext[2]["start"]), 0.95, places=3)
        self.assertAlmostEqual(float(aligned_ext[2]["end"]), 1.5, places=3)
        self.assertAlmostEqual(float(aligned_ext[2]["probability"]), 0.88, places=3)

        # Caso 3: divergência M:N realmente incompatível mantém tokens falados sem deslocar "por dia."
        whisper_unmatched = [
            {"text": "Gera", "start": 0.0, "end": 0.3, "duration": 0.3, "probability": 0.96},
            {"text": "foo", "start": 0.3, "end": 0.6, "duration": 0.3, "probability": 0.85},
            {"text": "bar", "start": 0.6, "end": 0.9, "duration": 0.3, "probability": 0.84},
            {"text": "baz", "start": 0.9, "end": 1.2, "duration": 0.3, "probability": 0.86},
            {"text": "por", "start": 1.2, "end": 1.5, "duration": 0.3, "probability": 0.97},
            {"text": "dia", "start": 1.5, "end": 1.8, "duration": 0.3, "probability": 0.96},
        ]
        aligned_unm, unmatched_unm = generate_voice.align_whisper_words_to_script(whisper_unmatched, "Gera alpha beta por dia.")
        self.assertEqual(aligned_unm[-2]["text"], "por")
        self.assertEqual(aligned_unm[-1]["text"], "dia.")
        self.assertAlmostEqual(float(aligned_unm[-2]["start"]), 1.2, places=3)
        self.assertEqual(len(unmatched_unm), 1)
        self.assertEqual(unmatched_unm[0]["kind"], "replace")
        self.assertEqual(unmatched_unm[0]["script_tokens"], ["alpha", "beta"])

    def test_ptbr_number_and_unit_equivalence_sample11_coverage_and_collapse(self) -> None:
        # Cenário exato reportado na amostra 11 com faster-whisper real
        text_spoken = (
            "Um painel de quinhentos e cinquenta watts gera dois vírgula dois quilowatts-hora "
            "por dia, com oitenta e cinco por cento de eficiência e mil e quinhentos reais."
        )
        script_text = "Um painel de 550W gera 2,2 kWh por dia, com 85% de eficiência e 1.500 reais."
        whisper_real = [
            {"text": "Um", "start": 0.0, "end": 0.15, "duration": 0.15, "probability": 0.95},
            {"text": "painel", "start": 0.15, "end": 0.45, "duration": 0.30, "probability": 0.96},
            {"text": "de", "start": 0.45, "end": 0.60, "duration": 0.15, "probability": 0.98},
            {"text": "550", "start": 0.60, "end": 1.10, "duration": 0.50, "probability": 0.92},
            {"text": "watts", "start": 1.10, "end": 1.40, "duration": 0.30, "probability": 0.89},
            {"text": "gera", "start": 1.40, "end": 1.65, "duration": 0.25, "probability": 0.95},
            {"text": "2", "start": 1.65, "end": 1.85, "duration": 0.20, "probability": 0.91},
            {"text": ",2", "start": 1.85, "end": 2.15, "duration": 0.30, "probability": 0.82},
            {"text": "kW", "start": 2.15, "end": 2.45, "duration": 0.30, "probability": 0.84},
            {"text": "hora", "start": 2.45, "end": 2.75, "duration": 0.30, "probability": 0.88},
            {"text": "por", "start": 2.75, "end": 2.95, "duration": 0.20, "probability": 0.97},
            {"text": "dia,", "start": 2.95, "end": 3.25, "duration": 0.30, "probability": 0.96},
            {"text": "com", "start": 3.25, "end": 3.45, "duration": 0.20, "probability": 0.96},
            {"text": "85", "start": 3.45, "end": 3.85, "duration": 0.40, "probability": 0.93},
            {"text": "por", "start": 3.85, "end": 4.00, "duration": 0.15, "probability": 0.94},
            {"text": "cento", "start": 4.00, "end": 4.25, "duration": 0.25, "probability": 0.95},
            {"text": "de", "start": 4.25, "end": 4.40, "duration": 0.15, "probability": 0.97},
            {"text": "eficiência", "start": 4.40, "end": 4.95, "duration": 0.55, "probability": 0.93},
            {"text": "e", "start": 4.95, "end": 5.05, "duration": 0.10, "probability": 0.96},
            {"text": "1.500", "start": 5.05, "end": 5.55, "duration": 0.50, "probability": 0.90},
            {"text": "reais.", "start": 5.55, "end": 5.95, "duration": 0.40, "probability": 0.94},
        ]

        cov_rep = generate_voice.evaluate_whisper_alignment(
            whisper_real,
            text_spoken,
            audio_duration_sec=6.1,
            min_whisper_prob=0.70,
            min_coverage=0.90,
            max_drift_sec=1.5,
        )
        self.assertTrue(cov_rep["passed"], f"Esperava aprovação na amostra 11 normalizada: {cov_rep}")
        self.assertAlmostEqual(cov_rep["coverage"], 1.0, places=4)

        aligned, unmatched = generate_voice.align_whisper_words_to_script(whisper_real, script_text)
        self.assertEqual(unmatched, [])
        self.assertEqual(
            [w["text"] for w in aligned],
            script_text.split(),
        )
        # "2,2" colapsa "2" + ",2" com probabilidade conservadora min(0.91, 0.82) = 0.82
        idx_22 = script_text.split().index("2,2")
        self.assertAlmostEqual(float(aligned[idx_22]["start"]), 1.65, places=3)
        self.assertAlmostEqual(float(aligned[idx_22]["end"]), 2.15, places=3)
        self.assertAlmostEqual(float(aligned[idx_22]["probability"]), 0.82, places=3)
        # "kWh" colapsa "kW" + "hora"
        idx_kwh = script_text.split().index("kWh")
        self.assertAlmostEqual(float(aligned[idx_kwh]["start"]), 2.15, places=3)
        self.assertAlmostEqual(float(aligned[idx_kwh]["end"]), 2.75, places=3)
        # "550W" mescla "550" + "watts"
        idx_550w = script_text.split().index("550W")
        self.assertAlmostEqual(float(aligned[idx_550w]["start"]), 0.60, places=3)
        self.assertAlmostEqual(float(aligned[idx_550w]["end"]), 1.40, places=3)
        # "85%" mescla "85" + "por" + "cento"
        idx_85 = script_text.split().index("85%")
        self.assertAlmostEqual(float(aligned[idx_85]["start"]), 3.45, places=3)
        self.assertAlmostEqual(float(aligned[idx_85]["end"]), 4.25, places=3)

    def test_ptbr_canon_guards_verb_e_article_a_and_decimals(self) -> None:
        # Verbo "é" acentuado não pode fundir "duzentos é um" em "201"
        keys_verb = [c[0] for c in generate_voice._canonicalize_token_stream("duzentos é um exemplo".split())]
        self.assertEqual(keys_verb, ["200", "e", "1", "exemplo"])

        # Artigo "a" não deve colidir com "amperes" fora de contexto numérico
        keys_amp = [c[0] for c in generate_voice._canonicalize_token_stream("10 amperes na placa".split())]
        self.assertEqual(keys_amp, ["10", "a", "na", "placa"])

        # Decimal falado com zero ("dois vírgula zero cinco") e separado por 3 tokens ("2" "," "2")
        keys_dec = [c[0] for c in generate_voice._canonicalize_token_stream("dois vírgula zero cinco".split())]
        self.assertEqual(keys_dec, ["2.05"])
        keys_split3 = [c[0] for c in generate_voice._canonicalize_token_stream(["2", ",", "2"])]
        self.assertEqual(keys_split3, ["2.2"])

    def test_requirements_optional_pins_pyav_and_runtime_error_is_actionable(self) -> None:
        req_text = (REPO_ROOT / "requirements-optional.txt").read_text(encoding="utf-8")
        self.assertIn("faster-whisper>=1.1.0", req_text)
        self.assertIn("av>=11,<13", req_text)

        import types

        class BrokenPyAVModel:
            def __init__(self, *args, **kwargs) -> None:
                pass

            def transcribe(self, *args, **kwargs):
                raise TypeError("open() got an unexpected keyword argument 'metadata_errors'")

        fake_mod = types.SimpleNamespace(WhisperModel=BrokenPyAVModel)
        with tempfile.TemporaryDirectory() as tmpdir:
            wav = Path(tmpdir) / "a.wav"
            wav.write_bytes(b"RIFF")
            with mock.patch.dict(sys.modules, {"faster_whisper": fake_mod}):
                with self.assertRaises(RuntimeError) as ctx:
                    generate_voice.transcribe_words_whisper_strict(wav, model_name="base")
        self.assertIn("av>=11,<13", str(ctx.exception))
        self.assertIn("metadata_errors", str(ctx.exception))

        # Default do engine muse (sem model_name nem WHISPER_MODEL) deve ser "small"
        seen_models: list[str] = []

        class RecordingModel:
            def __init__(self, name, *args, **kwargs) -> None:
                seen_models.append(name)

            def transcribe(self, *args, **kwargs):
                w = types.SimpleNamespace(word="Olá", start=0.0, end=0.4, probability=0.95)
                seg = types.SimpleNamespace(words=[w])
                return [seg], None

        rec_mod = types.SimpleNamespace(WhisperModel=RecordingModel)
        with tempfile.TemporaryDirectory() as tmpdir:
            wav = Path(tmpdir) / "b.wav"
            wav.write_bytes(b"RIFF")
            env_without = {k: v for k, v in __import__("os").environ.items() if k != "WHISPER_MODEL"}
            with mock.patch.dict("os.environ", env_without, clear=True):
                with mock.patch.dict(sys.modules, {"faster_whisper": rec_mod}):
                    words, used_model = generate_voice.transcribe_words_whisper_strict(wav)
        self.assertEqual(used_model, "small")
        self.assertEqual(seen_models, ["small"])
        self.assertEqual(words[0]["text"], "Olá")

    def test_muse_end_to_end_real_ffmpeg_and_manifest_provenance(self) -> None:
        ffmpeg = common.find_ffmpeg()
        if not ffmpeg:
            self.skipTest("FFmpeg ausente neste ambiente.")
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            script_text = "O sistema gera 2,2 por dia."
            spoken_text = "O sistema gera dois vírgula dois por dia"
            script = tmp / "roteiro.md"
            script.write_text(f"## Narração\n{script_text}\n", encoding="utf-8")

            src_audio = tmp / "narracao_muse.wav"
            common.run_cmd(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=3.2", str(src_audio)],
                check=True,
            )
            audio_path, meta_path = _make_muse_bundle(
                tmp,
                script_text=script_text,
                text_spoken=spoken_text,
                audio_bytes=src_audio.read_bytes(),
                audio_name="narracao_muse.wav",
                voice_id="muse_ptbr_natural_1",
            )
            out_dir = tmp / "out"
            fake_whisper = [
                {"text": "O", "start": 0.0, "end": 0.2, "duration": 0.2, "probability": 0.96},
                {"text": "sistema", "start": 0.2, "end": 0.6, "duration": 0.4, "probability": 0.95},
                {"text": "gera", "start": 0.6, "end": 0.9, "duration": 0.3, "probability": 0.94},
                {"text": "dois", "start": 0.9, "end": 1.2, "duration": 0.3, "probability": 0.92},
                {"text": "vírgula", "start": 1.2, "end": 1.6, "duration": 0.4, "probability": 0.88},
                {"text": "dois", "start": 1.6, "end": 1.9, "duration": 0.3, "probability": 0.93},
                {"text": "por", "start": 1.9, "end": 2.3, "duration": 0.4, "probability": 0.96},
                {"text": "dia", "start": 2.3, "end": 3.0, "duration": 0.7, "probability": 0.95},
            ]
            with mock.patch.object(
                generate_voice,
                "transcribe_words_whisper_strict",
                return_value=(fake_whisper, "small"),
            ):
                with mock.patch(
                    "sys.argv",
                    [
                        "generate_voice.py",
                        "--script",
                        str(script),
                        "--out",
                        str(out_dir),
                        "--engine",
                        "auto",
                        "--muse-audio",
                        str(audio_path),
                        "--muse-meta",
                        str(meta_path),
                    ],
                ):
                    rc = generate_voice.main()

            self.assertEqual(rc, 0)
            wav_out = out_dir / "voz.wav"
            self.assertTrue(wav_out.is_file())
            probe = common.probe_media(wav_out)
            self.assertEqual(probe["sample_rate"], 48000)

            words_json = out_dir / "palavras.json"
            payload = common.load_json(words_json)
            self.assertEqual(payload["engine"], "muse")
            self.assertEqual(payload["voice"], "muse_ptbr_natural_1")
            self.assertEqual(payload["timing_source"], "faster_whisper")
            self.assertEqual(payload["whisper_model"], "small")
            self.assertFalse(payload["fallback"])
            self.assertIsNone(payload["fallback_reason"])
            self.assertEqual([w["text"] for w in payload["words"]], ["O", "sistema", "gera", "2,2", "por", "dia."])
            self.assertEqual(payload["alignment_report"]["script_vs_words_delta"], 0)

            # Manifesto ganha voice_engine/voice_id automaticamente quando `words` é informado
            fake_mp4 = tmp / "ep.mp4"
            fake_mp4.write_bytes(b"mp4")
            common.write_render_manifest(
                fake_mp4,
                viral_preset="ritmo_narracao",
                captions_burned=True,
                caption_style="kinetic_karaoke",
                words=str(words_json),
                source="render_build3d",
            )
            manifest = common.read_render_manifest(fake_mp4)
            self.assertIsNotNone(manifest)
            self.assertEqual(manifest["voice_engine"], "muse")
            self.assertEqual(manifest["voice_id"], "muse_ptbr_natural_1")

            # Sem `words`, manifesto não inventa campos de voz
            bare_mp4 = tmp / "bare.mp4"
            bare_mp4.write_bytes(b"mp4")
            common.write_render_manifest(bare_mp4, captions_burned=False, source="assemble_video")
            bare_manifest = common.read_render_manifest(bare_mp4)
            self.assertIsNotNone(bare_manifest)
            self.assertNotIn("voice_engine", bare_manifest)
            self.assertNotIn("voice_id", bare_manifest)


if __name__ == "__main__":
    unittest.main()
