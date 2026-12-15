"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { SystemStatusBar } from "@/components/system-status";
import { ValidationBanner } from "@/components/validation-banner";

const LINKS = [
  { href: "/", label: "Overview" },
  { href: "/detection", label: "Detection" },
  { href: "/investigation", label: "Investigation" },
  { href: "/reports", label: "Reports" },
];

function Mark() {
  return (
    <svg aria-hidden viewBox="0 0 32 32" className="h-8 w-8 shrink-0" fill="none">
      <circle cx="16" cy="16" r="14" stroke="#38bdf8" strokeWidth="1.8" />
      <path d="M2.5 16h27M16 2c4.5 4.2 4.5 23.8 0 28M16 2c-4.5 4.2-4.5 23.8 0 28" stroke="#38bdf8" strokeWidth="1.1" opacity="0.5" />
      <path d="M7 20.5c3-2.4 6-2.4 9 0s6 2.4 9 0" stroke="#e0f2fe" strokeWidth="2.2" strokeLinecap="round" />
    </svg>
  );
}

/** One compact row: wordmark, navigation, research status. Health shows as two small dots. */
export function AppHeader() {
  const path = usePathname();
  const research = path.startsWith("/research");
  return (
    <header className="border-b border-[#0a1a30] bg-[#0b1f3a] px-5 text-slate-100">
      <div className="mx-auto flex min-h-14 max-w-[1800px] min-w-0 flex-wrap items-center gap-x-6 gap-y-1 py-1.5">
        <Link href="/" aria-label="ATLAS home" className="flex items-center gap-2.5">
          <Mark />
          <span className="leading-none">
            <h1 className="block font-display text-[1.35rem] font-extrabold tracking-[0.04em] text-white">ATLAS</h1>
            <span className="mt-0.5 hidden text-[11px] font-medium text-sky-200/70 md:block">Maritime spill intelligence</span>
          </span>
        </Link>
        <nav aria-label="Primary" className="order-3 flex w-full flex-wrap items-center gap-1 text-sm font-medium md:order-none md:w-auto md:flex-1">
          {LINKS.map(({ href, label }) => {
            const active = href === "/" ? path === "/" : path.startsWith(href);
            return (
              <Link key={href} href={href} aria-current={active ? "page" : undefined}
                className={`whitespace-nowrap rounded-md px-3 py-1.5 transition-colors ${active ? "bg-white/12 text-white" : "text-slate-300 hover:bg-white/8 hover:text-white"}`}>
                {label}
              </Link>
            );
          })}
          <Link href="/research" aria-current={research ? "page" : undefined} data-testid="mode-switch"
            title="Every scientific control: detector configuration, bands, seed, scores and sensitivity"
            className={`ml-2 whitespace-nowrap rounded-md border px-2.5 py-1 text-xs font-semibold transition-colors ${research ? "border-amber-300/60 bg-amber-300/15 text-amber-100" : "border-white/25 text-slate-300 hover:border-white/50 hover:text-white"}`}>
            Research mode
          </Link>
        </nav>
        <div className="ml-auto flex items-center gap-3">
          <ValidationBanner research={research} />
          <SystemStatusBar />
        </div>
      </div>
    </header>
  );
}
