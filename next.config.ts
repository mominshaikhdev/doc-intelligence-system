import type { NextConfig } from "next";

const localBackendUrl = process.env.LOCAL_BACKEND_URL || "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  async rewrites() {
    // On Vercel, vercel.json routes /api/v1/* directly to the Python serverless function (/api/index.py).
    if (process.env.VERCEL) {
      return [];
    }
    return [
      {
        source: "/api/v1/:path*",
        destination: `${localBackendUrl}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;
