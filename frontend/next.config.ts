import type { NextConfig } from "next";
const config: NextConfig = {
  // Compile standalone runtime on GitHub; never install/build Next.js on the shared VPS.
  output: "standalone",
  poweredByHeader: false,
  skipTrailingSlashRedirect: true,
  async headers() {
    return [
      { source: "/join", headers: [
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "Cache-Control", value: "no-store, private" },
        { key: "X-Robots-Tag", value: "noindex, nofollow" },
      ]},
    ];
  },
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
