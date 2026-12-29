/**
 * Designs of the broker website. Each broker gets one (chosen in Admin →
 * Sub-brokers → Website, or automatically from their seed), so two brokers'
 * sites do not look alike. Class strings are literal so Tailwind keeps them.
 */

export type ThemeName = 'light' | 'dark' | 'bold' | 'minimal' | 'soft' | 'corporate'
export const THEME_NAMES: ThemeName[] = ['light', 'dark', 'bold', 'minimal', 'soft', 'corporate']

/** Hero background treatment (split / centered heroes). */
export type HeroDecor = 'glow' | 'grid' | 'gradient' | 'plain'

export type Theme = {
  name: ThemeName
  /** Page background + base text. */
  page: string
  font: string
  header: string
  navLink: string
  /** Wordmark text colour when there is no logo. */
  wordmark: string
  heroBg: string
  /** split = copy left / prices right; centered = stacked; banner = full accent band. */
  hero: 'split' | 'centered' | 'banner'
  heroTitle: string
  heroText: string
  eyebrow: string
  section: string
  sectionMuted: string
  heading: string
  body: string
  subtle: string
  card: string
  cardFeatured: string
  radius: string
  button: string
  buttonGhost: string
  table: string
  tableHead: string
  tableRow: string
  pageHero: string
  footer: string
  /** Font for headings (h1–h3); varies per broker. */
  headFont: string
  decor: HeroDecor
}

const SANS = 'ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
const SERIF_HEAD = 'ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif'

type BaseTheme = Omit<Theme, 'headFont' | 'decor'>

