import type { Metadata } from "next";
import Link from "next/link";

import { SystemStatusBar } from "@/components/system-status";
import { ValidationBanner } from "@/components/validation-banner";

import "./globals.css";

export const metadata: Metadata = {
  title: "ATLAS",
  description: "Maritime spill forensics and source attribution (prototype)",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="flex min-h-screen flex-col bg-ink text-slate-100 antialiased lg:h-screen lg:overflow-hidden">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-gradient-to-r from-[#081428] via-panel to-[#081428] px-4 py-2">
          <div className="flex items-center gap-3">
            <svg aria-hidden viewBox="0 0 24 24" className="h-7 w-7 text-cyan-400" fill="none" stroke="currentColor" strokeWidth="1.6">
              <circle cx="12" cy="12" r="9.5" />
              <path d="M2.5 12h19M12 2.5c3 3 3 16 0 19M12 2.5c-3 3-3 16 0 19" opacity="0.55" />
              <path d="M6 15c2-1.6 4-1.6 6 0s4 1.6 6 0" strokeWidth="2" />
            </svg>
            <div>
              <h1 className="text-base font-semibold leading-tight tracking-[0.22em]">ATLAS</h1>
              <p className="text-[11px] leading-tight text-muted">Maritime Spill Forensics &amp; Source Attribution</p>
            </div>
            <span className="rounded-full border border-amber-800/70 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-amber-300">Research prototype</span>
          </div>
          <nav aria-label="Primary" className="text-xs">
            <Link href="/" aria-current="page" className="border-b-2 border-cyan-400 pb-0.5 text-slate-100">Investigation workspace</Link>
          </nav>
          <ValidationBanner />
          <SystemStatusBar />
        </header>
        <main className="flex min-h-0 flex-1 flex-col">{children}</main>
        <footer className="border-t border-line bg-panel px-4 py-1 text-[11px] text-muted">
          Research prototype. Scores are compatibility indices, not probabilities. Not an operational
          or legal attribution system.
        </footer>
      </body>
    </html>
  );
}
