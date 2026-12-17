import { BOROUGHS } from '../lib/labels'

// The ways in, as lettered line bullets in their real MTA colors
// (letters, not numbers: they are doors, not steps). The menu's Find group
// uses the same bullets, and is where the Deals row lives: on the home the
// "Best deals" sign is the way into deals, so the home rows leave it out.
export type Way = 'near' | 'borough' | 'search' | 'all'
export type WayKey = Way | 'deals'

export const WAYS: { key: WayKey; letter: string; title: string; desc: string; color: string; dark?: boolean }[] = [
  { key: 'near', letter: 'N', title: 'Shops near me', desc: 'Share location · closest shops first', color: 'var(--y)', dark: true },
  { key: 'borough', letter: 'B', title: 'Pick a borough', desc: BOROUGHS.join(' · '), color: 'var(--o)' },
  { key: 'search', letter: 'S', title: 'Search in your words', desc: '"Sativa pre-rolls under $10"', color: 'var(--s)' },
  { key: 'deals', letter: 'D', title: 'Deals', desc: 'Biggest markdowns on the menu now', color: 'var(--o)' },
]

export function wayTitle(key: WayKey): string {
  return WAYS.find((w) => w.key === key)?.title ?? ''
}

const HOME_WAYS = WAYS.filter((w) => w.key !== 'deals')

export function Ways({ onPick, busy, error }: { onPick: (w: WayKey) => void; busy?: WayKey | null; error?: string }) {
  return (
    <section className="wrap ways-section" aria-label="Ways to browse">
      {error && (
        <p className="meta text-center text-ink" style={{ marginTop: 40 }}>
          {error}
        </p>
      )}
      <div className="ways ways-big" style={{ marginTop: error ? 12 : 40 }}>
        {HOME_WAYS.map((w) => (
          <button key={w.key} type="button" onClick={() => onPick(w.key)} disabled={busy != null} className="way">
            <span className="way-l">
              <span className={`mb ${w.dark ? 'y' : ''}`} style={{ background: w.color }}>
                {w.letter}
              </span>
              <span className="min-w-0">
                <span className="way-t">{busy === w.key ? 'Locating' : w.title}</span>
                <span className="way-d">{w.desc}</span>
              </span>
            </span>
            <span className="way-a" aria-hidden="true">
              →
            </span>
          </button>
        ))}
      </div>
    </section>
  )
}