export const THEMES: Record<ThemeName, BaseTheme> = {
  light: {
    name: 'light',
    page: 'bg-white text-slate-900',
    font: SANS,
    header: 'border-b border-slate-200 bg-white/90 backdrop-blur',
    navLink: 'text-slate-600 hover:text-slate-900',
    wordmark: 'text-slate-900',
    heroBg: 'bg-white',
    hero: 'split',
    heroTitle: 'text-slate-900',
    heroText: 'text-slate-600',
    eyebrow: 'bg-slate-100 text-slate-700',
    section: 'bg-white',
    sectionMuted: 'bg-slate-50',
    heading: 'text-slate-900',
    body: 'text-slate-600',
    subtle: 'text-slate-500',
    card: 'border border-slate-200 bg-white',
    cardFeatured: 'border border-[var(--site-accent)] ring-1 ring-[var(--site-accent)] bg-white',
    radius: 'rounded-2xl',
    button: 'rounded-full bg-[var(--site-accent)] text-white hover:opacity-90',
    buttonGhost: 'rounded-full border border-slate-300 text-slate-800 hover:bg-slate-50',
    table: 'border border-slate-200 bg-white',
    tableHead: 'text-slate-500',
    tableRow: 'border-slate-100 text-slate-800',
    pageHero: 'border-b border-slate-200 bg-slate-50',
    footer: 'bg-neutral-950 text-neutral-400',
  },
  dark: {
    name: 'dark',
    page: 'bg-zinc-950 text-zinc-100',
    font: SANS,
    header: 'border-b border-white/10 bg-zinc-950/90 backdrop-blur',
    navLink: 'text-zinc-400 hover:text-white',
    wordmark: 'text-white',
    heroBg: 'bg-zinc-950',
    hero: 'centered',
    heroTitle: 'text-white',
    heroText: 'text-zinc-400',
    eyebrow: 'bg-white/10 text-zinc-200',
    section: 'bg-zinc-950',
    sectionMuted: 'bg-zinc-900',
    heading: 'text-white',
    body: 'text-zinc-400',
    subtle: 'text-zinc-500',
    card: 'border border-white/10 bg-zinc-900',
    cardFeatured: 'border border-[var(--site-accent)] bg-zinc-900',
    radius: 'rounded-xl',
    button: 'rounded-lg bg-[var(--site-accent)] text-white hover:opacity-90',
    buttonGhost: 'rounded-lg border border-white/20 text-white hover:bg-white/5',
    table: 'border border-white/10 bg-zinc-900',
    tableHead: 'text-zinc-500',
    tableRow: 'border-white/5 text-zinc-100',
    pageHero: 'border-b border-white/10 bg-zinc-900',
    footer: 'bg-black text-zinc-500',
  },
  bold: {
    name: 'bold',
    page: 'bg-white text-gray-900',
    font: SANS,
    header: 'bg-white shadow-sm',
    navLink: 'text-gray-700 hover:text-[var(--site-accent)]',
    wordmark: 'text-gray-900',
    heroBg: 'bg-[var(--site-accent)]',
    hero: 'banner',
    heroTitle: 'text-white',
    heroText: 'text-white/85',
    eyebrow: 'bg-white/15 text-white',
    section: 'bg-white',
    sectionMuted: 'bg-gray-100',
    heading: 'text-gray-900',
    body: 'text-gray-600',
    subtle: 'text-gray-500',
    card: 'bg-gray-50 shadow-sm',
    cardFeatured: 'bg-white shadow-lg ring-2 ring-[var(--site-accent)]',
    radius: 'rounded-3xl',
    button: 'rounded-xl bg-gray-900 text-white hover:bg-black',
    buttonGhost: 'rounded-xl bg-white/15 text-white hover:bg-white/25',
    table: 'bg-white shadow-xl',
    tableHead: 'text-gray-500',
    tableRow: 'border-gray-100 text-gray-800',
    pageHero: 'bg-[var(--site-accent)] text-white',
    footer: 'bg-gray-900 text-gray-400',
  },
  minimal: {
    name: 'minimal',
    page: 'bg-stone-50 text-stone-900',
    font: SERIF_HEAD,
    header: 'border-b border-stone-300 bg-stone-50',
    navLink: 'text-stone-600 hover:text-stone-900 uppercase tracking-widest text-xs',
    wordmark: 'text-stone-900 uppercase tracking-[0.2em]',
    heroBg: 'bg-stone-50',
    hero: 'centered',
    heroTitle: 'text-stone-900',
    heroText: 'text-stone-600',
    eyebrow: 'border border-stone-400 text-stone-700',
    section: 'bg-stone-50',
    sectionMuted: 'bg-white',
    heading: 'text-stone-900',
    body: 'text-stone-600',
    subtle: 'text-stone-500',
    card: 'border border-stone-300 bg-transparent',
    cardFeatured: 'border-2 border-stone-900 bg-white',
    radius: 'rounded-none',
    button: 'rounded-none bg-stone-900 text-white hover:bg-[var(--site-accent)]',
    buttonGhost: 'rounded-none border border-stone-900 text-stone-900 hover:bg-stone-900 hover:text-white',
    table: 'border border-stone-300 bg-white',
    tableHead: 'text-stone-500',
    tableRow: 'border-stone-200 text-stone-800',
    pageHero: 'border-b border-stone-300 bg-white',
    footer: 'bg-stone-900 text-stone-400',
  },
  soft: {
    name: 'soft',
    page: 'bg-[color-mix(in_srgb,var(--site-accent)_6%,white)] text-slate-800',
    font: SANS,
    header: 'bg-white/70 backdrop-blur border-b border-white',
    navLink: 'text-slate-600 hover:text-[var(--site-accent)]',
    wordmark: 'text-slate-900',
    heroBg: 'bg-[color-mix(in_srgb,var(--site-accent)_10%,white)]',
    hero: 'centered',
    heroTitle: 'text-slate-900',
    heroText: 'text-slate-600',
    eyebrow: 'bg-white text-[var(--site-accent)] shadow-sm',
    section: 'bg-transparent',
    sectionMuted: 'bg-white/60',
    heading: 'text-slate-900',
    body: 'text-slate-600',
    subtle: 'text-slate-500',
    card: 'bg-white shadow-md shadow-slate-200/60',
    cardFeatured: 'bg-white shadow-xl ring-2 ring-[var(--site-accent)]',
    radius: 'rounded-[28px]',
    button: 'rounded-full bg-[var(--site-accent)] text-white shadow-lg shadow-[color-mix(in_srgb,var(--site-accent)_35%,transparent)] hover:opacity-90',
    buttonGhost: 'rounded-full bg-white text-slate-800 shadow-sm hover:shadow',
    table: 'bg-white shadow-lg shadow-slate-200/70',
    tableHead: 'text-slate-400',
    tableRow: 'border-slate-100 text-slate-800',
    pageHero: 'bg-[color-mix(in_srgb,var(--site-accent)_10%,white)]',
    footer: 'bg-slate-900 text-slate-400',
  },
  corporate: {
    name: 'corporate',
    page: 'bg-white text-slate-800',
    font: SANS,
    header: 'bg-slate-900 border-b-4 border-[var(--site-accent)]',
    navLink: 'text-slate-300 hover:text-white',
    wordmark: 'text-white',
    heroBg: 'bg-slate-100',
    hero: 'split',
    heroTitle: 'text-slate-900',
    heroText: 'text-slate-600',
    eyebrow: 'bg-[var(--site-accent)] text-white',
    section: 'bg-white',
    sectionMuted: 'bg-slate-100',
    heading: 'text-slate-900',
    body: 'text-slate-600',
    subtle: 'text-slate-500',
    card: 'border-t-4 border-[var(--site-accent)] bg-white shadow',
    cardFeatured: 'border-t-4 border-slate-900 bg-white shadow-lg',
    radius: 'rounded-md',
    button: 'rounded-md bg-[var(--site-accent)] text-white hover:opacity-90',
    buttonGhost: 'rounded-md border border-slate-400 text-slate-800 hover:bg-white',
    table: 'border border-slate-200 bg-white shadow',
    tableHead: 'text-slate-500',
    tableRow: 'border-slate-100 text-slate-800',
    pageHero: 'bg-slate-900 text-white border-b-4 border-[var(--site-accent)]',
    footer: 'bg-slate-950 text-slate-400',
  },
}

