import type { Metadata } from 'next';

import Hero from '@/components/home/hero';

export const metadata: Metadata = {
  title: 'Taylor — AI resume builder & job search workspace',
  description:
    'One master resume, infinite tailored versions. Tailor with AI, score for ATS, scrape jobs, track applications and practise interviews — all in one workspace.',
};

export default function LandingPage() {
  return <Hero />;
}
