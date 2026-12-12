import fs from 'node:fs';
import path from 'node:path';
import { withBase } from './urls';

export interface EpubEntry {
  href: string;
  url: string;
  bytes: number;
  sizeLabel: string;
}

interface EpubManifestFile {
  generated_at?: string;
  anthology?: { href: string; bytes: number; sizeLabel: string } | null;
  omnibus?: { href: string; bytes: number; sizeLabel: string } | null;
  figures?: Record<
    string,
    {
      dossier: { href: string; bytes: number; sizeLabel: string };
      complete: { href: string; bytes: number; sizeLabel: string };
    }
  >;
  sources?: Record<string, { href: string; bytes: number; sizeLabel: string }>;
}

let cachedManifest: EpubManifestFile | null = null;

function loadManifest(): EpubManifestFile {
  if (cachedManifest) return cachedManifest;
  const manifestPath = path.resolve(process.cwd(), 'public', 'downloads', 'epub-manifest.json');
  try {
    if (fs.existsSync(manifestPath)) {
      cachedManifest = JSON.parse(fs.readFileSync(manifestPath, 'utf-8')) as EpubManifestFile;
      return cachedManifest;
    }
  } catch {
    // Graceful fallback when epubs have not been generated yet (e.g. cold typecheck)
  }
  cachedManifest = {};
  return cachedManifest;
}

function toEntry(raw: { href: string; bytes: number; sizeLabel: string } | null | undefined, fallbackHref: string): EpubEntry {
  const href = raw?.href || fallbackHref;
  return {
    href,
    url: withBase(href),
    bytes: raw?.bytes ?? 0,
    sizeLabel: raw?.sizeLabel || 'EPUB',
  };
}

export function getAnthologyEpub(): EpubEntry {
  const m = loadManifest();
  return toEntry(m.anthology, '/downloads/figures-of-speech-anthology.epub');
}

export function getOmnibusEpub(): EpubEntry {
  const m = loadManifest();
  return toEntry(m.omnibus, '/downloads/figures-of-speech-complete-corpus.epub');
}

export function getFigureEpubs(slug: string): { dossier: EpubEntry; complete: EpubEntry } {
  const m = loadManifest();
  const fig = m.figures?.[slug];
  return {
    dossier: toEntry(fig?.dossier, `/downloads/figures/${slug}.epub`),
    complete: toEntry(fig?.complete, `/downloads/figures/${slug}-complete.epub`),
  };
}

export function getSourceEpub(sourceId: string): EpubEntry {
  const m = loadManifest();
  return toEntry(m.sources?.[sourceId], `/downloads/sources/${sourceId}.epub`);
}