/** Heading fonts — system stacks only, nothing downloaded. */
const HEAD_FONTS = [
  'ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif',
  'Georgia, Cambria, "Times New Roman", Times, serif',
  '"Trebuchet MS", "Gill Sans", "Segoe UI", Verdana, sans-serif',
] as const
const DECORS: HeroDecor[] = ['glow', 'grid', 'gradient', 'plain']

/** Hero layouts each design carries well; the broker's seed picks one. */
const HERO_OPTIONS: Record<ThemeName, Theme['hero'][]> = {
  light: ['split', 'centered'],
  dark: ['centered', 'split'],
  bold: ['banner', 'split'],
  minimal: ['centered', 'split'],
  soft: ['centered', 'split'],
  corporate: ['split', 'centered'],
}

/**
 * The broker's design from their variant number: colour design (6, or the one
 * pinned in admin), hero layout, heading font (3) and hero background (4).
 * Consecutive variant numbers always get a different colour design, and the
 * other choices advance at different rates, so the combination repeats only
 * after 6 x 2 x 3 x 4 = 144 brokers — and the copy differs even then.
 */
export function themeFor(name: string | null | undefined, seed: number): Theme {
  const v = seed >>> 0
  const n = (name || '').toLowerCase() as ThemeName
  const base = THEME_NAMES.includes(n) ? THEMES[n] : THEMES[THEME_NAMES[v % THEME_NAMES.length] as ThemeName]
  const heroes = HERO_OPTIONS[base.name]
  return {
    ...base,
    hero: heroes[Math.floor(v / 6) % heroes.length] as Theme['hero'],
    headFont: base.name === 'minimal' ? HEAD_FONTS[1] : HEAD_FONTS[Math.floor(v / 12) % HEAD_FONTS.length] as string,
    decor: DECORS[Math.floor(v / 36) % DECORS.length] as HeroDecor,
  }
}
