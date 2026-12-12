import type { CorpusSourceMeta } from './corpus';

export type ProximityTone = 'high' | 'medium' | 'contested' | 'reference';

export interface SourceProximity {
  tier: 1 | 2 | 3 | 4 | 5;
  label: string;
  shortLabel: string;
  tone: ProximityTone;
  explanation: string;
}

export interface ConfidenceBreakdown {
  authorship: number;     // out of 35
  corroboration: number;  // out of 25
  coverage: number;       // out of 20
  depth: number;          // out of 20
}

export interface FigureConfidence {
  score: number;          // 0 - 100
  tierLabel: string;
  tierTone: 'high' | 'substantial' | 'moderate' | 'witness';
  summary: string;
  breakdown: ConfidenceBreakdown;
  metrics: {
    sourceCount: number;
    fullTextCount: number;
    referenceOnlyCount: number;
    translationCount: number;
    totalWords: number;
    directWords: number;
    distinctTypes: number;
  };
}

/**
 * Classifies an individual source along a 5-tier documentary proximity scale
 * based on authorship distance (`source_type`) and full-text availability (`access_status`).
 */
export function computeSourceProximity(src: CorpusSourceMeta): SourceProximity {
  const isFull = src.access_status === 'full_text';

  switch (src.source_type) {
    case 'primary_text':
      return isFull
        ? {
            tier: 5,
            label: 'Direct Primary Text',
            shortLabel: 'Tier 5 · Autograph / Primary',
            tone: 'high',
            explanation:
              'Authored or dictated directly by the subject; complete cleaned text archived in the repository.',
          }
        : {
            tier: 3,
            label: 'Primary Text (Cataloged)',
            shortLabel: 'Tier 3 · Primary Reference',
            tone: 'reference',
            explanation:
              'Direct writing known to scholarship; indexed here via bibliographic metadata due to access or rights limits.',
          };

    case 'speech_transcript':
      return isFull
        ? {
            tier: 5,
            label: 'Verbatim Public Address',
            shortLabel: 'Tier 5 · Verbatim Address',
            tone: 'high',
            explanation:
              'Contemporaneously recorded speech, sermon, or discourse; full cleaned transcript indexed.',
          }
        : {
            tier: 3,
            label: 'Address (Cataloged)',
            shortLabel: 'Tier 3 · Address Reference',
            tone: 'reference',
            explanation: 'Recorded speech cited via archival metadata.',
          };

    case 'legal_treaty':
      return isFull
        ? {
            tier: 4,
            label: 'Verbatim Legal / Trial Record',
            shortLabel: 'Tier 4 · Legal / Trial Record',
            tone: 'high',
            explanation:
              'Notarized decree, diplomatic instrument, or official trial transcript preserving contemporaneous testimony.',
          }
        : {
            tier: 3,
            label: 'Legal Record (Cataloged)',
            shortLabel: 'Tier 3 · Legal Reference',
            tone: 'reference',
            explanation: 'Official legal instrument referenced by archival locator.',
          };

    case 'medical_record':
      return isFull
        ? {
            tier: 4,
            label: 'Clinical / Institutional Record',
            shortLabel: 'Tier 4 · Clinical Record',
            tone: 'high',
            explanation:
              'Direct clinical, observational, or institutional documentation archived in full text.',
          }
        : {
            tier: 2,
            label: 'Clinical Citation Only',
            shortLabel: 'Tier 2 · Clinical Metadata',
            tone: 'reference',
            explanation:
              'Peer-reviewed medical or clinical report indexed by bibliographic citation without full text.',
          };

    case 'primary_witness':
      return isFull
        ? {
            tier: 4,
            label: 'Contemporaneous Witness',
            shortLabel: 'Tier 4 · First-Hand Witness',
            tone: 'medium',
            explanation:
              'Written by an eyewitness, associate, disciple, or close contemporary observer; full text archived.',
          }
        : {
            tier: 2,
            label: 'Witness Account (Cataloged)',
            shortLabel: 'Tier 2 · Witness Metadata',
            tone: 'reference',
            explanation:
              'Contemporaneous testimony tracked via archival metadata (external edition required for full text).',
          };

    case 'archival_catalog':
      return isFull
        ? {
            tier: 3,
            label: 'Institutional / Archival Register',
            shortLabel: 'Tier 3 · Archival Register',
            tone: 'medium',
            explanation:
              'Cataloged collection, canonical register, or official institutional finding aid archived in cleaned form.',
          }
        : {
            tier: 2,
            label: 'Catalog Reference',
            shortLabel: 'Tier 2 · Catalog Pointer',
            tone: 'reference',
            explanation: 'Archival inventory locator without scraped body text.',
          };

    case 'biographical_reference':
      return isFull
        ? {
            tier: 3,
            label: 'Foundational Documentary Life',
            shortLabel: 'Tier 3 · Documentary Bio',
            tone: 'medium',
            explanation:
              'Substantial documentary biography or source compilation preserving primary letters and testimony.',
          }
        : {
            tier: 2,
            label: 'Biographical Reference',
            shortLabel: 'Tier 2 · Bio Metadata',
            tone: 'reference',
            explanation: 'Biographical reference tracked by citation metadata.',
          };

    case 'academic_study':
      return isFull
        ? {
            tier: 3,
            label: 'Critical Scholarship',
            shortLabel: 'Tier 3 · Academic Study',
            tone: 'medium',
            explanation: 'Peer-reviewed historical analysis archived in full text.',
          }
        : {
            tier: 2,
            label: 'Academic Citation',
            shortLabel: 'Tier 2 · Study Metadata',
            tone: 'reference',
            explanation: 'Peer-reviewed study cited for verification; full text external.',
          };

    case 'critical_polemic':
      return {
        tier: 2,
        label: isFull ? 'Polemical / Adversarial Source' : 'Polemical Citation',
        shortLabel: 'Tier 2 · Contested / Polemic',
        tone: 'contested',
        explanation:
          'Hostile critique, satirical caricature, or polemical text included explicitly to audit opposing claims.',
      };

    case 'archival_reference':
    default:
      return {
        tier: 1,
        label: 'External Archival Pointer',
        shortLabel: 'Tier 1 · External Pointer',
        tone: 'reference',
        explanation:
          'Verified pointer to an external repository (e.g., diocesan, Vatican, or university archive) not hosted locally.',
      };
  }
}

