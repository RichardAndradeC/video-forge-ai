/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { Check, Copy, Film, FolderGit2, Layers, Lock, ShieldCheck, Terminal } from 'lucide-react';
import { useState } from 'react';

const MODULES = [
  {
    code: 'A',
    title: 'Ingestor Multiplataforma',
    desc: 'YouTube, Instagram, TikTok (detecta carrossel /photo/), Facebook, Vimeo/X/Twitch, URL direta e fallback local com cookies opt-in.',
    files: 'fetch_reference.py · analyze_reference.py',
  },
  {
    code: 'B',
    title: 'Fábrica Viral Original',
    desc: 'Template documental completo, catálogo de 7 estilos/paletas (incl. comic_story_2d), busca NASA/Wikimedia, B-roll opcional e recorte local.',
    files: 'fetch_media.py · fetch_broll.py · remove_bg.py · render_map_short.py',
  },
  {
    code: 'C',
    title: 'Minidramas, Comic 2D e Podcast',
    desc: 'Scene Chaining, histórias ilustradas em 2ª pessoa (capa bold, prompts consistentes e animação 2.5D sem API paga), cortes de podcast e legendas .ass.',
    files: 'extract_last_frame.py · render_comic_reel.py · podcast_cutter.py · ass_captions.py',
  },
  {
    code: 'D',
    title: 'Dual-Format e YouTube Longo',
    desc: 'Concatenação BT.709 / 48 kHz com capítulos, cortes 9:16 sem barras pretas e roteirização longa PT-BR (3 títulos, thumb e abertura de 30s).',
    files: 'assemble_video.py · youtube_longo_exemplo.json',
  },
  {
    code: 'E',
    title: 'Redes Sociais e Métricas',
    desc: 'Fila local (America/Bahia) + ICS/CSV no dia 1, adaptadores oficiais opt-in (YT/TikTok/IG) e atualização de analytics/learnings.md.',
    files: 'social_queue.py · publish_adapters.py · analytics_loop.py',
  },
  {
    code: 'F',
    title: 'Setup, Modo --auto e QA Visual',
    desc: 'Orquestrador (--auto), roteador por tipo de vídeo, auditoria BT.709/LUFS, folha de quadros PNG, waveform/SFX e suíte de testes automatizados.',
    files: 'run_pipeline.py · qa_check.py · contact_sheet.py · waveform_plot.py',
  },
];

const PUSH_COMMANDS = `cd video-forge-ai
git init -b main
git add .
git commit -m "feat: release video-forge-ai v2.1.0"

# Opção 1 — GitHub CLI (repositório privado):
gh repo create video-forge-ai --private --source=. --remote=origin --push

# Opção 2 — Remoto manual:
# git remote add origin https://github.com/SEU_USUARIO/video-forge-ai.git
# git push -u origin main`;

export default function App() {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(PUSH_COMMANDS);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <main className="min-h-screen bg-[#F4F0E8] text-[#29292B] antialiased">
      <div className="mx-auto max-w-5xl px-6 py-12 md:py-16">
        <header className="border-b-2 border-[#29292B] pb-8">
          <div className="flex flex-wrap items-center gap-3 text-xs font-mono uppercase tracking-[0.18em] text-[#29292B]/70">
            <span className="inline-flex items-center gap-1.5 border border-[#29292B] bg-[#E5D64B] px-2.5 py-1 font-bold text-[#29292B]">
              <Lock className="h-3.5 w-3.5" /> Privado · MIT
            </span>
            <span className="inline-flex items-center gap-1.5">
              <FolderGit2 className="h-3.5 w-3.5" /> /video-forge-ai
            </span>
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="h-3.5 w-3.5" /> Núcleo 100% grátis
            </span>
          </div>
          <h1 className="mt-5 font-serif text-4xl font-bold tracking-tight md:text-5xl">
            video-forge-ai
          </h1>
          <p className="mt-3 max-w-2xl text-base leading-relaxed text-[#29292B]/80">
            Repositório modular pronto para publicação no GitHub, consolidando o pipeline documental
            do Canal de Suez, arquitetura <em>clean-room</em> compatível com plugins Claude Code /
            Codex e Gemini/Antigravity, 13 skills, 24 scripts Python, 10 schemas JSON, catálogo de 7 estilos (incl. Comic 2D), guias e testes automatizados.
          </p>
        </header>

        <section className="mt-10 grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {MODULES.map((mod) => (
            <article
              key={mod.code}
              className="flex flex-col justify-between border-2 border-[#29292B] bg-[#EAE5D8] p-5 shadow-[5px_5px_0_#29292B]"
            >
              <div>
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold uppercase tracking-widest text-[#C94850]">
                    Módulo {mod.code}
                  </span>
                  {mod.code === 'B' ? (
                    <Film className="h-4 w-4 text-[#29292B]" />
                  ) : (
                    <Layers className="h-4 w-4 text-[#29292B]" />
                  )}
                </div>
                <h2 className="mt-2 text-lg font-bold leading-snug">{mod.title}</h2>
                <p className="mt-2 text-sm leading-relaxed text-[#29292B]/80">{mod.desc}</p>
              </div>
              <p className="mt-4 border-t border-[#29292B]/25 pt-3 font-mono text-[11px] text-[#29292B]/70">
                {mod.files}
              </p>
            </article>
          ))}
        </section>

        <section className="mt-10 border-2 border-[#29292B] bg-[#29292B] p-6 text-[#F4F0E8]">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-2 font-mono text-xs uppercase tracking-widest text-[#E5D64B]">
              <Terminal className="h-4 w-4" /> Subir para o GitHub (repositório privado)
            </div>
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex items-center gap-1.5 border border-[#F4F0E8]/40 px-3 py-1 font-mono text-xs transition hover:bg-[#E5D64B] hover:text-[#29292B]"
            >
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? 'Copiado' : 'Copiar'}
            </button>
          </div>
          <pre className="mt-4 overflow-x-auto font-mono text-xs leading-relaxed text-[#F4F0E8]/90">
            {PUSH_COMMANDS}
          </pre>
        </section>
      </div>
    </main>
  );
}
