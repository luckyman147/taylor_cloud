'use client';

import React from 'react';
import { Check, X } from 'lucide-react';
import type { PasswordEvaluation } from '@/lib/utils/password-rules';

interface Props {
  evaluation: PasswordEvaluation;
}

const BARS = [1, 2, 3, 4] as const;

export function PasswordStrengthIndicator({ evaluation }: Props) {
  const getBarColor = (index: number) => {
    if (evaluation.score <= index) return 'bg-muted';
    if (evaluation.score <= 2) return 'bg-amber-500';
    return 'bg-emerald-500';
  };

  const rules = [
    { label: '12+ characters', met: evaluation.hasMinLength },
    { label: 'Uppercase & lowercase', met: evaluation.hasUppercase && evaluation.hasLowercase },
    { label: 'Number', met: evaluation.hasDigit },
    { label: 'Symbol', met: evaluation.hasSymbol },
  ];

  return (
    <div className="space-y-2 pt-1 text-xs">
      <div className="flex gap-1.5 h-1.5 w-full">
        {BARS.map((bar, i) => (
          <div key={bar} className={`flex-1 rounded-full transition-colors ${getBarColor(i)}`} />
        ))}
      </div>
      <div className="grid grid-cols-2 gap-1.5 text-[11px] text-muted-foreground">
        {rules.map((r) => (
          <span key={r.label} className={`flex items-center gap-1 ${r.met ? 'text-emerald-600 font-medium' : ''}`}>
            {r.met ? <Check className="w-3 h-3 shrink-0" /> : <X className="w-3 h-3 shrink-0 text-muted-foreground/60" />}
            {r.label}
          </span>
        ))}
      </div>
    </div>
  );
}