/**
 * Computes a deterministic 0-100 Documentary Confidence score for a historical figure
 * from their actual archived corpus metadata:
 *   1. Primary & Verbatim Authorship (/35)
 *   2. Witness & Record Corroboration (/25)
 *   3. Full-Text Archival Coverage (/20)
 *   4. Archived Corpus Volume (/20)
 */
export function computeFigureConfidence(
  _slug: string,
  sources: CorpusSourceMeta[],
): FigureConfidence {
  const sourceCount = sources.length;
  const fullTextSources = sources.filter((s) => s.access_status === 'full_text');
  const fullTextCount = fullTextSources.length;
  const referenceOnlyCount = sourceCount - fullTextCount;
  const translationCount = sources.filter((s) => s.has_translation).length;

  const totalWords = sources.reduce((sum, s) => sum + (s.word_count || 0), 0);

  const directSources = fullTextSources.filter((s) =>
    ['primary_text', 'speech_transcript'].includes(s.source_type),
  );
  const legalSources = fullTextSources.filter((s) => s.source_type === 'legal_treaty');
  const directRefCount = sources.filter(
    (s) =>
      ['primary_text', 'speech_transcript', 'legal_treaty'].includes(s.source_type) &&
      s.access_status !== 'full_text',
  ).length;

  const directWordsRaw = directSources.reduce((sum, s) => sum + (s.word_count || 0), 0);
  const legalWordsRaw = legalSources.reduce((sum, s) => sum + (s.word_count || 0), 0);
  const effectiveDirectWords = directWordsRaw + Math.round(legalWordsRaw * 0.72);

  // 1. Authorship (/35): count component (max 12) + log-scaled volume (max 23)
  let authorship = 0;
  if (directSources.length > 0 || legalSources.length > 0 || directRefCount > 0) {
    const countPts = Math.min(
      12,
      Math.round(
        directSources.length * 4 + legalSources.length * 3 + directRefCount * 1.2,
      ),
    );
    const wordPts =
      effectiveDirectWords > 0
        ? Math.min(
            23,
            Math.round((Math.log10(Math.max(effectiveDirectWords, 10)) / 5.45) * 23),
          )
        : 0;
    authorship = Math.min(35, countPts + wordPts);
  }

  // 2. Corroboration (/25): distinct full-text items + source-type diversity
  const distinctTypes = new Set(sources.map((s) => s.source_type)).size;
  const witnessOrBioFull = fullTextSources.filter((s) =>
    [
      'primary_witness',
      'legal_treaty',
      'biographical_reference',
      'archival_catalog',
      'medical_record',
      'critical_polemic',
    ].includes(s.source_type),
  ).length;
  const multiWorkPts = Math.min(10, Math.round(fullTextCount * 1.8 + referenceOnlyCount * 0.6));
  const diversityPts = Math.min(8, distinctTypes * 2.2);
  const crossCheckPts = Math.min(7, witnessOrBioFull * 2.5);
  const corroboration = Math.min(25, Math.round(multiWorkPts + diversityPts + crossCheckPts));

  // 3. Full-Text Archival Coverage (/20)
  const coverage =
    sourceCount > 0 ? Math.min(20, Math.round((fullTextCount / sourceCount) * 20)) : 0;

  // 4. Archived Corpus Volume (/20)
  const depth =
    totalWords > 0
      ? Math.min(20, Math.round((Math.log10(Math.max(totalWords, 10)) / 5.7) * 20))
      : 0;

  const score = Math.max(0, Math.min(100, authorship + corroboration + coverage + depth));

  let tierLabel = 'Witness-Reconstructed';
  let tierTone: FigureConfidence['tierTone'] = 'witness';
  let summary =
    'Reconstructed through contemporaneous witnesses or mixed archival access rather than abundant autograph prose.';

  if (authorship === 0) {
    tierLabel = 'Witness-Dependent';
    tierTone = 'witness';
    summary =
      'Zero extant writings by the subject’s own hand; confidence rests on independent contemporary witnesses and critical cross-examination.';
  } else if (score >= 86) {
    tierLabel = 'Autograph & Archive Dense';
    tierTone = 'high';
    summary =
      'Deep full-text primary corpus supported by multiple verified works, direct writings, and/or institutional records.';
  } else if (score >= 70) {
    tierLabel = 'Substantially Documented';
    tierTone = 'substantial';
    summary =
      'Strong cleaned primary texts or verbatim records backed by solid archival coverage and corroborating documentation.';
  } else {
    tierLabel = 'Mixed Archival Access';
    tierTone = 'moderate';
    summary =
      'Grounded in key primary addresses and witnesses, constrained locally by copyright-protected private correspondence or external archives.';
  }

  return {
    score,
    tierLabel,
    tierTone,
    summary,
    breakdown: {
      authorship,
      corroboration,
      coverage,
      depth,
    },
    metrics: {
      sourceCount,
      fullTextCount,
      referenceOnlyCount,
      translationCount,
      totalWords,
      directWords: directWordsRaw,
      distinctTypes,
    },
  };
}
