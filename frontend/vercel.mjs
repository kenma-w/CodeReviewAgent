const rawOrigin = process.env.RAILWAY_API_ORIGIN;
if (!rawOrigin) throw new Error("Set RAILWAY_API_ORIGIN to the Railway API HTTPS origin.");
const origin = new URL(rawOrigin);
if (
  origin.protocol !== "https:" ||
  origin.username ||
  origin.password ||
  origin.search ||
  origin.hash ||
  origin.pathname !== "/"
) {
  throw new Error("RAILWAY_API_ORIGIN must be an HTTPS origin without a path or credentials.");
}
if (process.env.VITE_API_BASE && process.env.VITE_API_BASE !== "/api/v1") {
  throw new Error("Keep VITE_API_BASE=/api/v1 so login uses the Vercel API proxy.");
}

export const config = {
  framework: "vite",
  installCommand: "npm ci",
  buildCommand: "npm run build",
  outputDirectory: "dist",
  rewrites: [
    { source: "/api/:path*", destination: `${origin.origin}/api/:path*` },
    { source: "/repositories", destination: "/index.html" },
    { source: "/repositories/:path*", destination: "/index.html" },
    { source: "/reviews/:path*", destination: "/index.html" },
    { source: "/account", destination: "/index.html" },
  ],
  headers: [
    {
      source: "/api/:path*",
      headers: [{ key: "Cache-Control", value: "private, no-store" }],
    },
    {
      source: "/(.*)",
      headers: [
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      ],
    },
  ],
};
