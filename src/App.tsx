/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  Check,
  CheckCircle2,
  Copy,
  Film,
  FolderGit2,
  Layers,
  ShieldCheck,
  Sparkles,
  Terminal,
  Type,
  Volume2,
} from 'lucide-react';
import { useState } from 'react';

const STATS = [
  { value: '29', label: 'Scripts Python' },
  { value: '13', label: 'Skills (SKILL.md)' },
  { value: '7', label: 'Estilos · 11 Schemas' },
  { value: '92', label: 'Testes (16 FFmpeg reais)' },
];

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
    desc: 'Template documental completo, catálogo de 7 estilos, render --png lossless com marcador <!-- VF_CONFIG -->, NASA/Wikimedia automáticos (Smithsonian/IA só em guia manual) e recorte local.',
    files: 'fetch_media.py · fetch_broll.py · remove_bg.py · render_map_short.py',
  },
  {
    code: 'C',
    title: 'Minidramas, Comic 2D e Podcast',
    desc: 'Orquestrador de minidrama (prompts → ingestão → lip-sync local opcional → montagem BT.709/tv), cena encadeada sem fade, capa Bangers/Anton, animação 2.5D sem -shortest e karaokê .ass de 2 linhas.',
    files: 'minidrama_pipeline.py · extract_last_frame.py · build_comic_cover.py · render_comic_reel.py · podcast_cutter.py · ass_captions.py',
  },
  {
    code: 'D',
    title: 'Dual-Format e YouTube Longo',
    desc: 'Concatenação BT.709 / tv / 48 kHz com apad + -t, reframe estático via --focus-x (sem barras/distorção), capítulos e roteirização longa PT-BR.',
    files: 'assemble_video.py · youtube_longo_exemplo.json',
  },
  {
    code: 'E',
    title: 'Redes Sociais e Métricas',
    desc: 'Fila local (America/Bahia) com escape RFC 5545 e ZoneInfo/tzdata, adaptadores completos (YT OAuth refresh + thumb, TikTok chunks 5–64 MB + polling, IG poll + media_publish) e analytics/learnings.md.',
    files: 'social_queue.py · publish_adapters.py · analytics_loop.py',
  },
  {
    code: 'F',
    title: 'Setup, Loudnorm 2x e QA Global',
    desc: 'Auto-load de .env, loudnorm 2 passadas em áudio curto (pad antes / corte depois), Portão 5 bloqueando exit code 1 (--force p/ rascunho) e smoke tests reais com FFmpeg.',
    files: 'common.py · run_pipeline.py · qa_check.py · contact_sheet.py · waveform_plot.py',
  },
];

type ChangeVersion = 'all' | 'v3.0' | 'v2.9' | 'v2.8' | 'v2.7' | 'v2.6' | 'v2.5' | 'v2.4' | 'v2.3' | 'v2.2' | 'v2.1';

