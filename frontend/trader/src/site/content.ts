/**
 * The broker website's copy — unique per broker.
 *
 * Every broker has a website variant number (users.website_seed, unique; see
 * migration 0083). Each section picks its text with
 *
 *     index = (variant × STEP + OFFSET) mod POOL_SIZE
 *
 * where POOL_SIZE is prime and STEP is not a multiple of it. Within a section,
 * any POOL_SIZE consecutive variant numbers therefore get POOL_SIZE different
 * texts, and because the pool sizes are distinct primes the whole page's
 * combination only repeats after their product (millions of brokers). The
 * broker's own headline / sub-headline / about text always wins.
 *
 * House rule: no "forex" anywhere — currency pairs are "currencies".
 */
import type { SiteBrand } from '@/lib/siteBrand'

export type Feature = { title: string; text: string }
export type HomeSection = 'why' | 'accounts' | 'steps' | 'markets'

export type SiteContent = {
  heroEyebrow: string
  headline: string
  subheadline: string
  primaryCta: string
  secondaryCta: string
  riskLine: string
  whyTitle: string
  whyIntro: string
  features: Feature[]
  accountsTitle: string
  accountsIntro: string
  stepsTitle: string
  steps: [string, string][]
  marketsTitle: string
  marketsIntro: string
  ctaTitle: string
  ctaText: string
  footerTagline: string
  aboutParagraphs: string[]
  marketsPageTitle: string
  marketsPageIntro: string
  platformsTitle: string
  platformsIntro: string
  accountsPageTitle: string
  accountsPageIntro: string
  contactTitle: string
  contactIntro: string
  homeOrder: HomeSection[]
}

export function seedFrom(text: string): number {
  let h = 2166136261
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619)
  return h >>> 0
}

/** Pick for slot `k` of a pool (sizes are primes; the step is never a multiple). */
export function slot<T>(variant: number, k: number, pool: readonly T[]): T {
  const STEPS = [7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71, 73, 79, 83]
  const step = STEPS[k % STEPS.length] as number
  const n = pool.length
  const i = (((variant % n) * (step % n)) + k * 3) % n
  return pool[(i + n) % n] as T
}

const fill = (s: string, name: string) => s.replace(/\{name\}/g, name)

// ── Pools (sizes are primes: 23, 19, 17, 13, 11, 7, 5, 3) ────────────────────

