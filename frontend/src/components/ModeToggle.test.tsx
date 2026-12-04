import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { ModeToggle } from './ModeToggle'

describe('ModeToggle', () => {
  it('renders a semantic button group with accurate aria-pressed state and button types', () => {
    render(
      <ModeToggle
        mode="live_sets"
        onChange={vi.fn()}
        availableModes={['live_sets', 'combined', 'spotify']}
      />,
    )

    const group = screen.getByRole('group', { name: 'Listening mode' })
    expect(group).toBeInTheDocument()

    const buttons = screen.getAllByRole('button')
    expect(buttons).toHaveLength(3)
    for (const btn of buttons) {
      expect(btn).toHaveAttribute('type', 'button')
    }

    expect(screen.getByRole('button', { name: 'YouTube Live Sets Only' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(screen.getByRole('button', { name: 'Live Sets + Songs' })).toHaveAttribute(
      'aria-pressed',
      'false',
    )
    expect(screen.getByRole('button', { name: 'Spotify' })).toHaveAttribute(
      'aria-pressed',
      'false',
    )
  })

  it('switches modes on click and via keyboard Enter and Space activation', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()

    render(
      <ModeToggle
        mode="live_sets"
        onChange={onChange}
        availableModes={['live_sets', 'combined', 'spotify']}
      />,
    )

    const combinedBtn = screen.getByRole('button', { name: 'Live Sets + Songs' })
    const spotifyBtn = screen.getByRole('button', { name: 'Spotify' })

    await user.click(combinedBtn)
    expect(onChange).toHaveBeenNthCalledWith(1, 'combined')

    combinedBtn.focus()
    expect(combinedBtn).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(onChange).toHaveBeenNthCalledWith(2, 'combined')

    spotifyBtn.focus()
    expect(spotifyBtn).toHaveFocus()
    await user.keyboard(' ')
    expect(onChange).toHaveBeenNthCalledWith(3, 'spotify')
  })

  it('filters options by availableModes and returns null when empty', () => {
    const { container, rerender } = render(
      <ModeToggle mode="live_sets" onChange={vi.fn()} availableModes={['live_sets', 'combined']} />,
    )

    expect(screen.getAllByRole('button')).toHaveLength(2)
    expect(screen.queryByRole('button', { name: 'Spotify' })).not.toBeInTheDocument()

    rerender(<ModeToggle mode="live_sets" onChange={vi.fn()} availableModes={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders and switches to the All Music tab when all mode is available', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()

    const { rerender } = render(
      <ModeToggle
        mode="live_sets"
        onChange={onChange}
        availableModes={['live_sets', 'combined', 'spotify', 'all']}
      />,
    )

    expect(screen.getAllByRole('button')).toHaveLength(4)
    const allBtn = screen.getByRole('button', { name: 'All Music' })
    expect(allBtn).toHaveAttribute('aria-pressed', 'false')

    await user.click(allBtn)
    expect(onChange).toHaveBeenCalledWith('all')

    rerender(
      <ModeToggle
        mode="all"
        onChange={onChange}
        availableModes={['live_sets', 'combined', 'spotify', 'all']}
      />,
    )
    expect(screen.getByRole('button', { name: 'All Music' })).toHaveAttribute('aria-pressed', 'true')
  })
})