const RECENT_CHANGES: Array<{
  version: Exclude<ChangeVersion, 'all'>;
  scope: string;
  summary: string;
}> = [
  {
    version: 'v3.0',
    scope: 'storyboard_guard.py · qa_check.py · contact_sheet.py',
    summary: 'Portão de QA Visual anti-erro (Fases A & C): barra flash_in na cena 1, colisão comic_caption × legenda cinética e capa vazia (--strict) antes do FFmpeg; analisa luminância tv→pc em t=0, 0,5s, 25/50/75% e fim e gera <video>.folha.png com frame 0.',
  },
  {
    version: 'v3.0',
    scope: 'common.py · ass_captions.py · minidrama_pipeline.py · AGENTS.md',
    summary: 'Manifesto <video>.render.json e trava de legenda dupla (Fases B & D): render_comic_reel, minidrama_pipeline e ass_captions gravam captions_burned, assemble_video propaga, burn_ass_into_video bloqueia re-queima sem --force, --strict nos fluxos e regras em AGENTS.md.',
  },
  {
    version: 'v2.9',
    scope: 'audio_rhythm.py · generate_voice.py',
    summary: 'Prosódia Fase 2 (100% stdlib, opt-in via --tighten-pauses / --viral-preset ritmo_narracao): guarda de fluxo (bloqueia minidrama/dialogue/podcast), trava timing_source + confiança mínima faster_whisper (>=0,70 na média e nas fronteiras), detecção de fim de frase via roteiro, silêncios >700 ms → 450 ms (margem 50 ms, RMS <-40 dBFS, crossfade 12 ms), inserção rara <120 ms e shift_timeline() com clamp de SFX.',
  },
  {
    version: 'v2.9',
    scope: 'viral_preset.py · generate_voice.py · render_comic_reel.py · build_audio.py',
    summary: 'Novo preset opt-in ritmo_narracao, flag --j-cut-sec (0,25–0,40 s, só comic) e checagem cruzada de consistência de preset via palavras.json (aviso em stderr quando o preset diverge entre geração de voz, mix e render).',
  },
  {
    version: 'v2.8',
    scope: 'viral_preset.py · retencao_dinamica',
    summary: 'Preset opt-in --viral-preset retencao_dinamica (padrão off idêntico ao legado) com lista editável de power words PT-BR e regras de SFX por fluxo.',
  },
  {
    version: 'v2.8',
    scope: 'ass_captions.py',
    summary: 'Legenda cinética (pop 92%→103%→100% + \\kf, 2 linhas, margin_v=380), paleta branco/#FFE135 e até 1 power word (#FF6B6B) por bloco (CAIXA ALTA, número \\d ou lista PT).',
  },
  {
    version: 'v2.8',
    scope: 'build_audio.py · podcast_cutter.py',
    summary: 'SFX automático nos cortes reais (sincronizado via palavras.json em comic/minidrama, start/end no doc e fallback por pausas >=0,55 s limitado a 1 a cada >=6 s), origem auto/manual, tension_window em audio_bed e room tone rosa -50 dBFS só sem cama.',
  },
  {
    version: 'v2.8',
    scope: 'render_comic_reel.py · minidrama_pipeline.py',
    summary: 'Capa comic como overlay sobre cena 1 já em movimento (punch 0,8 s → saída 2,2 s, narração em 0,1 s e --cover-out), punch-in 1.00→1.06 (zoompan d=1) em minidrama/doc e SFX apenas em troca de location_id.',
  },
  {
    version: 'v2.7',
    scope: 'minidrama_pipeline.py',
    summary: 'Módulo aditivo (export/ingest/lipsync/assemble), alinhamento por --words/--srt, preset padrão veryfast, legenda ASS fatiada por cena + -c:v copy no mux final, workers paralelos (até 4), skip de loudnorm (±0,5 LUFS), --width/--height no assemble e cache em cache_clips/.',
  },
  {
    version: 'v2.7',
    scope: 'minidrama_manifest.schema.json',
    summary: 'Novo schema de manifesto persistente (status, SHA-256 incremental, frame de continuidade e status de lip-sync) + 9 testes dedicados.',
  },
  {
    version: 'v2.6',
    scope: 'generate_voice.py',
    summary: 'Proxy HTTP(S), patch escopado de SSL_CTX, retry exponencial (--retries/--retry-delay) em timeouts transitórios, --engine auto|edge|piper|espeak, --audio-in e limpeza de voz.mp3 vazio.',
  },
  {
    version: 'v2.6',
    scope: 'build_audio.py',
    summary: 'Corrigido mismatch de 1 sample entre build_music_bed() e apply_ducking() (8,261s / 9,357s / 16,618s) com round, target_samples e pad/truncate.',
  },
  {
    version: 'v2.6',
    scope: 'common.py · test_pipeline.py',
    summary: 'Storyboard do smoke test comic alinhado ao schema e fallback recursivo (required/minItems/enum/tipos) sem jsonschema.',
  },
  {
    version: 'v2.5',
    scope: 'publish_adapters.py',
    summary: 'Fluxos completos: YouTube (refresh OAuth, thumbnail, categoryId e publishAt com fuso), TikTok (PUT chunks 5–64 MB + polling) e Instagram (poll status_code + media_publish).',
  },
  {
    version: 'v2.5',
    scope: 'ass_captions.py',
    summary: 'Quebra equilibrada em até 2 linhas via \\N (WrapStyle: 2) preservando \\k e \\kf entre linhas.',
  },
  {
    version: 'v2.5',
    scope: 'Docs × Código',
    summary: 'Alinhados Python 3.11–3.13, crop estático --focus-x, fontes automáticas (NASA/Wikimedia) vs manuais (Smithsonian/IA) e testes atualizados.',
  },
  {
    version: 'v2.4',
    scope: 'common.py · Loudnorm curto',
    summary: 'Áudio < 3,5 s agora aplica pad antes das 2 passadas do loudnorm e atrim depois, entregando -14 LUFS consistentes.',
  },
  {
    version: 'v2.4',
    scope: 'common.py · .env',
    summary: 'load_project_env() carrega automaticamente o .env (python-dotenv com fallback stdlib, sem sobrescrever variáveis já definidas).',
  },
  {
    version: 'v2.4',
    scope: 'Portão 5 (QA)',
    summary: 'render_comic_reel.py, assemble_video.py e podcast_cutter.py retornam exit code 1 quando o QA reprova (use --force para rascunho).',
  },
  {
    version: 'v2.3',
    scope: 'extract_last_frame.py',
    summary: 'Rejeita frames no meio de fade-out via mediana relativa (65%) e tendência de queda na cauda.',
  },
  {
    version: 'v2.3',
    scope: 'render_map_short.py',
    summary: 'Modo --png lossless, limpeza de .render_stage/assets, marcador <!-- VF_CONFIG -->, BrokenPipeError e apad + -t.',
  },
  {
    version: 'v2.3',
    scope: 'ass_captions.py',
    summary: 'Sanitiza sobreposições do Whisper, quebra por pontuação/pausa/duração e insere \\k<gap> em pausas internas.',
  },
  {
    version: 'v2.3',
    scope: 'podcast_cutter.py',
    summary: 'Pontuação viral real via transcrição (--words / --srt) e marcação honesta default_no_transcript sem legenda.',
  },
  {
    version: 'v2.3',
    scope: 'fetch_media.py',
    summary: 'Filtro de licença com regex de fronteira de palavra: libera "licence" britânico e bloqueia NC/ND/Fair Use.',
  },
  {
    version: 'v2.3',
    scope: 'social_queue.py',
    summary: 'Escape RFC 5545 em SUMMARY/DESCRIPTION no .ics e fuso da fila via ZoneInfo (tzdata no Windows).',
  },
  {
    version: 'v2.3',
    scope: 'Todos os renders + QA',
    summary: 'Tag -color_range tv em todo vídeo H.264 BT.709 e QA automático (run_media_qa) em comic, podcast e assemble.',
  },
  {
    version: 'v2.3',
    scope: 'README.md + Testes',
    summary: 'README da raiz simplificado como ponto único de navegação e 5 smoke tests de integração com FFmpeg real.',
  },
  {
    version: 'v2.2',
    scope: 'build_comic_cover.py',
    summary: 'Corrigido --bg em imagem única (sem -ss descartando o único frame), capa opaca e validação de arquivo gerado.',
  },
  {
    version: 'v2.2',
    scope: 'render_comic_reel.py · assemble_video.py',
    summary: 'Removido -shortest; adicionados apad + -t explícito, aviso de divergência e --words palavras.json.',
  },
  {
    version: 'v2.2',
    scope: 'ass_captions.py',
    summary: 'Corrigido carry de arredondamento em format_ass_time() (ex.: 59.996s → 0:01:00.00).',
  },
  {
    version: 'v2.2',
    scope: 'Áudio · Fontes OFL',
    summary: 'Loudnorm linear em 2 passadas em todos os pipelines + 4 fontes SIL OFL 1.1 empacotadas em assets/fonts/.',
  },
  {
    version: 'v2.1',
    scope: 'Modo comic_story_2d',
    summary: 'Novo estilo 100% Python + FFmpeg (prompts consistentes, capa bold, animação 2.5D e roteador em AGENTS.md).',
  },
];

