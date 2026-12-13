import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "ATLAS",
  description: "Maritime spill forensics and source attribution (prototype)",
};

const PLANNED = ["Cases", "Evidence", "Reports"];

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="flex min-h-screen flex-col bg-slate-950 text-slate-100 antialiased">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 px-6 py-3">
          <div>
            <h1 className="text-lg font-semibold tracking-wide">ATLAS</h1>
            <p className="text-xs text-slate-400">Maritime Spill Forensics &amp; Source Attribution</p>
          </div>
          <nav aria-label="Primary">
            <ul className="flex gap-5 text-sm">
              <li aria-current="page">Overview</li>
              {PLANNED.map((item) => (
                <li key={item} className="text-slate-600" title="Not built yet">
                  {item}
                  <span className="sr-only"> (not built yet)</span>
                </li>
              ))}
            </ul>
          </nav>
        </header>
        <main className="flex flex-1 flex-col">{children}</main>
        <footer className="border-t border-slate-800 px-6 py-2 text-xs text-slate-500">
          Research prototype. Not an operational or legal attribution system.
        </footer>
      </body>
    </html>
  );
}
