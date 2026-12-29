'use client';

import Image from 'next/image';
import Link from 'next/link';
import { useTranslations } from '@/lib/i18n';

const NOISE =
  "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='3'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E\")";

/** Light editorial illustration: a tailored resume card with a match chip. */
function PanelIllustration({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 480 360"
      fill="none"
      aria-hidden="true"
      className={className}
      role="presentation"
    >
      <defs>
        <linearGradient id="bp-surface" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#ffffff" />
          <stop offset="100%" stopColor="#faf7f1" />
        </linearGradient>
        <linearGradient id="bp-accent" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#1e3a5f" />
          <stop offset="100%" stopColor="#3b6ea5" />
        </linearGradient>
        <pattern id="bp-dots" width="18" height="18" patternUnits="userSpaceOnUse">
          <circle cx="1.5" cy="1.5" r="1.5" fill="#1c1917" fillOpacity="0.1" />
        </pattern>
      </defs>

      {/* Light backdrop */}
      <rect width="480" height="360" rx="28" fill="#f7f3ec" />
      <rect width="480" height="360" rx="28" fill="url(#bp-dots)" opacity="0.5" />
      <circle cx="358" cy="96" r="118" fill="#1e3a5f" opacity="0.05" />
      <circle cx="112" cy="292" r="92" fill="#d6c5a3" opacity="0.35" />

      {/* Card behind */}
      <rect x="168" y="52" width="206" height="256" rx="18" fill="#f0ebe2" stroke="#e6e3dc" />

      {/* Front resume card */}
      <rect x="116" y="78" width="212" height="256" rx="18" fill="#1c1917" fillOpacity="0.06" />
      <rect
        x="110"
        y="70"
        width="212"
        height="256"
        rx="18"
        fill="url(#bp-surface)"
        stroke="#e6e3dc"
      />

      {/* Header: avatar + name */}
      <circle cx="142" cy="106" r="15" fill="#eef2f7" />
      <circle cx="142" cy="101" r="5.5" fill="#1e3a5f" fillOpacity="0.75" />
      <path
        d="M132.5 116c1.9-5 5.4-7.5 9.5-7.5s7.6 2.5 9.5 7.5"
        stroke="#1e3a5f"
        strokeOpacity="0.75"
        strokeWidth="3"
        strokeLinecap="round"
      />
      <rect x="168" y="97" width="92" height="9" rx="4.5" fill="url(#bp-accent)" />
      <rect x="168" y="113" width="58" height="7" rx="3.5" fill="#d6c5a3" />

      <rect x="130" y="142" width="172" height="1" fill="#e6e3dc" />

      {/* Body lines */}
      <rect x="130" y="160" width="172" height="7" rx="3.5" fill="#eceae4" />
      <rect x="130" y="178" width="150" height="7" rx="3.5" fill="#eceae4" />
      <rect x="130" y="196" width="164" height="7" rx="3.5" fill="#eceae4" />
      <rect x="130" y="214" width="120" height="7" rx="3.5" fill="#eceae4" />

      <rect x="130" y="242" width="56" height="8" rx="4" fill="#1e3a5f" fillOpacity="0.7" />
      <rect x="130" y="264" width="172" height="7" rx="3.5" fill="#eceae4" />
      <rect x="130" y="282" width="142" height="7" rx="3.5" fill="#eceae4" />

      {/* Match chip */}
      <rect x="306" y="278" width="146" height="58" rx="16" fill="#ffffff" stroke="#e6e3dc" />
      <circle cx="328" cy="307" r="6" fill="#15803d" />
      <rect x="344" y="294" width="82" height="8" rx="4" fill="#e7efe9" />
      <rect x="344" y="310" width="54" height="7" rx="3.5" fill="#eceae4" />

      {/* Status chip */}
      <rect x="52" y="112" width="104" height="46" rx="14" fill="#ffffff" stroke="#e6e3dc" />
      <rect x="68" y="126" width="46" height="7" rx="3.5" fill="#1e3a5f" fillOpacity="0.7" />
      <rect x="68" y="140" width="70" height="6" rx="3" fill="#eceae4" />
    </svg>
  );
}

export function BrandPanel() {
  const { t } = useTranslations();
  return (
    <aside className="relative hidden overflow-hidden border-r border-[#e6e3dc] bg-[linear-gradient(155deg,#fdfcfb_0%,#f7f2ea_55%,#efe9dd_100%)] text-ink lg:flex lg:flex-col lg:justify-between lg:p-12 xl:p-14">
      {/* Warm ambient light — single source, top-left */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(120%_80%_at_15%_0%,rgba(214,197,163,0.4),transparent_60%)]"
      />
      {/* Film grain */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 opacity-[0.04] mix-blend-multiply"
        style={{ backgroundImage: NOISE }}
      />

      <Link
        href="/"
        className="relative flex items-center gap-3 self-start animate-in fade-in-0 duration-700 fill-mode-both"
      >
        <Image
          src="/logo.png"
          alt="Taylor"
          width={36}
          height={36}
          unoptimized
          className="h-9 w-9"
        />
        <span className="text-sm font-bold tracking-wide text-ink">Taylor</span>
      </Link>

      <div className="relative flex min-h-0 flex-1 flex-col justify-center gap-8 py-10">
        <div className="flex min-h-0 flex-1 items-center justify-center">
          <PanelIllustration className="h-full max-h-[20rem] w-full max-w-[26rem]" />
        </div>

        <div className="space-y-4 animate-in fade-in-0 slide-in-from-bottom-4 duration-700 fill-mode-both">
          <h1 className="text-3xl font-bold leading-[1.05] tracking-tight text-balance text-ink xl:text-[2.5rem]">
            {t('auth.brand.headline')}
          </h1>
          <p className="max-w-[42ch] text-sm leading-relaxed text-ink-soft">
            {t('auth.brand.body')}
          </p>
        </div>
      </div>

      <p className="relative text-xs text-steel-grey animate-in fade-in-0 duration-700 fill-mode-both">
        {t('auth.brand.note')}
      </p>
    </aside>
  );
}
