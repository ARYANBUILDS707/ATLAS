import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Stop Next from writing AGENTS.md; repository rules live in the root CLAUDE.md.
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default nextConfig;
