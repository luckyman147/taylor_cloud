'use client';

import React, { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import Image from 'next/image';
import {
  ArrowRight,
  Sparkles,
  FileText,
  Target,
  Zap,
  Search,
  FolderKanban,
  Building2,
  GraduationCap,
  MessageSquare,
  Check,
  X,
  ChevronDown,
  LayoutDashboard,
  Users,
  UserRound,
  Settings,
} from 'lucide-react';

import { useSession } from '@/lib/auth/session';

interface RevealProps {
  children: React.ReactNode;
  className?: string;
  delay?: number;
}

function Reveal({ children, className = '', delay = 0 }: RevealProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { threshold: 0.15 }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return (
    <div
      ref={ref}
      className={`${className} transition-all duration-700 ease-out will-change-transform ${
        visible ? 'opacity-100 translate-y-0' : 'opacity-0 translate-y-6'
      }`}
      style={{ transitionDelay: `${delay}ms` }}
    >
      {children}
    </div>
  );
}

interface Feature {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  desc: string;
  medallion: string;
  iconColor: string;
  featured?: boolean;
}

const FEATURES: Feature[] = [
  {
    icon: Sparkles,
    title: 'AI-powered tailoring',
    desc: 'Every bullet is rewritten for the job description in front of you — keyword-optimized, ATS-friendly, still in your voice.',
    medallion: 'bg-primary/10',
    iconColor: 'text-primary',
    featured: true,
  },
  {
    icon: Target,
    title: 'ATS scoring',
    desc: 'Match score, missing keywords and red flags before you apply. Know exactly where you stand.',
    medallion: 'bg-green-50',
    iconColor: 'text-green-700',
  },
  {
    icon: Zap,
    title: 'Diff review',
    desc: 'See every change the AI proposes. Accept, reject or regenerate — nothing ships silently.',
    medallion: 'bg-amber-50',
    iconColor: 'text-amber-700',
  },
  {
    icon: MessageSquare,
    title: 'AI chat copilot',
    desc: 'Ask for a cover letter, a recruiter outreach email or a salary range. Slash commands, memory, tools.',
    medallion: 'bg-cyan-50',
    iconColor: 'text-cyan-700',
  },
  {
    icon: Search,
    title: 'Job scraping',
    desc: 'Pull roles from LinkedIn, RemoteOK and freelance boards into one inbox — then tailor in a click.',
    medallion: 'bg-purple-50',
    iconColor: 'text-purple-700',
  },
  {
    icon: FolderKanban,
    title: 'Application tracker',
    desc: 'Kanban pipeline from saved to offer, with stages, notes and bulk actions. Never lose a thread.',
    medallion: 'bg-red-50',
    iconColor: 'text-red-600',
  },
  {
    icon: Building2,
    title: 'Companies & contacts',
    desc: 'A mini CRM for your search: hiring managers, referrers, outreach history and email sending built in.',
    medallion: 'bg-orange-50',
    iconColor: 'text-orange-700',
  },
  {
    icon: GraduationCap,
    title: 'Interview practice',
    desc: 'Role-specific mock questions, a voice-ready practice panel and a history of what you improved.',
    medallion: 'bg-blue-50',
    iconColor: 'text-blue-700',
  },
  {
    icon: FileText,
    title: 'Six resume templates',
    desc: 'Clean, Modern, Two-column, Vivid, Single-column and LaTeX. Consistent typography, zero fluff.',
    medallion: 'bg-secondary',
    iconColor: 'text-ink',
  },
];

const MODULES = [
  { icon: LayoutDashboard, label: 'Dashboard' },
  { icon: Search, label: 'Job search' },
  { icon: FolderKanban, label: 'Tracker' },
  { icon: Building2, label: 'Companies' },
  { icon: Users, label: 'Contacts' },
  { icon: Sparkles, label: 'AI chat' },
  { icon: GraduationCap, label: 'Interviews' },
  { icon: UserRound, label: 'Profile' },
  { icon: Settings, label: 'Settings' },
];

const STEPS = [
  {
    num: '01',
    title: 'Upload',
    desc: 'Drop your master resume. We parse it into structured, reusable data.',
  },
  {
    num: '02',
    title: 'Paste the JD',
    desc: 'Paste the job description — or scrape the listing. One click to tailor.',
  },
  {
    num: '03',
    title: 'Review the diff',
    desc: "Accept the changes you like, reject what you don't, regenerate the rest.",
  },
  {
    num: '04',
    title: 'Apply & track',
    desc: 'Download the PDF, log it on the board and follow it through to the offer.',
  },
];

const NAV_LINKS = [
  { href: '#features', label: 'Features' },
  { href: '#workspace', label: 'Workspace' },
  { href: '#how', label: 'How it works' },
];

const PRIMARY_BTN =
  'inline-flex items-center justify-center gap-2 rounded-full bg-primary px-5 py-2 text-xs font-bold uppercase tracking-wide text-white shadow-sw-sm hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 focus-visible:ring-offset-2 active:scale-[0.98] transition-all';

const GHOST_BTN =
  'inline-flex items-center justify-center gap-2 rounded-full px-4 py-2 text-xs font-semibold tracking-wide text-ink-soft hover:bg-secondary hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 transition-colors';

export default function Hero() {
  const session = useSession();
  // null while /auth/me is in flight; signed-in covers "auth disabled" too.
  const signedIn = session ? !session.auth_enabled || session.user !== null : null;

  return (
    <div className="min-h-dvh bg-background">
      {/* Skip link for keyboard users */}
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-[60] focus:rounded-full focus:bg-primary focus:px-5 focus:py-2 focus:text-xs focus:font-bold focus:uppercase focus:tracking-wide focus:text-white"
      >
        Skip to content
      </a>

      {/* Nav */}
      <nav className="fixed top-0 left-0 right-0 z-50 border-b border-[#e6e3dc] bg-white/85 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2 group shrink-0">
            <Image
              src="/logo.png"
              alt="Taylor logo"
              width={24}
              height={24}
              unoptimized
              className="w-6 h-6"
            />
            <span className="text-sm font-bold tracking-wide text-ink">Taylor</span>
          </Link>

          <div className="hidden md:flex items-center gap-1">
            {NAV_LINKS.map((l) => (
              <a
                key={l.href}
                href={l.href}
                className="rounded-full px-3.5 py-2 text-xs font-semibold tracking-wide text-ink-soft hover:bg-secondary hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 transition-colors"
              >
                {l.label}
              </a>
            ))}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {signedIn === null ? (
              <span
                className="inline-block h-9 w-32 animate-pulse rounded-full bg-secondary"
                aria-hidden="true"
              />
            ) : signedIn ? (
              <Link href="/dashboard" className={PRIMARY_BTN}>
                Dashboard
              </Link>
            ) : (
              <>
                <Link href="/login" className={GHOST_BTN}>
                  Sign in
                </Link>
                <Link href="/register" className={PRIMARY_BTN}>
                  Get started
                </Link>
              </>
            )}
          </div>
        </div>
      </nav>

      {/* Hero */}
      <section
        id="main"
        className="pt-16"
        style={{
          backgroundImage:
            'radial-gradient(ellipse 80% 60% at 50% -10%, rgba(30, 58, 95, 0.07), transparent)',
        }}
      >
        <div className="min-h-dvh flex flex-col items-center justify-center px-6 py-24 relative overflow-hidden">
          {/* Ambient surface */}
          <div
            className="absolute inset-0 pointer-events-none opacity-60"
            style={{
              backgroundImage:
                'linear-gradient(rgba(30, 58, 95, 0.04) 1px, transparent 1px), linear-gradient(90deg, rgba(30, 58, 95, 0.04) 1px, transparent 1px)',
              backgroundSize: '56px 56px',
              maskImage: 'radial-gradient(ellipse 90% 70% at 50% 30%, black, transparent)',
              WebkitMaskImage: 'radial-gradient(ellipse 90% 70% at 50% 30%, black, transparent)',
            }}
          />
          <div className="absolute top-28 right-[10%] hidden md:block w-48 h-48 rounded-full bg-primary/[0.04] pointer-events-none" />
          <div className="absolute bottom-40 left-[6%] hidden md:block w-32 h-32 rounded-full bg-amber-600/[0.05] pointer-events-none" />

          <div className="text-center max-w-5xl relative z-10">
            <Reveal>
              <div className="inline-flex items-center gap-2 rounded-full border border-[#e6e3dc] bg-white px-4 py-1.5 shadow-sw-xs">
                <Sparkles className="w-3.5 h-3.5 text-primary" />
                <span className="text-xs font-semibold tracking-widest text-primary">
                  AI job search workspace
                </span>
              </div>
            </Reveal>

            <Reveal delay={120}>
              <h1 className="mt-10 text-5xl sm:text-6xl md:text-8xl font-bold leading-[0.92] tracking-tight text-ink text-balance">
                Stop writing <span className="text-primary">resumes.</span>
                <br />
                Start tailoring.
              </h1>
            </Reveal>

            <Reveal delay={240}>
              <p className="mt-8 text-sm md:text-base text-ink-soft max-w-xl mx-auto leading-relaxed text-pretty">
                One master resume. Infinite tailored versions. AI rewrites every bullet to match the
                job — you review the diff, then track the application to the offer.
              </p>
            </Reveal>

            <Reveal delay={360}>
              <div className="mt-10 flex flex-col sm:flex-row items-center justify-center gap-4">
                {signedIn ? (
                  <Link
                    href="/dashboard"
                    className="group inline-flex items-center gap-2 rounded-full bg-primary px-8 py-3.5 text-sm font-bold uppercase tracking-wide text-white shadow-sw-lg hover:bg-primary/90 hover:shadow-sw-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 focus-visible:ring-offset-2 active:scale-[0.98] transition-all"
                  >
                    Go to dashboard
                    <ArrowRight className="w-4 h-4 group-hover:translate-x-0.5 transition-transform" />
                  </Link>
                ) : (
                  <Link
                    href="/register"
                    className="group inline-flex items-center gap-2 rounded-full bg-primary px-8 py-3.5 text-sm font-bold uppercase tracking-wide text-white shadow-sw-lg hover:bg-primary/90 hover:shadow-sw-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 focus-visible:ring-offset-2 active:scale-[0.98] transition-all"
                  >
                    Get started free
                    <ArrowRight className="w-4 h-4 group-hover:translate-x-0.5 transition-transform" />
                  </Link>
                )}
                <a
                  href="#how"
                  className="inline-flex items-center gap-2 rounded-full border border-[#e6e3dc] bg-white px-8 py-3.5 text-sm font-bold tracking-wide text-ink shadow-sw-xs hover:border-primary hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 active:scale-[0.98] transition-colors"
                >
                  See how it works
                  <ChevronDown className="w-4 h-4" />
                </a>
              </div>
            </Reveal>

            {/* Product preview — the diff, before it existed */}
            <Reveal delay={480}>
              <div className="mt-14 mx-auto max-w-3xl text-left">
                <div className="overflow-hidden rounded-3xl border border-[#e6e3dc] bg-white shadow-sw-xl">
                  <div className="flex items-center gap-3 border-b border-[#e6e3dc] px-5 py-3">
                    <span className="flex gap-1.5" aria-hidden="true">
                      <span className="h-2.5 w-2.5 rounded-full bg-[#e6e3dc]" />
                      <span className="h-2.5 w-2.5 rounded-full bg-[#e6e3dc]" />
                      <span className="h-2.5 w-2.5 rounded-full bg-[#e6e3dc]" />
                    </span>
                    <span className="truncate text-[11px] font-bold uppercase tracking-widest text-steel-grey">
                      Tailoring · Senior Product Analyst
                    </span>
                    <span className="ml-auto rounded-full bg-green-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-green-700">
                      ATS 92
                    </span>
                  </div>

                  <div className="grid divide-y divide-[#e6e3dc] sm:grid-cols-2 sm:divide-x sm:divide-y-0">
                    <div className="p-5">
                      <p className="text-[10px] font-bold uppercase tracking-widest text-steel-grey">
                        Your bullet
                      </p>
                      <p className="mt-3 flex gap-2 text-xs leading-relaxed text-ink-soft">
                        <X className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-500" />
                        <span>
                          Assisted in managing day-to-day operations and various administrative
                          tasks across departments.
                        </span>
                      </p>
                    </div>
                    <div className="bg-primary/[0.03] p-5">
                      <p className="text-[10px] font-bold uppercase tracking-widest text-primary">
                        Tailored
                      </p>
                      <p className="mt-3 flex gap-2 text-xs leading-relaxed text-ink">
                        <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-green-600" />
                        <span>
                          Streamlined cross-department workflows, cutting reporting time 40% for the
                          operations leadership team.
                        </span>
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-2 border-t border-[#e6e3dc] px-5 py-3.5">
                    {[
                      'Keyword match +18%',
                      '12 bullets rewritten',
                      'Accept · Reject · Regenerate',
                    ].map((chip) => (
                      <span
                        key={chip}
                        className="rounded-full bg-secondary px-3 py-1 text-[10px] font-bold uppercase tracking-wider text-ink-soft"
                      >
                        {chip}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            </Reveal>
          </div>
        </div>
      </section>

      {/* Features */}
      <section id="features" className="py-20 md:py-28">
        <div className="max-w-7xl mx-auto px-6">
          <Reveal>
            <div className="max-w-2xl mb-14">
              <span className="text-xs font-bold uppercase tracking-widest text-primary">
                What you get
              </span>
              <h2 className="mt-3 text-4xl md:text-5xl font-semibold tracking-tight text-ink text-balance">
                The whole search, one workspace
              </h2>
              <p className="mt-4 text-sm text-ink-soft leading-relaxed">
                Tailoring is the spark — the rest of the pipeline lives next to it, so nothing gets
                copy-pasted between tabs.
              </p>
            </div>
          </Reveal>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {FEATURES.map((f, i) => (
              <Reveal key={f.title} delay={(i % 3) * 100}>
                <div
                  className={`group h-full rounded-2xl p-7 transition-all duration-300 hover:-translate-y-1 ${
                    f.featured
                      ? 'md:col-span-2 bg-primary text-white shadow-sw-lg hover:shadow-sw-xl'
                      : 'bg-paper-tint hover:bg-white hover:shadow-sw-card'
                  } ${i === 1 ? 'lg:mt-12' : ''} ${i === 4 ? 'lg:mt-12' : ''}`}
                >
                  <div
                    className={`flex h-10 w-10 items-center justify-center rounded-full ${
                      f.featured ? 'bg-white/10' : f.medallion
                    } mb-6`}
                  >
                    <f.icon className={`w-5 h-5 ${f.featured ? 'text-white' : f.iconColor}`} />
                  </div>
                  <h3
                    className={`text-sm font-bold uppercase tracking-wide mb-2 ${
                      f.featured ? 'text-white' : 'text-ink'
                    }`}
                  >
                    {f.title}
                  </h3>
                  <p
                    className={`text-sm leading-relaxed ${
                      f.featured ? 'text-white/70' : 'text-ink-soft'
                    }`}
                  >
                    {f.desc}
                  </p>

                  {f.featured && (
                    <div className="mt-8 grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div className="rounded-xl bg-white/[0.06] p-4 group-hover:scale-[1.02] transition-transform duration-300">
                        <p className="text-[10px] uppercase tracking-widest text-white/40 mb-2">
                          Before
                        </p>
                        <p className="text-xs text-white/70 leading-relaxed">
                          Assisted in managing day-to-day operations and various administrative
                          tasks across departments.
                        </p>
                      </div>
                      <div className="rounded-xl bg-white/10 p-4 ring-1 ring-white/10 group-hover:scale-[1.02] transition-transform duration-300">
                        <p className="text-[10px] uppercase tracking-widest text-white/40 mb-2">
                          Tailored
                        </p>
                        <p className="text-xs text-white/90 leading-relaxed">
                          Streamlined cross-department workflows, cutting reporting time 40% for the
                          operations leadership team.
                        </p>
                      </div>
                    </div>
                  )}
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* Workspace modules */}
      <section id="workspace" className="py-20 md:py-24 border-t border-[#e6e3dc] bg-white">
        <div className="max-w-7xl mx-auto px-6">
          <Reveal>
            <div className="max-w-2xl">
              <span className="text-xs font-bold uppercase tracking-widest text-primary">
                One login
              </span>
              <h2 className="mt-3 text-4xl md:text-5xl font-semibold tracking-tight text-ink text-balance">
                Nine modules, zero tab-switching
              </h2>
            </div>
          </Reveal>
          <Reveal delay={120}>
            <div className="mt-10 flex flex-wrap gap-3">
              {MODULES.map((m) => (
                <span
                  key={m.label}
                  className="inline-flex items-center gap-2 rounded-full border border-[#e6e3dc] bg-paper-tint px-4 py-2.5 text-xs font-semibold tracking-wide text-ink hover:border-primary hover:text-primary transition-colors"
                >
                  <m.icon className="h-4 w-4 text-primary" />
                  {m.label}
                </span>
              ))}
            </div>
          </Reveal>
        </div>
      </section>

      {/* How it works */}
      <section id="how" className="py-20 md:py-28 border-y border-[#e6e3dc] bg-paper-tint">
        <div className="max-w-7xl mx-auto px-6">
          <Reveal>
            <div className="max-w-2xl mb-14">
              <span className="text-xs font-bold uppercase tracking-widest text-primary">
                How it works
              </span>
              <h2 className="mt-3 text-4xl md:text-5xl font-semibold tracking-tight text-ink text-balance">
                Four steps. Zero fluff.
              </h2>
            </div>
          </Reveal>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
            {STEPS.map((s, i) => (
              <Reveal key={s.num} delay={i * 100}>
                <div className="h-full rounded-2xl bg-white p-7 shadow-sw-xs transition-all duration-300 hover:-translate-y-1 hover:shadow-sw-card">
                  <span className="text-sm font-bold tabular-nums tracking-widest text-primary">
                    {s.num}
                  </span>
                  <h3 className="mt-5 text-lg font-semibold tracking-tight text-ink">{s.title}</h3>
                  <p className="mt-2 text-sm text-ink-soft leading-relaxed">{s.desc}</p>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="py-24 md:py-32">
        <div className="max-w-5xl mx-auto px-6">
          <Reveal>
            <div className="relative overflow-hidden rounded-3xl bg-primary px-8 py-16 md:px-16 md:py-20 text-center shadow-sw-xl">
              <div
                className="absolute inset-0 pointer-events-none"
                style={{
                  backgroundImage:
                    'radial-gradient(ellipse 60% 80% at 80% 0%, rgba(255,255,255,0.08), transparent)',
                }}
              />
              <h2 className="relative text-4xl md:text-6xl font-bold tracking-tight leading-[0.95] text-white text-balance">
                Your next job deserves a tailored resume.
              </h2>
              <p className="relative mt-6 text-sm text-white/70 max-w-md mx-auto">
                Stop sending the same PDF to every company. Let AI do the heavy lifting.
              </p>
              <Link
                href={signedIn ? '/dashboard' : '/register'}
                className="relative mt-10 inline-flex items-center gap-2 rounded-full bg-white px-10 py-4 text-sm font-bold uppercase tracking-wide text-primary shadow-sw-lg hover:bg-white/90 hover:shadow-sw-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/60 focus-visible:ring-offset-2 focus-visible:ring-offset-primary active:scale-[0.98] transition-all"
              >
                {signedIn ? 'Open dashboard' : 'Get started free'}
                <ArrowRight className="w-4 h-4" />
              </Link>
            </div>
          </Reveal>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-[#e6e3dc] bg-white">
        <div className="max-w-7xl mx-auto px-6 py-10 flex flex-col md:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <Image
              src="/logo.png"
              alt="Taylor logo"
              width={20}
              height={20}
              unoptimized
              className="w-5 h-5"
            />
            <span className="text-xs font-bold uppercase tracking-wider text-ink">Taylor</span>
          </div>
          <div className="flex items-center gap-6 text-xs font-medium text-steel-grey">
            <a href="#features" className="hover:text-ink transition-colors">
              Features
            </a>
            <a href="#workspace" className="hover:text-ink transition-colors">
              Workspace
            </a>
            <a href="#how" className="hover:text-ink transition-colors">
              How it works
            </a>
            <Link
              href={signedIn ? '/dashboard' : '/login'}
              className="text-primary font-semibold hover:underline underline-offset-4 transition-colors"
            >
              {signedIn ? 'Dashboard' : 'Sign in'}
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
