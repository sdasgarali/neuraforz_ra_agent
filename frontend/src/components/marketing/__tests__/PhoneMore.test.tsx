import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import PhoneMore from '../PhoneMore'
import GrowthCalculator from '../GrowthCalculator'

jest.mock('next/link', () => ({
  __esModule: true,
  default: ({ href, children, ...rest }: any) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}))

describe('PhoneMore', () => {
  test('collapsed on phones only, opens on click, button then goes away', async () => {
    const user = userEvent.setup()
    render(
      <PhoneMore label="See all providers">
        <p>Hidden list</p>
      </PhoneMore>,
    )
    const wrapper = screen.getByText('Hidden list').parentElement!
    expect(wrapper).toHaveClass('hidden', 'md:block') // phones hidden, md+ shown
    const btn = screen.getByRole('button', { name: /See all providers/ })
    expect(btn).toHaveClass('md:hidden')
    expect(btn).toHaveAttribute('aria-controls', wrapper.id)

    await user.click(btn)
    expect(wrapper).not.toHaveClass('hidden')
    expect(screen.queryByRole('button', { name: /See all providers/ })).not.toBeInTheDocument()
  })
})

describe('GrowthCalculator on phones', () => {
  test('conversion-rate sliders sit behind a button that states their values', async () => {
    const user = userEvent.setup()
    render(<GrowthCalculator />)
    const meeting = screen.getByLabelText(/^Replies that book a meeting/).closest('div.hidden')
    expect(meeting).toHaveClass('md:block')
    // always-visible controls are never collapsed
    expect(screen.getByLabelText(/^Mailboxes/).closest('div.hidden')).toBeNull()

    const btn = screen.getByRole('button', { name: /Adjust conversion rates \(25% meetings · 20% deals · 4 wk cycle\)/ })
    await user.click(btn)
    expect(screen.getByLabelText(/^Replies that book a meeting/).closest('div.hidden')).toBeNull()
    expect(screen.queryByRole('button', { name: /Adjust conversion rates/ })).not.toBeInTheDocument()
  })
})
