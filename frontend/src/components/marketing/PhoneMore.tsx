'use client'

import { useId, useState, type ReactNode } from 'react'

/**
 * Phones only: content collapsed behind a "show more" button. From md up the
 * content is always shown and the button never renders visibly. Used to keep the
 * landing page short on phones without removing anything (owner request
 * 2026-12-06). Collapsed content is display:none, so it is skipped by screen
 * readers too until opened — the button says what it holds.
 */
export default function PhoneMore({
  label,
  children,
  tone = 'light',
  className = '',
}: {
  label: string
  children: ReactNode
  tone?: 'light' | 'dark'
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const id = useId()
  return (
    <>
      <div id={id} className={open ? className : `hidden md:block ${className}`}>
        {children}
      </div>
      {!open && (
        <button
          type="button"
          aria-expanded={false}
          aria-controls={id}
          onClick={() => setOpen(true)}
          className={`mt-3 inline-flex min-h-[44px] items-center gap-2 text-[14px] font-semibold md:hidden ${
            tone === 'dark' ? 'text-white underline decoration-white/40 underline-offset-4' : 'text-brand underline decoration-brand/40 underline-offset-4'
          }`}
        >
          {label}
          <span aria-hidden>&darr;</span>
        </button>
      )}
    </>
  )
}
