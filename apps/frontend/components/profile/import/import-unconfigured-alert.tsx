import React from 'react';
import Link from 'next/link';
import AlertTriangle from 'lucide-react/dist/esm/icons/alert-triangle';
import ArrowRight from 'lucide-react/dist/esm/icons/arrow-right';

interface ImportUnconfiguredAlertProps {
  message: string;
  actionLabel: string;
}

export function ImportUnconfiguredAlert({
  message,
  actionLabel,
}: ImportUnconfiguredAlertProps) {
  return (
    <div
      role="alert"
      className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-900 shadow-sw-xs"
    >
      <div className="flex items-center gap-2">
        <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
        <span className="font-medium">{message}</span>
      </div>
      <Link
        href="/settings"
        className="inline-flex items-center gap-1 font-semibold text-primary underline underline-offset-2 transition-colors hover:text-ink"
      >
        <span>{actionLabel}</span>
        <ArrowRight className="h-3 w-3" />
      </Link>
    </div>
  );
}
