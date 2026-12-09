import { afterEach, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

it("keeps API requests on the frontend origin and preserves dashboard deep links", async () => {
  vi.stubEnv("RAILWAY_API_ORIGIN", "https://example.up.railway.app/");
  vi.stubEnv("VITE_API_BASE", "/api/v1");
  const { config } = await import("../vercel.mjs");
  expect(config.rewrites[0]).toEqual({
    source: "/api/:path*",
    destination: "https://example.up.railway.app/api/:path*",
  });
  expect(config.rewrites).toContainEqual({
    source: "/reviews/:path*",
    destination: "/index.html",
  });
  expect(config.headers[0].headers).toContainEqual({
    key: "Cache-Control",
    value: "private, no-store",
  });
});

it.each([
  "",
  "http://example.up.railway.app",
  "https://user:secret@example.up.railway.app",
  "https://example.up.railway.app/api/v1",
  "https://example.up.railway.app?token=secret",
])("rejects an invalid backend origin (%s)", async (origin) => {
  vi.stubEnv("RAILWAY_API_ORIGIN", origin);
  await expect(import("../vercel.mjs")).rejects.toThrow();
});

it("rejects bypassing the cookie proxy", async () => {
  vi.stubEnv("RAILWAY_API_ORIGIN", "https://example.up.railway.app");
  vi.stubEnv("VITE_API_BASE", "https://example.up.railway.app/api/v1");
  await expect(import("../vercel.mjs")).rejects.toThrow("VITE_API_BASE");
});
