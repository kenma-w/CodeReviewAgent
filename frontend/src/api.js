import { z } from "zod";
import { demoRequest } from "./demo.js";

export const demoMode =
  new URLSearchParams(window.location.search).get("demo") === "1" ||
  sessionStorage.getItem("cra_demo") === "1";
if (demoMode) sessionStorage.setItem("cra_demo", "1");
const base = import.meta.env.VITE_API_BASE ?? "/api/v1";
let csrf = "";
export const userSchema = z
  .object({ id: z.string(), username: z.string(), csrf_token: z.string() })
  .passthrough();
export const reposSchema = z.array(
  z.object({
    id: z.string(),
    owner: z.string(),
    name: z.string(),
    private: z.boolean(),
  }),
);
const runSchema = z
  .object({
    id: z.string(),
    status: z.string(),
    stage: z.string(),
    head_sha: z.string(),
  })
  .passthrough();
export const historySchema = z
  .object({ items: z.array(runSchema), has_more: z.boolean() })
  .passthrough();
export const detailSchema = runSchema
  .extend({
    summary: z.string().nullable(),
    coverage: z.record(z.string(), z.unknown()),
    files: z.array(
      z.object({
        path: z.string(),
        status: z.string(),
        reason: z.string().nullable(),
        context_lines: z
          .array(
            z.object({
              line: z.number(),
              text: z.string(),
              side: z.enum(["LEFT", "RIGHT"]).optional(),
            }),
          )
          .nullable()
          .optional(),
      }),
    ),
  })
  .passthrough();
export const findingsSchema = z.array(
  z
    .object({
      id: z.string(),
      file_path: z.string(),
      line_start: z.number(),
      line_end: z.number(),
      side: z.enum(["LEFT", "RIGHT"]),
      severity: z.enum(["critical", "high", "medium", "low"]),
      category: z.string(),
      title: z.string(),
      explanation: z.string(),
      recommendation: z.string(),
      confidence: z.number(),
    })
    .passthrough(),
);
export const prsSchema = z.array(
  z.object({
    number: z.number(),
    title: z.string(),
    draft: z.boolean(),
    head_sha: z.string(),
    author: z.string(),
  }),
);
export const prefsSchema = z.object({
  auto_review: z.boolean(),
  publish: z.boolean(),
  ignored_paths: z.array(z.string()),
  severity_threshold: z.enum(["critical", "high", "medium", "low"]),
  version: z.number(),
});

export async function read(path, schema = z.unknown(), options = {}) {
  let data;
  if (demoMode) data = await demoRequest(path, options);
  else {
    let response;
    try {
      response = await fetch(base + path, {
        credentials: "include",
        ...options,
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrf,
          ...options.headers,
        },
      });
    } catch {
      throw new Error(
        "Cannot reach the backend. Check that it is running, then retry.",
      );
    }
    if (response.status === 204) return null;
    data = await response.json().catch(() => null);
    if (!response.ok) {
      const error = new Error(
        data?.error?.message ?? `Request failed (${response.status}).`,
      );
      error.status = response.status;
      throw error;
    }
  }
  const parsed = schema.safeParse(data);
  if (!parsed.success)
    throw new Error(
      "The server returned an unexpected response. Please retry.",
    );
  return parsed.data;
}
export const me = async () => {
  const user = await read("/me", userSchema);
  csrf = user.csrf_token;
  return user;
};
export const write = (path, data, method = "POST") =>
  read(path, z.unknown(), { method, body: JSON.stringify(data ?? {}) });
export const active = (status) => ["queued", "running"].includes(status);
export const polling = (query) =>
  active(query.state.data?.status) ||
  ["queued", "preparing", "publishing", "reconciling"].includes(
    query.state.data?.publication?.status,
  )
    ? 3000
    : false;
export function startDemo() {
  sessionStorage.setItem("cra_demo", "1");
  window.location.assign("/?demo=1");
}
export function exitDemo() {
  sessionStorage.removeItem("cra_demo");
  window.location.assign("/");
}
