import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { ListeningRhythm, MonthlyListening } from '../lib/types'
import { ListeningTimeline } from './ListeningTimeline'

function makeYearMonths(overrides: Partial<Record<string, { hours: number; listens: number }>> = {}): MonthlyListening[] {
  const labels = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  return labels.map((label, idx) => {
    const month = `2026-${String(idx + 1).padStart(2, '0')}`
    const match = overrides[label] ?? { hours: 0, listens: 0 }
    return {
      month,
      label,
      hours: match.hours,
      listen_count: match.listens,
    }
  })
}

describe('ListeningTimeline', () => {
  it('renders a friendly empty state when monthly_listening is empty or all zero hours', () => {
    const { rerender } = render(<ListeningTimeline data={[]} year={2026} />)

    expect(
      screen.getByText('No monthly listening activity recorded for 2026 yet.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()

    rerender(<ListeningTimeline data={makeYearMonths()} year={2025} />)

    expect(
      screen.getByText('No monthly listening activity recorded for 2025 yet.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('renders an accessible chart image role and sr-only table with exact monthly hours and listen counts', () => {
    const months = makeYearMonths({
      Jan: { hours: 12.5, listens: 10 },
      Apr: { hours: 8, listens: 1 },
      Jul: { hours: 48.2, listens: 34 },
      Nov: { hours: 19.4, listens: 15 },
    })

    render(<ListeningTimeline data={months} year={2026} />)

    const img = screen.getByRole('img')
    expect(img).toHaveAttribute(
      'aria-label',
      'Monthly listening hours bar chart for 2026 across 4 active months, peaking in July with 48.2h.',
    )

    const table = screen.getByRole('table', {
      name: 'Monthly listening hours and listen counts for 2026',
    })
    expect(table).toHaveClass('sr-only')

    const rows = within(table).getAllByRole('row')
    // 1 header row + 12 month rows
    expect(rows).toHaveLength(13)

    const janRow = rows[1]
    expect(within(janRow).getByRole('rowheader', { name: 'January' })).toBeInTheDocument()
    expect(within(janRow).getByRole('cell', { name: '12.5h' })).toBeInTheDocument()
    expect(within(janRow).getByRole('cell', { name: '10 listens' })).toBeInTheDocument()

    const aprRow = rows[4]
    expect(within(aprRow).getByRole('rowheader', { name: 'April' })).toBeInTheDocument()
    expect(within(aprRow).getByRole('cell', { name: '8h' })).toBeInTheDocument()
    expect(within(aprRow).getByRole('cell', { name: '1 listen' })).toBeInTheDocument()

    const julRow = rows[7]
    expect(within(julRow).getByRole('rowheader', { name: 'July' })).toBeInTheDocument()
    expect(within(julRow).getByRole('cell', { name: '48.2h' })).toBeInTheDocument()
    expect(within(julRow).getByRole('cell', { name: '34 listens' })).toBeInTheDocument()

    const decRow = rows[12]
    expect(within(decRow).getByRole('rowheader', { name: 'December' })).toBeInTheDocument()
    expect(within(decRow).getByRole('cell', { name: '0h' })).toBeInTheDocument()
    expect(within(decRow).getByRole('cell', { name: '0 listens' })).toBeInTheDocument()
  })

  it('renders ListeningRhythm stat tiles for peak month, active days, peak day, and peak window with formatted UTC hour', () => {
    const months = makeYearMonths({
      Jul: { hours: 48.2, listens: 34 },
      Aug: { hours: 21.0, listens: 18 },
    })
    const rhythm: ListeningRhythm = {
      peak_month: '2026-07',
      peak_month_hours: 48.2,
      peak_hour: 21,
      peak_period: 'Night Owl',
      peak_weekday: 'Saturday',
      active_days: 142,
    }

    render(<ListeningTimeline data={months} rhythm={rhythm} year={2026} />)

    expect(screen.getByText('Peak month')).toBeInTheDocument()
    expect(screen.getByText('July · 48.2h')).toBeInTheDocument()
    expect(screen.getByText('Active days')).toBeInTheDocument()
    expect(screen.getByText('142 days')).toBeInTheDocument()
    expect(screen.getByText('Peak day')).toBeInTheDocument()
    expect(screen.getByText('Saturday')).toBeInTheDocument()
    expect(screen.getByText('Peak window')).toBeInTheDocument()
    expect(screen.getByText('Night Owl')).toBeInTheDocument()
    expect(screen.getByText('9 PM UTC')).toBeInTheDocument()
  })

  it('formats midnight UTC hour and singular active day cleanly', () => {
    const months = makeYearMonths({
      Mar: { hours: 4.5, listens: 3 },
    })
    const rhythm: ListeningRhythm = {
      peak_month: 'March',
      peak_month_hours: 4.5,
      peak_hour: 0,
      peak_period: 'Late Night',
      peak_weekday: 'Friday',
      active_days: 1,
    }

    render(<ListeningTimeline data={months} rhythm={rhythm} year={2026} />)

    expect(screen.getByText('March · 4.5h')).toBeInTheDocument()
    expect(screen.getByText('1 day')).toBeInTheDocument()
    expect(screen.getByText('Late Night')).toBeInTheDocument()
    expect(screen.getByText('12 AM UTC')).toBeInTheDocument()
  })
})