const BUNDLED_FONTS = [
  { name: 'Bangers', file: 'Bangers-Regular.ttf', role: 'Onomatopeias e destaque comic' },
  { name: 'Anton', file: 'Anton-Regular.ttf', role: 'Títulos bold e selos de capa' },
  { name: 'Inter', file: 'Inter[opsz,wght].ttf', role: 'Legendas karaokê e corpo' },
  { name: 'Oswald', file: 'Oswald[wght].ttf', role: 'Títulos editoriais e mapas' },
];

const STYLES_CATALOG = [
  'colagem_documental',
  'vox_editorial',
  'gravura_bw_acento',
  'documentario_dramatico',
  'papel_camadas',
  'minimalismo_tech',
  'comic_story_2d',
];

const SNIPPETS = {
  tests: {
    label: 'Testes & QA',
    code: `cd video-forge-ai
python3 -m unittest discover -s tests -v
# Inclui 14 smoke tests reais com FFmpeg (capa --bg, comic, assemble, podcast, .ass, áudio curto, minidrama, retencao_dinamica e ritmo_narracao)
# Resultado atual: 92 testes (87 aprovados, 4 pulados sem Pillow/NumPy e 1 golden git 061483e sem .git no container)`,
  },
  comic: {
    label: 'Comic 2D + Podcast',
    code: `cd video-forge-ai
# Capa estática 100% opaca com fonte Bangers/Anton empacotada
python scripts/build_comic_cover.py --top "NEM PERDEU" --accent "O FÔLEGO!" --bg fundo.png --out out/capa.png

# Reel 2.5D sincronizado por palavras.json + loudnorm 2 passadas + QA automático
python scripts/render_comic_reel.py templates/comic_story_exemplo.json --audio work/mix.wav --words work/palavras.json --out out/comic_reel.mp4

# Cortes de podcast com pontuação real de ganchos via SRT ou palavras.json
python scripts/podcast_cutter.py analyze raw/podcast.mp4 --srt work/legendas.srt --out-edl work/edl.json
python scripts/podcast_cutter.py cut raw/podcast.mp4 --edl work/edl.json --out out/corte_9x16.mp4`,
  },
  github: {
    label: 'Git / Publicação',
    code: `git status
git add .
git commit -m "feat: release video-forge-ai v2.5.0 (adaptadores completos, .ass 2 linhas e alinhamento docs)"
git push origin main

# Observação: public/assets/aistudio/ já está no .gitignore
# Para tornar o repositório público no GitHub: Settings → Danger Zone → Change visibility`,
  },
} as const;

