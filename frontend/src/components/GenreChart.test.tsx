import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { GenreSlice } from '../lib/types'
import { GenreChart } from './GenreChart'

describe('GenreChart', () => {
  it('renders empty state copy referencing MusicBrainz / Gemini when genres are empty', () => {
    render(<GenreChart genres={[]} />)

    expect(screen.getByText(/MusicBrainz \/ Gemini/i)).toBeInTheDocument()
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('renders an accessible chart image role and sr-only fallback table with exact genre percentages', () => {
    const genres: GenreSlice[] = [
      { genre: 'Hard Techno', weight: 42.5, share: 0.425 },
      { genre: 'Tech House', weight: 30.0, share: 0.3 },
      { genre: 'Drum & Bass', weight: 15.0, share: 0.15 },
      { genre: 'Melodic Techno', weight: 12.5, share: 0.125 },
    ]

    render(<GenreChart genres={genres} />)

    const img = screen.getByRole('img')
    expect(img).toHaveAttribute(
      'aria-label',
      'Genre distribution bar chart across 4 genres, led by Hard Techno at 42.5%, Tech House at 30%, and Drum & Bass at 15%.',
    )

    const table = screen.getByRole('table', { name: 'Top genres by listening share' })
    expect(table).toHaveClass('sr-only')

    const rows = within(table).getAllByRole('row')
    // 1 header row + 4 genre data rows
    expect(rows).toHaveLength(5)

    const expectedRows: [string, string][] = [
      ['Hard Techno', '42.5%'],
      ['Tech House', '30%'],
      ['Drum & Bass', '15%'],
      ['Melodic Techno', '12.5%'],
    ]

    expectedRows.forEach(([genre, pct], idx) => {
      const row = rows[idx + 1]
      expect(within(row).getByRole('rowheader', { name: genre })).toBeInTheDocument()
      expect(within(row).getByRole('cell', { name: pct })).toBeInTheDocument()
    })
  })

  it('uses concise aria-label phrasing when three or fewer genres are present', () => {
    const genres: GenreSlice[] = [
      { genre: 'House', weight: 6, share: 0.6 },
      { genre: 'Techno', weight: 4, share: 0.4 },
    ]

    render(<GenreChart genres={genres} />)

    expect(screen.getByRole('img')).toHaveAttribute(
      'aria-label',
      'Genre distribution bar chart: House at 60% and Techno at 40%.',
    )
  })
})
