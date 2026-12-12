import fs from 'node:fs';
import path from 'node:path';
import { marked } from 'marked';
import manifestData from '../data/corpus-manifest.json';

export interface CorpusSourceMeta {
  id: string;
  figure: string;
  figure_name: string;
  title: string;
  author: string;
  date: string;
  original_language: string;
  source_type: string;
  access_status: string;
  origin_url: string;
  citation: string;
  notes: string;
  clean_exists: boolean;
  has_translation: boolean;
  word_count: number;
  translation_word_count: number;
  clean_path?: string;
  translation_path?: string;
}

export interface CorpusFigureSummary {
  figure: string;
  name: string;
  lifespan: string;
  era: string;
  source_count: number;
  total_words: number;
  translation_count: number;
}

export interface CorpusManifest {
  generated_at: string;
  total_figures: number;
  total_sources: number;
  total_words: number;
  figures: CorpusFigureSummary[];
  sources: CorpusSourceMeta[];
}

export interface LoadedSourceDocument {
  meta: CorpusSourceMeta;
  sha256: string;
  fetchedAt: string;
  originalMarkdown: string;
  originalHtml: string;
  originalTruncated: boolean;
  translationMarkdown: string | null;
  translationHtml: string | null;
  githubCleanUrl: string;
  githubTranslationUrl: string | null;
}

const CORPUS_ROOT = path.resolve(process.cwd(), '..', 'corpus');
const MAX_RENDER_CHARS = 75000;
const GITHUB_BLOB_BASE = 'https://github.com/michaelrussell4/figures-of-speech/blob/main/corpus';

export function getManifest(): CorpusManifest {
  return manifestData as CorpusManifest;
}

export function getSourcesForFigure(figureSlug: string): CorpusSourceMeta[] {
  return getManifest().sources.filter((s) => s.figure === figureSlug);
}

export function getSourceById(sourceId: string): CorpusSourceMeta | undefined {
  return getManifest().sources.find((s) => s.id === sourceId);
}

function splitFrontmatter(raw: string): { fm: Record<string, string>; body: string } {
  if (!raw.startsWith('---')) {
    return { fm: {}, body: raw };
  }
  const match = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/);
  if (!match) {
    return { fm: {}, body: raw };
  }
  const fm: Record<string, string> = {};
  for (const line of match[1].split(/\r?\n/)) {
    const idx = line.indexOf(':');
    if (idx > 0) {
      const key = line.slice(0, idx).trim();
      const val = line.slice(idx + 1).trim().replace(/^['"]|['"]$/g, '');
      fm[key] = val;
    }
  }
  return { fm, body: match[2].trim() };
}

function renderBoundedMarkdown(markdown: string): { html: string; truncated: boolean } {
  let slice = markdown;
  let truncated = false;
  if (markdown.length > MAX_RENDER_CHARS) {
    const cut = markdown.lastIndexOf('\n\n', MAX_RENDER_CHARS);
    slice = markdown.slice(0, cut > 20000 ? cut : MAX_RENDER_CHARS);
    truncated = true;
  }
  const html = marked.parse(slice, { async: false }) as string;
  return { html, truncated };
}

export function loadSourceDocument(sourceId: string): LoadedSourceDocument | null {
  const meta = getSourceById(sourceId);
  if (!meta) return null;

  let sha256 = '';
  let fetchedAt = '';
  let originalMarkdown = '';
  let originalHtml = '<p>Source text unavailable.</p>';
  let originalTruncated = false;

  if (meta.clean_path) {
    const cleanFile = path.join(CORPUS_ROOT, meta.clean_path);
    if (fs.existsSync(cleanFile)) {
      const raw = fs.readFileSync(cleanFile, 'utf-8');
      const { fm, body } = splitFrontmatter(raw);
      sha256 = fm.sha256 || '';
      fetchedAt = fm.fetched_at || '';
      originalMarkdown = body;
      const rendered = renderBoundedMarkdown(body);
      originalHtml = rendered.html;
      originalTruncated = rendered.truncated;
    }
  }

  let translationMarkdown: string | null = null;
  let translationHtml: string | null = null;
  if (meta.translation_path) {
    const transFile = path.join(CORPUS_ROOT, meta.translation_path);
    if (fs.existsSync(transFile)) {
      const traw = fs.readFileSync(transFile, 'utf-8');
      const { body: tbody } = splitFrontmatter(traw);
      translationMarkdown = tbody;
      translationHtml = marked.parse(tbody, { async: false }) as string;
    }
  }

  return {
    meta,
    sha256,
    fetchedAt,
    originalMarkdown,
    originalHtml,
    originalTruncated,
    translationMarkdown,
    translationHtml,
    githubCleanUrl: `${GITHUB_BLOB_BASE}/${meta.clean_path || ''}`,
    githubTranslationUrl: meta.translation_path ? `${GITHUB_BLOB_BASE}/${meta.translation_path}` : null,
  };
}

export function formatSourceType(st: string): string {
  const map: Record<string, string> = {
    primary_text: 'Primary Text',
    speech_transcript: 'Speech Transcript',
    legal_treaty: 'Legal / Treaty',
    primary_witness: 'Primary Witness',
    medical_record: 'Medical Record',
    academic_study: 'Academic Study',
    biographical_reference: 'Biographical Record',
    critical_polemic: 'Critical Polemic',
    archival_catalog: 'Archival Catalog',
    archival_reference: 'Archival Pointer',
  };
  return map[st] || st;
}

export function formatAccessStatus(status: string): string {
  const map: Record<string, string> = {
    full_text: 'Full Text',
    metadata_only: 'Metadata & Abstract',
    archival_reference: 'Archival Pointer',
  };
  return map[status] || status;
}
