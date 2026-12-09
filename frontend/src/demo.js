// Explicitly simulated data. No network calls or credentials are used.
const repository = {
  id: "demo-repo",
  owner: "octocat",
  name: "review-playground",
  private: true,
};
const prefs = {
  auto_review: false,
  publish: false,
  severity_threshold: "medium",
  ignored_paths: ["dist/**", "**/*.min.js"],
  version: 1,
};
const finding = {
  id: "demo-finding",
  file_path: "helpers/average.py",
  line_start: 3,
  line_end: 3,
  side: "RIGHT",
  severity: "medium",
  category: "correctness",
  title: "Empty input causes division by zero",
  explanation:
    "The documented empty-input case reaches len(values) == 0 and raises ZeroDivisionError.",
  recommendation:
    "Return 0.0 when the input list is empty before computing the mean.",
  confidence: 0.95,
};
const runs = [
  {
    id: "demo-review",
    repository_id: repository.id,
    repository: "octocat/review-playground",
    pr_number: 4,
    title: "Add the average helper",
    status: "completed",
    stage: "finished",
    head_sha: "f0cb39fccd8e95167c98e90a29ff435da6d48e96",
    created_at: new Date().toISOString(),
  },
];
const born = {};
export async function demoRequest(path, options = {}) {
  const method = options.method ?? "GET";
  if (path === "/me")
    return {
      id: "demo-user",
      username: "octocat",
      github_user_id: 1,
      csrf_token: "demo-csrf",
    };
  if (path === "/runtime")
    return {
      analysis_enabled: true,
      github_install_url: "https://github.com/apps",
    };
  if (path === "/auth/logout") return null;
  if (path === "/repositories") return [repository];
  if (path === "/installations")
    return [{ id: "demo-install", owner: "octocat", active: true }];
  if (path.endsWith("/settings")) {
    if (method === "PATCH")
      Object.assign(prefs, JSON.parse(options.body), {
        version: prefs.version + 1,
      });
    return { ...prefs };
  }
  if (path.endsWith("/pull-requests"))
    return [
      {
        number: 4,
        title: "Add the average helper",
        draft: false,
        head_sha: runs[0].head_sha,
        author: "octocat",
      },
    ];
  if (method === "POST" && path.endsWith("/reviews")) {
    const run = {
      ...runs[0],
      id: `demo-${Date.now()}`,
      status: "queued",
      stage: "queued",
    };
    born[run.id] = Date.now();
    runs.unshift(run);
    return { id: run.id, status_url: `/api/v1/reviews/${run.id}` };
  }
  for (const run of runs)
    if (born[run.id]) {
      const elapsed = Date.now() - born[run.id];
      run.status =
        elapsed < 2500 ? "queued" : elapsed < 6500 ? "running" : "completed";
      run.stage =
        run.status === "running"
          ? "analysing_files"
          : run.status === "completed"
            ? "finished"
            : "queued";
    }
  if (path.startsWith("/reviews?") || path === "/reviews")
    return { items: [...runs], has_more: false };
  if (path.endsWith("/feedback")) {
    finding.feedback = JSON.parse(options.body).verdict;
    return { verdict: finding.feedback };
  }
  if (path.endsWith("/publish")) {
    const run = runs.find((v) => v.id === path.split("/")[2]);
    if (run) run.publication = { status: "simulated" };
    return { status: "simulated" };
  }
  if (path.endsWith("/findings")) {
    const run = runs.find((v) => v.id === path.split("/")[2]);
    return run?.status === "completed" ? [finding] : [];
  }
  if (path.startsWith("/reviews/")) {
    const run = runs.find((v) => v.id === path.split("/")[2]) ?? runs[0];
    return {
      ...run,
      author: "octocat",
      base_sha: "b".repeat(40),
      github_url: "https://github.com/octocat/Hello-World",
      outdated: false,
      model: "Simulated provider",
      attempt: 1,
      summary:
        run.status === "completed"
          ? "One file was analysed. The empty-input contract has a correctness defect."
          : "Simulated review in progress.",
      coverage: {
        files_total: 1,
        analysed: run.status === "completed" ? 1 : 0,
        skipped: 0,
        failed: 0,
        complete: run.status === "completed",
      },
      publication: run.publication ?? { status: "not_requested" },
      token_usage: { input_tokens: 0, output_tokens: 0 },
      error: null,
      files: [
        {
          path: finding.file_path,
          status: "analysed",
          reason: null,
          context_lines: [
            { line: 1, text: "def average(values: list[float]) -> float:" },
            {
              line: 2,
              text: '    """Return the mean, or 0.0 for empty input."""',
            },
            { line: 3, text: "    return sum(values) / len(values)" },
          ],
        },
      ],
    };
  }
  throw new Error("This action is unavailable in the demo.");
}
