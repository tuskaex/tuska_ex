import { getSiteBrand } from '@/lib/siteBrandServer'

export const dynamic = 'force-dynamic'

/**
 * The desktop terminal installer, as this broker's own download.
 *
 * One installer serves every broker (desk_terminal/installer.iss). Handing it
 * out as "<Brand>-Terminal-Setup-<CODE>.exe" is what makes it theirs: Setup
 * reads the code from its file name, names itself and the shortcuts after the
 * broker, and the terminal then wears their name, logo and colour. Reached as
 * /download/terminal on the broker's domain (middleware → /site/...).
 *
 * The bytes come from the platform's downloads folder (served by nginx),
 * overridable with TERMINAL_INSTALLER_URL.
 */
const DEFAULT_SOURCE = 'https://tuskaex.com/downloads/TuskaExTerminal-Setup-2.7.exe'

export async function GET(): Promise<Response> {
  const brand = await getSiteBrand()
  if (!brand || !brand.code) return new Response('Not found', { status: 404 })

  const source = (process.env.TERMINAL_INSTALLER_URL || DEFAULT_SOURCE).trim()
  let upstream: Response
  try {
    upstream = await fetch(source, { cache: 'no-store', signal: AbortSignal.timeout(20_000) })
  } catch {
    return new Response('The installer is temporarily unavailable. Please try again shortly.', { status: 502 })
  }
  if (!upstream.ok || !upstream.body) {
    return new Response('The installer is temporarily unavailable. Please try again shortly.', { status: 502 })
  }

  const label = brand.name.replace(/[^A-Za-z0-9]+/g, '') || 'Trading'
  const headers = new Headers({
    'content-type': 'application/octet-stream',
    'content-disposition': `attachment; filename="${label}-Terminal-Setup-${brand.code}.exe"`,
    'cache-control': 'no-store',
  })
  const length = upstream.headers.get('content-length')
  if (length) headers.set('content-length', length)
  return new Response(upstream.body, { status: 200, headers })
}
