import { cloneElement, isValidElement } from 'react'
import type { ButtonHTMLAttributes, ReactElement } from 'react'
import type { VariantProps } from 'class-variance-authority'

import { buttonVariants } from './buttonVariants'
import { cn } from '@/lib/utils'

export interface ButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  /** Render the button's styling onto its single child element instead. */
  asChild?: boolean
}

export function Button({ className, variant, size, asChild = false, children, ...props }: ButtonProps) {
  const classes = cn(buttonVariants({ variant, size }), className)

  if (asChild && isValidElement(children)) {
    const child = children as ReactElement<{ className?: string }>
    return cloneElement(child, { className: cn(classes, child.props.className) })
  }

  return (
    <button className={classes} {...props}>
      {children}
    </button>
  )
}
