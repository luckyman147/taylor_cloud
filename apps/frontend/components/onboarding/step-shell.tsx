'use client';

import type { ReactNode } from 'react';

interface StepShellProps {
  /** 1-based position of the current step. */
  stepNumber: number;
  totalSteps: number;
  kicker: string;
  title: string;
  description?: string;
  children: ReactNode;
}

/** Card chrome for onboarding steps: segmented progress bar + kicker + title. */
export function StepShell({
  stepNumber,
  totalSteps,
  kicker,
  title,
  description,
  children,
}: StepShellProps) {
  const total = Math.max(totalSteps, 1);
  return (
    <section className="w-full max-w-3xl rounded-2xl border border-[#e6e3dc] bg-white shadow-sw-xs">
      <div
        className="flex gap-1 border-b border-[#e6e3dc] p-2"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={stepNumber}
      >
        {Array.from({ length: total }).map((_, index) => (
          <span
            key={index}
            className={
              index < stepNumber
                ? 'h-1.5 flex-1 rounded-full bg-primary'
                : 'h-1.5 flex-1 rounded-full bg-[#efece4]'
            }
          />
        ))}
      </div>

      <div className="grid gap-6 p-5 md:p-8">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="inline-flex w-fit items-center gap-2 rounded-full bg-primary/10 px-3 py-1 text-xs font-bold uppercase tracking-wider text-primary">
            {kicker}
          </p>
        </div>
        <div className="grid gap-2">
          <h2 className="text-2xl font-bold tracking-tight text-ink md:text-3xl">{title}</h2>
          {description && <p className="text-sm text-ink-soft">{description}</p>}
        </div>
        {children}
      </div>
    </section>
  );
}

/** Standard action row (Back / Skip / primary) used by every step. */
export function StepActions({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-3 border-t border-[#e6e3dc] pt-5">
      {children}
    </div>
  );
}
