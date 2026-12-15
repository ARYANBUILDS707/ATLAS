import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Browser tests build elsewhere, so they never disturb a running server's .next directory.
  distDir: process.env.ATLAS_NEXT_DIST || ".next",
  // Stop Next from writing AGENTS.md; repository rules live in the root CLAUDE.md.
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default nextConfig;
