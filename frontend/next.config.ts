import type { NextConfig } from "next";
const config: NextConfig = {
  poweredByHeader: false,
  skipTrailingSlashRedirect: true,
  async rewrites() {
    const upstream = process.env.ICOMMAND_API_UPSTREAM || process.env.CEDAR_API_UPSTREAM || "http://127.0.0.1:8184";
    return [
      { source: "/api/:path*", destination: `${upstream}/api/:path*/` },
      { source: "/admin/:path*", destination: `${upstream}/admin/:path*/` },
      { source: "/static/:path*", destination: `${upstream}/static/:path*` }
    ];
  }
};
export default config;
