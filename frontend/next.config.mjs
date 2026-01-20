/** @type {import('next').NextConfig} */
const securityHeaders = [
  {
    key: "X-Content-Type-Options",
    value: "nosniff",
  },
  {
    key: "X-Frame-Options",
    value: "DENY",
  },
  {
    key: "X-XSS-Protection",
    value: "1; mode=block",
  },
  {
    key: "Referrer-Policy",
    value: "strict-origin-when-cross-origin",
  },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=()",
  },
];

const nextConfig = {
  // Enable standalone output for Cloudflare Pages compatibility
  output: "standalone",

  async headers() {
    return [
      {
        // Apply security headers to all routes
        source: "/:path*",
        headers: securityHeaders,
      },
    ];
  },

  async rewrites() {
    // Only apply rewrites in development - in production, use environment-based API URL
    const backendUrl = process.env.BACKEND_URL || "http://127.0.0.1:5000";
    return [
      {
        // Proxy API routes to Flask backend, but NOT auth routes
        source: "/api/analytics",
        destination: `${backendUrl}/api/analytics`,
      },
      {
        source: "/api/track",
        destination: `${backendUrl}/track`,
      },
      {
        source: "/api/log/time",
        destination: `${backendUrl}/log/time`,
      },
    ];
  },
};

export default nextConfig;
