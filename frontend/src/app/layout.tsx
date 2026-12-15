import type { Metadata } from "next";
import localFont from "next/font/local";

import { AppHeader } from "@/components/app-header";

import "./globals.css";

// Bundled variable fonts (SIL OFL, see src/fonts/README.md): no runtime font service.
const inter = localFont({
  src: "../fonts/Inter-latin-variable.woff2", variable: "--font-inter", display: "swap", weight: "100 900",
});
const manrope = localFont({
  src: "../fonts/Manrope-latin-variable.woff2", variable: "--font-manrope", display: "swap", weight: "200 800",
});

export const metadata: Metadata = {
  title: "ATLAS",
  description: "Maritime oil-spill detection and source investigation (research prototype)",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${inter.variable} ${manrope.variable}`}>
      <body className="flex min-h-screen flex-col bg-ink text-slate-100 antialiased lg:h-screen lg:overflow-hidden">
        <AppHeader />
        <main className="flex min-h-0 flex-1 flex-col">{children}</main>
      </body>
    </html>
  );
}
