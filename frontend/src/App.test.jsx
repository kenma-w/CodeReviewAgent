import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import App from './App.jsx'

describe('App', () => {
  it('renders the Code Review Agent header and starter box', () => {
    render(<App />)
    expect(screen.getByText('Code Review Agent')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: /frontend starter ready/i }),
    ).toBeInTheDocument()
  })
})