type SnippetKey = keyof typeof SNIPPETS;

export default function App() {
  const [versionFilter, setVersionFilter] = useState<ChangeVersion>('all');
  const [activeSnippet, setActiveSnippet] = useState<SnippetKey>('tests');
  const [copied, setCopied] = useState(false);

  const filteredChanges =
    versionFilter === 'all'
      ? RECENT_CHANGES
      : RECENT_CHANGES.filter((item) => item.version === versionFilter);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(SNIPPETS[activeSnippet].code);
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
          <div className="flex flex-wrap items-center gap-3 text-xs font-mono uppercase tracking-[0.16em] text-[#29292B]/70">
            <span className="inline-flex items-center gap-1.5 border border-[#29292B] bg-[#E5D64B] px-2.5 py-1 font-bold text-[#29292B]">
              <Sparkles className="h-3.5 w-3.5" /> v3.0.0 · MIT
            </span>
            <span className="inline-flex items-center gap-1.5">
              <FolderGit2 className="h-3.5 w-3.5" /> /video-forge-ai
            </span>
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="h-3.5 w-3.5" /> Núcleo 100% grátis
            </span>
            <span className="inline-flex items-center gap-1.5">
              <Volume2 className="h-3.5 w-3.5" /> BT.709/tv · -14 LUFS
            </span>
          </div>
          <h1 className="mt-5 font-serif text-4xl font-bold tracking-tight md:text-5xl">
            video-forge-ai
          </h1>
          <p className="mt-3 max-w-3xl text-base leading-relaxed text-[#29292B]/80">
            Pipeline modular em <strong>Python + FFmpeg</strong> para vídeos curtos virais (9:16),
            storytelling <strong>Comic 2D</strong>, minidramas realistas, cortes de podcast e vídeos
            longos widescreen (16:9). Compatível com Claude Code / Codex e Gemini / Antigravity,
            com fontes SIL OFL empacotadas, QA automático em todos os renderizadores e{' '}
            <strong>README.md da raiz</strong> enxugado para apontar ao guia interno como fonte única.
          </p>

          <dl className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {STATS.map((stat) => (
              <div
                key={stat.label}
                className="border-2 border-[#29292B] bg-[#EAE5D8] px-4 py-3"
              >
                <dt className="font-mono text-[11px] uppercase tracking-wider text-[#29292B]/70">
                  {stat.label}
                </dt>
                <dd className="mt-1 font-serif text-2xl font-bold leading-none">{stat.value}</dd>
              </div>
            ))}
          </dl>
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

        <section className="mt-10 border-2 border-[#29292B] bg-[#EAE5D8] p-6 shadow-[5px_5px_0_#29292B]">
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#29292B]/25 pb-4">
            <h2 className="flex items-center gap-2 font-serif text-xl font-bold">
              <CheckCircle2 className="h-5 w-5 text-[#29292B]" />
              Correções e melhorias recentes
            </h2>
            <div className="flex flex-wrap gap-1.5 font-mono text-xs">
              {(['all', 'v3.0', 'v2.9', 'v2.8', 'v2.7', 'v2.6', 'v2.5', 'v2.4', 'v2.3', 'v2.2', 'v2.1'] as const).map((ver) => (
                <button
                  key={ver}
                  type="button"
                  onClick={() => setVersionFilter(ver)}
                  className={`border border-[#29292B] px-2.5 py-1 uppercase transition ${
                    versionFilter === ver
                      ? 'bg-[#29292B] text-[#E5D64B]'
                      : 'bg-[#F4F0E8] text-[#29292B] hover:bg-[#E5D64B]'
                  }`}
                >
                  {ver === 'all' ? 'Todas' : ver}
                </button>
              ))}
            </div>
          </div>

          <ul className="mt-4 divide-y divide-[#29292B]/15">
            {filteredChanges.map((item) => (
              <li
                key={`${item.version}-${item.scope}`}
                className="flex flex-col gap-1 py-2.5 text-sm sm:flex-row sm:items-baseline sm:gap-3"
              >
                <span className="inline-block w-fit shrink-0 border border-[#29292B] bg-[#F4F0E8] px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase text-[#C94850]">
                  {item.version}
                </span>
                <span className="shrink-0 font-mono text-xs font-bold text-[#29292B]">
                  {item.scope}
                </span>
                <span className="text-[#29292B]/80">{item.summary}</span>
              </li>
            ))}
          </ul>
        </section>

        <section className="mt-8 grid gap-5 md:grid-cols-2">
          <div className="border-2 border-[#29292B] bg-[#EAE5D8] p-5">
            <h2 className="flex items-center gap-2 font-mono text-xs font-bold uppercase tracking-widest text-[#C94850]">
              <Type className="h-4 w-4" /> Fontes SIL OFL 1.1 empacotadas
            </h2>
            <p className="mt-1.5 text-xs text-[#29292B]/70">
              Injetadas via <code>:fontsdir=assets/fonts</code> (tipografia idêntica em Windows, macOS e Linux).
            </p>
            <ul className="mt-3 space-y-2 text-sm">
              {BUNDLED_FONTS.map((font) => (
                <li
                  key={font.file}
                  className="flex items-baseline justify-between gap-2 border-b border-[#29292B]/15 pb-1.5 last:border-b-0"
                >
                  <span className="font-bold">{font.name}</span>
                  <span className="text-right text-xs text-[#29292B]/75">{font.role}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="border-2 border-[#29292B] bg-[#EAE5D8] p-5">
            <h2 className="flex items-center gap-2 font-mono text-xs font-bold uppercase tracking-widest text-[#C94850]">
              <Film className="h-4 w-4" /> Catálogo de 7 estilos
            </h2>
            <p className="mt-1.5 text-xs text-[#29292B]/70">
              Definidos em <code>assets/styles/paletas_e_estilos.json</code> e validados por schema.
            </p>
            <ul className="mt-3 grid grid-cols-1 gap-1.5 font-mono text-xs sm:grid-cols-2">
              {STYLES_CATALOG.map((styleId) => (
                <li
                  key={styleId}
                  className={`border border-[#29292B] px-2.5 py-1.5 ${
                    styleId === 'comic_story_2d'
                      ? 'bg-[#E5D64B] font-bold text-[#29292B]'
                      : 'bg-[#F4F0E8] text-[#29292B]/85'
                  }`}
                >
                  {styleId}
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="mt-10 border-2 border-[#29292B] bg-[#29292B] p-6 text-[#F4F0E8]">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="mr-1 inline-flex items-center gap-1.5 font-mono text-xs uppercase tracking-widest text-[#E5D64B]">
                <Terminal className="h-4 w-4" /> Comandos
              </span>
              {(Object.keys(SNIPPETS) as SnippetKey[]).map((key) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => {
                    setActiveSnippet(key);
                    setCopied(false);
                  }}
                  className={`border px-2.5 py-1 font-mono text-[11px] uppercase transition ${
                    activeSnippet === key
                      ? 'border-[#E5D64B] bg-[#E5D64B] font-bold text-[#29292B]'
                      : 'border-[#F4F0E8]/30 text-[#F4F0E8]/80 hover:border-[#E5D64B]'
                  }`}
                >
                  {SNIPPETS[key].label}
                </button>
              ))}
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
            {SNIPPETS[activeSnippet].code}
          </pre>
        </section>
      </div>
    </main>
  );
}