const HEADLINES = [ // 23
  'Trade the world’s markets with confidence', 'Global markets, one simple account', 'Your next trade starts here',
  'Smarter trading, clearer costs', 'Built for traders who move fast', 'Every market. One platform.',
  'Trade with clarity, not guesswork', 'Where focused traders trade', 'Markets move. So should you.',
  'Trading made refreshingly simple', 'Precision tools for every trader', 'Open the door to global markets',
  'Trade gold, indices and crypto with ease', 'Your markets, your rules', 'A sharper way to trade',
  'Confidence in every click', 'Trade beyond borders', 'Fast pricing. Fair costs. Full control.',
  'Take your trading further', 'The markets are open. Are you?', 'Serious trading, made simple',
  'Where opportunity meets execution', 'Start strong, trade smart',
] as const
const SUBHEADLINES = [ // 19
  '{name} gives you live prices, clear costs and a fast terminal for metals, indices, energies, currencies and crypto CFDs.',
  'Open an account with {name} and trade global markets from your browser, with every cost shown before you confirm.',
  'Live pricing, quick execution and a terminal that works on any device. That is trading with {name}.',
  'From gold to global indices, {name} brings the markets you follow into one account.',
  'Join {name} and trade CFDs on the markets that matter to you, with tools that keep you in control.',
  '{name} combines transparent pricing with a terminal built for speed, on desktop and mobile.',
  'Trade metals, indices, energies and crypto with {name} — one balance, many opportunities.',
  'With {name}, every order shows its full cost up front, so you can focus on the market.',
  '{name} keeps trading simple: open an account, fund it, and trade from any browser.',
  'Whether you are starting out or scaling up, {name} has an account built for you.',
  '{name} puts live markets, clear pricing and fast execution in one place.',
  'Trade on your schedule with {name}, from your desk or your phone.',
  'Real-time quotes, flexible leverage and a clean terminal — welcome to {name}.',
  '{name} gives you access to the world’s most traded markets with straightforward costs.',
  'Practise on a free demo, then go live with {name} when you are ready.',
  'Follow the markets you care about and act fast with the {name} terminal.',
  '{name}: honest pricing, dependable execution and support when you need it.',
  'Build your strategy across metals, indices, energies, currencies and crypto with {name}.',
  'One login, every market. {name} makes multi-asset trading feel easy.',
] as const
const EYEBROWS = [ // 17
  'Metals · Indices · Energies · Crypto', 'Multi-asset CFD trading', 'Global markets, online', 'Live prices · Clear costs',
  'Trade what moves the world', 'Markets at your fingertips', 'Online CFD broker', 'Trade anywhere, anytime',
  'Gold · Oil · Indices · Bitcoin', 'Transparent trading', 'Fast execution', 'Built for active traders',
  'One account · Many markets', 'Live markets, every weekday', 'Trading made simple', 'Precision CFD trading',
  'Your trading partner',
] as const
const PRIMARY_CTAS = ['Open live account', 'Start trading', 'Create account', 'Open an account', 'Get started', 'Join now', 'Open my account'] as const // 7
const SECONDARY_CTAS = ['Try a free demo', 'Practise for free', 'Open a demo', 'Explore the demo', 'Test drive the platform'] as const // 5
const RISK_LINES = [
  'Trading CFDs involves significant risk of loss.', 'CFD trading carries a high level of risk.',
  'Leveraged trading can result in losses exceeding expectations.',
] as const // 3
const WHY_TITLES = [ // 11
  'Why {name}', 'Why traders choose {name}', 'What makes {name} different', 'Trading, done properly', 'Built around you',
  'The {name} advantage', 'Reasons to trade with {name}', 'Everything you need', 'Made for modern traders',
  'Trade with an edge', 'What you get with {name}',
] as const
const WHY_INTROS = [ // 11
  'Everything you need to trade, and nothing you don’t.', 'Straightforward tools, honest pricing and a platform that keeps up.',
  'We focus on the things that make a real difference to your trading.', 'A trading experience designed to stay out of your way.',
  'Simple where it should be, powerful where it counts.', 'Tools and pricing that put you in control.',
  'Every feature is built around how traders actually trade.', 'Clear costs and fast execution, every time you trade.',
  'Designed for beginners, trusted by experienced traders.', 'All the essentials, in one clean platform.',
  'Less noise, more trading.',
] as const
const FEATURES: Feature[] = [ // 17
  { title: 'Transparent pricing', text: 'Spread, commission and swap are shown before you confirm every order.' },
  { title: 'Fast execution', text: 'Market orders fill at the live price you see, with stop loss and take profit on every trade.' },
  { title: 'One account, many markets', text: 'Metals, indices, energies, currencies and crypto CFDs from a single balance.' },
  { title: 'Trade anywhere', text: 'A full terminal in your browser on desktop and mobile, nothing to install.' },
  { title: 'Copy trading', text: 'Follow experienced traders and mirror their trades automatically, with your own limits.' },
  { title: 'Practise first', text: 'A free demo account with virtual funds lets you learn before trading live.' },
  { title: 'Live charts', text: 'Clean charts with multiple timeframes, drawing tools and indicators.' },
  { title: 'Flexible leverage', text: 'Choose the leverage that suits your strategy, within your account type.' },
  { title: 'Pending orders', text: 'Limit and stop orders wait for your price, so you do not have to.' },
  { title: 'Clear account view', text: 'Balance, equity, margin and open positions update in real time.' },
  { title: 'Small sizes welcome', text: 'Start with small trade sizes and grow at your own pace.' },
  { title: 'Helpful support', text: 'Real people ready to help with your account and deposits.' },
  { title: 'Cent accounts', text: 'Trade in cents with cent lots — ideal for testing strategies with small amounts.' },
  { title: 'Swap-free option', text: 'Accounts without overnight swap charges for those who need them.' },
  { title: 'Built-in wallet', text: 'Deposit, withdraw and move funds between accounts in a few taps.' },
  { title: 'Risk controls', text: 'Stop loss, take profit and margin alerts help you manage every position.' },
  { title: 'Weekend crypto', text: 'Major crypto markets keep moving at the weekend, and so can you.' },
]
const ACCOUNTS_TITLES = ['Choose your account', 'Accounts for every trader', 'Pick the account that fits', 'Find your account', 'Our accounts', 'Trade your way', 'Account options'] as const // 7
const ACCOUNTS_INTROS = [
  'Pick the account that fits how you trade. You can open more than one.', 'Every account includes the full platform and all markets.',
  'Start small or go further — the choice is yours.', 'Compare minimum deposit, leverage and pricing at a glance.',
  'From your first trade to your hundredth, there is an account for you.',
] as const // 5
const STEPS_TITLES = ['Start in three steps', 'Getting started is easy', 'From sign-up to first trade', 'How it works', 'Three steps to trading', 'Ready in minutes', 'Your path to the markets'] as const // 7
const STEP_SETS: [string, string][][] = [ // 5
  [['Register', 'Create your account with your email in a couple of minutes.'], ['Fund', 'Deposit with the payment methods available to you.'], ['Trade', 'Open the terminal in your browser and place your first trade.']],
  [['Sign up', 'Tell us a little about yourself and set a password.'], ['Add funds', 'Top up your wallet and move funds to a trading account.'], ['Go live', 'Pick a market, set your size and trade.']],
  [['Create your profile', 'It takes only a few minutes to get set up.'], ['Choose an account', 'Select the account type that matches your style.'], ['Start trading', 'Use live prices and clear costs from day one.']],
  [['Open an account', 'Fill in a short form — no paperwork to post.'], ['Verify and deposit', 'Confirm your details and add funds securely.'], ['Place your trade', 'Choose your market and trade from any device.']],
  [['Join', 'Register online in a few simple steps.'], ['Practise', 'Try the platform on a free demo account.'], ['Go live', 'Fund your account and trade real markets.']],
]
const MARKETS_TITLES = ['Live prices', 'Markets right now', 'Prices on the move', 'Today’s markets', 'Live market watch', 'What’s moving', 'Market snapshot'] as const // 7
const MARKETS_INTROS = ['Indicative prices, updated every few seconds.', 'A snapshot of what is moving now.', 'Live quotes from our trading platform.', 'Prices refresh automatically while you browse.', 'Real-time quotes on popular instruments.'] as const // 5
const CTA_TITLES = [ // 11
  'Ready to trade with {name}?', 'Start your journey with {name}', 'Your account is minutes away', 'Join {name} today',
  'Take your first trade today', 'Open your {name} account', 'The markets are waiting', 'Trade smarter with {name}',
  'Let’s get you trading', 'Start with {name} now', 'Your next opportunity starts here',
] as const
const CTA_TEXTS = [
  'Open an account in minutes, or practise first on a free demo.', 'Sign up now and explore the platform at your own pace.',
  'Everything you need is one account away.', 'Register today — it only takes a few minutes.',
  'Get live prices and clear costs from your very first trade.', 'Join thousands of traders on a platform built for clarity.',
  'Create your account and trade from any device.',
] as const // 7
const FOOTER_TAGLINES = [
  'Online trading in metals, indices, energies, currencies and crypto CFDs.', 'CFD trading on global markets, from any device.',
  'Your online gateway to global markets.', 'Multi-asset CFD trading with transparent pricing.', 'Fast, fair and simple online trading.',
] as const // 5
const ABOUTS = [ // 7
  ['{name} offers online trading in metals, indices, energies, currencies and crypto CFDs.', 'We focus on what matters to traders: live prices, costs you can see before you trade, a fast terminal that works in any browser, and support from people who know the markets.'],
  ['At {name}, we believe trading should be clear and accessible.', 'Our platform brings global markets together in one account, with transparent pricing and tools that help you stay in control of every position.'],
  ['{name} was built for traders who value simplicity.', 'From your first demo trade to managing a live portfolio, we give you a dependable platform, honest costs and a team that is ready to help.'],
  ['{name} exists to make the markets easier to reach.', 'We combine live pricing, flexible accounts and a modern trading terminal so you can trade the way you want, wherever you are.'],
  ['Trading is personal, and {name} treats it that way.', 'Choose the account that fits you, trade from any device, and see every cost before you commit — that is our promise.'],
  ['{name} brings professional trading tools to everyone.', 'Our clients trade metals, indices, energies, currencies and crypto from a single account, supported by fast execution and clear reporting.'],
  ['We started {name} with one goal: honest, straightforward trading.', 'No hidden costs, no clutter — just the markets, the tools you need and people who are happy to help.'],
] as const
const MARKETS_PAGE_TITLES = ['Every major market, one account', 'Markets you can trade', 'Explore global markets', 'One account, many markets', 'Our markets', 'Trade what moves the world', 'The markets at {name}'] as const // 7
const MARKETS_PAGE_INTROS = [
  'Trade CFDs on metals, indices, energies, currencies and crypto with {name}. Go long or short, with the costs shown up front.',
  'With {name} you can follow and trade the markets that move the world, all from a single balance.',
  'From precious metals to digital assets, {name} gives you access to the markets traders watch most.',
  'Rising or falling, every market is an opportunity. Trade them all with {name}.',
  'Discover the instruments available to {name} clients and their live prices.',
] as const // 5
const PLATFORMS_TITLES = ['A complete terminal in your browser', 'Trade from any device', 'Your trading platform, anywhere', 'Powerful tools, simple design', 'The {name} platform', 'Built for speed', 'Trading without downloads'] as const // 7
const PLATFORMS_INTROS = [
  'Trade with {name} from any computer, tablet or phone. Nothing to download — log in and the terminal opens.',
  'The {name} platform runs in your browser on desktop and mobile, with live charts and one-click trading.',
  'Everything you need to analyse and trade, in one fast web terminal from {name}.',
  'No installs, no updates — the {name} terminal is always ready in your browser.',
  'Charts, orders and your account in one place. That is the {name} platform.',
] as const // 5
const ACCOUNTS_PAGE_TITLES = ['Find the account that fits you', 'Compare our accounts', 'Account types', 'Choose how you trade', 'Accounts at {name}', 'The right account for you', 'Pick your account'] as const // 7
const ACCOUNTS_PAGE_INTROS = [
  'Every {name} account gives you the full terminal and all markets. They differ in minimum deposit, leverage and pricing.',
  'Compare {name} accounts side by side and pick the one that matches your trading.',
  'Whether you want to start small or trade at scale, {name} has an account for you.',
  'All {name} accounts include live prices, every market and the full web terminal.',
  'See minimum deposits, leverage and costs for every {name} account.',
] as const // 5
const CONTACT_TITLES = ['We’re here to help', 'Get in touch', 'Talk to us', 'Contact our team', 'How can we help?'] as const // 5
const CONTACT_INTROS = [
  'Questions about your account, deposits or trading? Get in touch with the {name} team.', 'The {name} team is ready to help with anything you need.',
  'Reach the {name} support team by email, phone or from your client area.', 'Need a hand? The {name} team is a message away.',
  'We are happy to help with accounts, deposits and the platform.',
] as const // 5
const HOME_ORDERS: HomeSection[][] = [ // 11
  ['why', 'accounts', 'steps', 'markets'], ['accounts', 'why', 'markets', 'steps'], ['markets', 'why', 'steps', 'accounts'],
  ['why', 'steps', 'accounts', 'markets'], ['steps', 'accounts', 'why', 'markets'], ['accounts', 'markets', 'why', 'steps'],
  ['markets', 'accounts', 'steps', 'why'], ['why', 'markets', 'accounts', 'steps'], ['steps', 'why', 'markets', 'accounts'],
  ['accounts', 'steps', 'markets', 'why'], ['markets', 'steps', 'why', 'accounts'],
]

