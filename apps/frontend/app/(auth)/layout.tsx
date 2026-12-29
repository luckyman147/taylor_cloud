import { LanguageProvider } from '@/lib/context/language-context';
import { BrandPanel } from './brand-panel';

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <LanguageProvider>
      <div className="grid min-h-dvh w-full bg-canvas lg:grid-cols-[1.1fr_1fr]">
        <BrandPanel />
        <main className="flex items-center justify-center px-6 py-12 sm:px-10">
          <div className="w-full max-w-[25rem] animate-in fade-in-0 slide-in-from-bottom-3 duration-500 fill-mode-both">
            {children}
          </div>
        </main>
      </div>
    </LanguageProvider>
  );
}
