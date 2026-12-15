"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Overview" },
  { href: "/detection", label: "Detection" },
  { href: "/investigation", label: "Investigation" },
  { href: "/reports", label: "Reports" },
];

export function NavLinks() {
  const path = usePathname();
  const research = path.startsWith("/research");
  return (
    <nav aria-label="Primary" className="flex min-w-0 max-w-full flex-wrap items-center gap-1 text-sm">
      {LINKS.map(({ href, label }) => {
        const active = href === "/" ? path === "/" : path.startsWith(href);
        return (
          <Link key={href} href={href} aria-current={active ? "page" : undefined}
            className={`rounded-md px-3 py-1.5 transition-colors ${active ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5 hover:text-white"}`}>
            {label}
          </Link>
        );
      })}
      <span aria-hidden className="mx-2 h-5 w-px bg-white/15" />
      <Link href="/research" aria-current={research ? "page" : undefined} data-testid="mode-switch"
        title="Every scientific control: detector configuration, bands, seed, scores and sensitivity"
        className={`rounded-md px-3 py-1.5 text-xs font-medium ring-1 transition-colors ${research ? "bg-amber-400/15 text-amber-200 ring-amber-400/40" : "text-slate-300 ring-white/20 hover:text-white"}`}>
        {research ? "Research mode" : "Research mode ↗"}
      </Link>
    </nav>
  );
}