export function buildContent(brand: SiteBrand): SiteContent {
  const v = brand.seed >>> 0
  const name = brand.name
  const s = <T,>(k: number, pool: readonly T[]) => slot(v, k, pool)
  // Six features: start and stride both depend on the variant (17 is prime,
  // so any stride 1..16 walks distinct items).
  const start = s(10, [...Array(17).keys()])
  const stride = 1 + (v % 16)
  const features = Array.from({ length: 6 }, (_, i) => FEATURES[(start + i * stride) % 17] as Feature)
  const about = brand.about
    ? brand.about.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean)
    : s(17, ABOUTS).map((p) => fill(p, name))
  return {
    heroEyebrow: s(1, EYEBROWS),
    headline: brand.headline || s(2, HEADLINES),
    subheadline: brand.subheadline || fill(s(3, SUBHEADLINES), name),
    primaryCta: s(4, PRIMARY_CTAS),
    secondaryCta: s(5, SECONDARY_CTAS),
    riskLine: s(6, RISK_LINES),
    whyTitle: fill(s(7, WHY_TITLES), name),
    whyIntro: s(8, WHY_INTROS),
    features,
    accountsTitle: s(11, ACCOUNTS_TITLES),
    accountsIntro: s(12, ACCOUNTS_INTROS),
    stepsTitle: s(13, STEPS_TITLES),
    steps: s(14, STEP_SETS),
    marketsTitle: s(15, MARKETS_TITLES),
    marketsIntro: s(16, MARKETS_INTROS),
    ctaTitle: fill(s(18, CTA_TITLES), name),
    ctaText: s(19, CTA_TEXTS),
    footerTagline: s(20, FOOTER_TAGLINES),
    aboutParagraphs: about,
    marketsPageTitle: fill(s(21, MARKETS_PAGE_TITLES), name),
    marketsPageIntro: fill(s(22, MARKETS_PAGE_INTROS), name),
    platformsTitle: fill(s(23, PLATFORMS_TITLES), name),
    platformsIntro: fill(s(24, PLATFORMS_INTROS), name),
    accountsPageTitle: fill(s(25, ACCOUNTS_PAGE_TITLES), name),
    accountsPageIntro: fill(s(26, ACCOUNTS_PAGE_INTROS), name),
    contactTitle: s(27, CONTACT_TITLES),
    contactIntro: fill(s(28, CONTACT_INTROS), name),
    homeOrder: s(29, HOME_ORDERS),
  }
}
