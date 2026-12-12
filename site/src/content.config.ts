import { defineCollection, z } from 'astro:content';
import { glob } from 'astro/loaders';

const figures = defineCollection({
  loader: glob({ pattern: '**/*.json', base: './src/content/figures' }),
  schema: z.object({
    slug: z.string(),
    name: z.string(),
    epithet: z.string(),
    lifespan: z.string(),
    birthYear: z.number(),
    deathYear: z.number(),
    eraBand: z.enum([
      'Antiquity',
      'Medieval',
      'Renaissance & Early Modern',
      'Enlightenment & Baroque',
      '19th & 20th Century',
    ]),
    era: z.string(),
    region: z.string(),
    roles: z.array(z.string()),
    editorialStance: z.string(),
    summary: z.string(),
    leadThesis: z.string(),
    portraitInitials: z.string(),
    portrait: z
      .object({
        image: z.string(),
        alt: z.string(),
        caption: z.string(),
        credit: z.string(),
        license: z.string(),
        sourceUrl: z.string(),
      })
      .optional(),
    accentColor: z.string(),
    readTimeMinutes: z.number(),
    historicalContext: z.array(
      z.object({
        title: z.string(),
        body: z.string(),
      })
    ),
    spiritualDimension: z.object({
      heading: z.string(),
      summary: z.string(),
      experiences: z.array(
        z.object({
          title: z.string(),
          date: z.string(),
          detail: z.string(),
          sourceId: z.string().optional(),
          quote: z.string().optional(),
        })
      ),
      whyItMatters: z.string(),
    }),
    timeline: z.array(
      z.object({
        date: z.string(),
        title: z.string(),
        detail: z.string(),
        sourceId: z.string().optional(),
      })
    ),
    claimsAudit: z.array(
      z.object({
        id: z.string(),
        claim: z.string(),
        verdict: z.enum([
          'Unsupported / Myth',
          'Misattributed / Distorted',
          'Missing Critical Context',
          'Substantiated / Complex',
        ]),
        shortAnswer: z.string(),
        analysis: z.string(),
        primaryEvidence: z.array(
          z.object({
            quote: z.string(),
            sourceId: z.string(),
            sourceLabel: z.string(),
            date: z.string(),
            originalLanguage: z.string(),
            contextNote: z.string(),
          })
        ),
      })
    ),
    ownWords: z.array(
      z.object({
        title: z.string(),
        date: z.string(),
        sourceId: z.string(),
        sourceLabel: z.string(),
        quote: z.string(),
        commentary: z.string(),
      })
    ),
    intimatePortrait: z.object({
      heading: z.string(),
      intro: z.string(),
      glimpses: z
        .array(
          z.object({
            title: z.string(),
            date: z.string(),
            setting: z.string(),
            excerpt: z.string(),
            sourceId: z.string(),
            sourceLabel: z.string(),
            whyItRevealsThem: z.string(),
          })
        )
        .min(2),
      furtherReading: z
        .array(
          z.object({
            title: z.string(),
            sourceId: z.string().optional(),
            note: z.string(),
          })
        )
        .min(2),
    }),
    honestReckoning: z.object({
      whatCaricatureGetsWrong: z.array(z.string()),
      whatSurvivesScrutiny: z.array(z.string()),
      closingSynthesis: z.string(),
    }),
    sourceIds: z.array(z.string()),
  }),
});

export const collections = { figures };
