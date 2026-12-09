import { useState } from "react";
import {
  BrowserRouter,
  Link,
  NavLink,
  Route,
  Routes,
  useNavigate,
  useParams,
} from "react-router-dom";
import {
  QueryClient,
  QueryClientProvider,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  GitPullRequest,
  ShieldCheck,
  GitBranch,
  ExternalLink,
  CheckCircle2,
  Clock3,
  AlertCircle,
  Search,
  ArrowRight,
  Settings2,
  LogOut,
} from "lucide-react";
import * as api from "./api.js";
import styles from "./Dashboard.module.css";

const label = (value) => (value ?? "").replaceAll("_", " ");
const formatDate = (value) => (value ? new Date(value).toLocaleString() : "");
const short = (value) => value?.slice(0, 7);
const gh = (value) => {
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.hostname === "github.com"
      ? value
      : "#";
  } catch {
    return "#";
  }
};

export function Status({ value }) {
  return (
    <span className={`${styles.badge} ${styles[value] ?? ""}`}>
      {api.active(value) ? (
        <Clock3 size={13} />
      ) : value === "completed" ? (
        <CheckCircle2 size={13} />
      ) : null}
      {label(value)}
    </span>
  );
}
function State({ query, empty, children }) {
  if (query.isPending)
    return (
      <div className={styles.state} role="status">
        Loading…
      </div>
    );
  if (query.error)
    return (
      <div className={styles.state} role="alert">
        <AlertCircle size={20} />
        <p>
          {query.error.status === 403
            ? "You no longer have permission to view this content."
            : query.error.message}
        </p>
        <button onClick={() => query.refetch()}>Retry</button>
      </div>
    );
  if (empty) return <div className={styles.state}>{empty}</div>;
  return children;
}
function Notice({ mutation }) {
  return mutation.error ? (
    <p className={styles.error} role="alert">
      {mutation.error.message}
    </p>
  ) : mutation.isSuccess ? (
    <p className={styles.success} role="status">
      Saved successfully.
    </p>
  ) : null;
}
function RunList({ runs }) {
  return (
    <div className={styles.list}>
      {runs.map((run) => (
        <Link className={styles.run} key={run.id} to={`/reviews/${run.id}`}>
          <GitPullRequest size={20} className={styles.accent} />
          <div className={styles.grow}>
            <strong>{run.title || "Pull request review"}</strong>
            <p>
              {run.repository} #{run.pr_number} ·{" "}
              <code>{short(run.head_sha)}</code> · {formatDate(run.created_at)}
            </p>
          </div>
          <Status value={run.status} />
          <ArrowRight size={16} />
        </Link>
      ))}
    </div>
  );
}

function SignIn({ error }) {
  return (
    <main className={styles.signin}>
      <GitPullRequest size={42} />
      <h1>
        A thoughtful first review
        <br />
        for every pull request.
      </h1>
      <p>
        Find actionable bugs, understand their impact, and keep human reviewers
        in control.
      </p>
      <div className={styles.box}>
        <ShieldCheck size={24} />
        <h2>Connect your GitHub account</h2>
        <p>
          Review Python and JavaScript/TypeScript changes in your selected
          repositories. Selected code context is sent to Claude when live
          analysis is enabled.
        </p>
        <a
          className={styles.primary}
          href={`${import.meta.env.VITE_API_BASE ?? "/api/v1"}/auth/github/start`}
        >
          Sign in with GitHub <ArrowRight size={16} />
        </a>
        <button className={styles.wide} onClick={api.startDemo}>
          Explore the offline demo
        </button>
        {error && (
          <p role="alert" className={styles.error}>
            {error}
          </p>
        )}
      </div>
      <small>No automatic fixes, approvals, or merges.</small>
    </main>
  );
}

function Dashboard() {
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: ["history", offset],
    queryFn: () =>
      api.read(`/reviews?offset=${offset}&limit=30`, api.historySchema),
    refetchInterval: (q) =>
      q.state.data?.items.some((v) => api.active(v.status)) ? 3000 : false,
  });
  const runs = query.data?.items ?? [];
  return (
    <>
      <div className={styles.heading}>
        <div>
          <h1>Review activity</h1>
          <p>Your recent pull request reviews, from queue to findings.</p>
        </div>
        <Link className={styles.primary} to="/repositories">
          Browse repositories <ArrowRight size={16} />
        </Link>
      </div>
      <div className={styles.metrics}>
        {[
          ["Active reviews", runs.filter((v) => api.active(v.status)).length],
          [
            "Completed",
            runs.filter((v) => ["completed", "partial"].includes(v.status))
              .length,
          ],
          ["Need attention", runs.filter((v) => v.status === "failed").length],
        ].map(([title, count]) => (
          <div className={styles.box} key={title}>
            <span>{title}</span>
            <strong>{count}</strong>
            <small>In this activity page</small>
          </div>
        ))}
      </div>
      <section className={styles.box}>
        <div className={styles.boxHeader}>
          <h2>
            <GitPullRequest size={17} /> Recent runs
          </h2>
          <button onClick={() => query.refetch()}>Refresh</button>
        </div>
        {query.data?.severity_counts && (
          <div className={styles.boxBody}>
            Findings in these runs:{" "}
            {Object.entries(query.data.severity_counts).map(
              ([severity, count]) => (
                <span className={styles.badge} key={severity}>
                  {count} {severity}
                </span>
              ),
            )}
          </div>
        )}
        <State
          query={query}
          empty={
            runs.length === 0 && (
              <>
                <h3>No reviews yet</h3>
                <p>
                  Choose a repository and an open PR to start your first review.
                </p>
                <Link to="/repositories">View repositories →</Link>
              </>
            )
          }
        >
          <RunList runs={runs} />
        </State>
      </section>
      <div className={styles.pagination}>
        <button
          disabled={offset === 0}
          onClick={() => setOffset(Math.max(0, offset - 30))}
        >
          Previous
        </button>
        <button
          disabled={!query.data?.has_more}
          onClick={() => setOffset(offset + 30)}
        >
          Next
        </button>
      </div>
    </>
  );
}

function Repositories({ runtime }) {
  const query = useQuery({
    queryKey: ["repositories"],
    queryFn: () => api.read("/repositories", api.reposSchema),
  });
  const [search, setSearch] = useState("");
  const items = (query.data ?? []).filter((v) =>
    `${v.owner}/${v.name}`.toLowerCase().includes(search.toLowerCase()),
  );
  return (
    <>
      <div className={styles.heading}>
        <div>
          <h1>Repositories</h1>
          <p>Personal repositories connected through your GitHub App.</p>
        </div>
        <a className={styles.primary} href={gh(runtime?.github_install_url)}>
          Install GitHub App <ExternalLink size={15} />
        </a>
      </div>
      <div className={styles.toolbar}>
        <label className={styles.search}>
          <Search size={16} />
          <input
            aria-label="Search repositories"
            placeholder="Find a repository…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        <button onClick={() => query.refetch()}>Refresh connections</button>
      </div>
      <section className={styles.box}>
        <State
          query={query}
          empty={
            items.length === 0 && (
              <>
                <h3>
                  {search
                    ? "No matching repositories"
                    : "Connect your first repository"}
                </h3>
                <p>
                  Install the GitHub App on selected personal repositories, then
                  refresh connections.
                </p>
              </>
            )
          }
        >
          <div className={styles.list}>
            {items.map((repo) => (
              <div className={styles.run} key={repo.id}>
                <GitBranch size={20} />
                <div className={styles.grow}>
                  <Link to={`/repositories/${repo.id}`}>
                    <strong>
                      {repo.owner} / {repo.name}
                    </strong>
                  </Link>
                  <p>Connected · Personal repository</p>
                </div>
                <span className={styles.badge}>
                  {repo.private ? "Private" : "Public"}
                </span>
                <Link
                  to={`/repositories/${repo.id}/settings`}
                  aria-label={`Settings for ${repo.name}`}
                >
                  <Settings2 size={18} />
                </Link>
              </div>
            ))}
          </div>
        </State>
      </section>
    </>
  );
}

function Repository({ runtime }) {
  const { id } = useParams(),
    navigate = useNavigate();
  const repos = useQuery({
    queryKey: ["repositories"],
    queryFn: () => api.read("/repositories", api.reposSchema),
  });
  const repo = repos.data?.find((v) => v.id === id);
  const query = useQuery({
    queryKey: ["prs", id],
    queryFn: () => api.read(`/repositories/${id}/pull-requests`, api.prsSchema),
  });
  const mutation = useMutation({
    mutationFn: (number) =>
      api.write(`/repositories/${id}/pull-requests/${number}/reviews`),
    onSuccess: (run) => navigate(`/reviews/${run.id}`),
  });
  return (
    <>
      <Link to="/repositories">← Repositories</Link>
      <div className={styles.heading}>
        <div>
          <h1>
            <GitBranch size={25} />{" "}
            {repo ? `${repo.owner} / ${repo.name}` : "Repository"}
          </h1>
          <p>Select an open pull request to request a review.</p>
        </div>
        <Link className={styles.button} to={`/repositories/${id}/settings`}>
          <Settings2 size={15} /> Review settings
        </Link>
      </div>
      <p className={styles.disclosure}>
        Selected code context is sent to Claude when you request a live review.
      </p>
      <Notice mutation={mutation} />
      <section className={styles.box}>
        <div className={styles.boxHeader}>
          <h2>Open pull requests</h2>
          <button onClick={() => query.refetch()}>Refresh</button>
        </div>
        <State
          query={query}
          empty={
            query.data?.length === 0 && (
              <>
                <h3>No open pull requests</h3>
                <p>Open a pull request on GitHub, then refresh this list.</p>
              </>
            )
          }
        >
          <div className={styles.list}>
            {query.data?.map((pr) => (
              <div className={styles.run} key={pr.number}>
                <GitPullRequest size={20} />
                <div className={styles.grow}>
                  <strong>{pr.title}</strong>
                  <p>
                    #{pr.number} · {pr.author} ·{" "}
                    <code>{short(pr.head_sha)}</code>
                    {pr.draft && " · Draft"}
                  </p>
                </div>
                <button
                  className={styles.primary}
                  disabled={
                    !runtime?.analysis_enabled || pr.draft || mutation.isPending
                  }
                  onClick={() => mutation.mutate(pr.number)}
                >
                  Review PR
                </button>
              </div>
            ))}
          </div>
        </State>
      </section>
    </>
  );
}

function Finding({ finding, run }) {
  const [verdict, setVerdict] = useState(finding.feedback ?? "");
  const mutation = useMutation({
    mutationFn: (value) =>
      api.write(`/findings/${finding.id}/feedback`, { verdict: value }),
    onSuccess: (result) => setVerdict(result.verdict),
  });
  return (
    <article className={styles.finding}>
      <div className={styles.findingHeader}>
        <Status value={finding.severity} />
        <span>{label(finding.category)}</span>
        <code>
          L{finding.line_start}
          {finding.line_end !== finding.line_start &&
            `–${finding.line_end}`} · {finding.side}
        </code>
      </div>
      <h3>{finding.title}</h3>
      <a
        href={gh(
          `https://github.com/${run.repository}/blob/${finding.side === "LEFT" ? run.base_sha : run.head_sha}/${finding.file_path.split("/").map(encodeURIComponent).join("/")}#L${finding.line_start}-L${finding.line_end}`,
        )}
      >
        View source at reviewed commit <ExternalLink size={12} />
      </a>
      <p>{finding.explanation}</p>
      <div className={styles.recommendation}>
        <strong>Recommendation</strong>
        <p>{finding.recommendation}</p>
      </div>
      <div className={styles.feedback}>
        <span>Was this finding useful?</span>
        {["helpful", "incorrect"].map((value) => (
          <button
            key={value}
            aria-pressed={verdict === value}
            disabled={mutation.isPending}
            onClick={() => mutation.mutate(value)}
          >
            {label(value)}
          </button>
        ))}
      </div>
      <Notice mutation={mutation} />
    </article>
  );
}

function Review({ runtime }) {
  const { id } = useParams(),
    navigate = useNavigate(),
    client = useQueryClient();
  const query = useQuery({
    queryKey: ["review", id],
    queryFn: () => api.read(`/reviews/${id}`, api.detailSchema),
    refetchInterval: api.polling,
  });
  const findings = useQuery({
    queryKey: ["findings", id, query.data?.status],
    queryFn: () => api.read(`/reviews/${id}/findings`, api.findingsSchema),
    enabled: Boolean(query.data),
  });
  const [severity, setSeverity] = useState("all"),
    [category, setCategory] = useState("all");
  const run = query.data;
  const rerun = useMutation({
    mutationFn: () =>
      api.write(
        `/repositories/${run.repository_id}/pull-requests/${run.pr_number}/reviews`,
      ),
    onSuccess: (result) => navigate(`/reviews/${result.id}`),
  });
  const publish = useMutation({
    mutationFn: () => api.write(`/reviews/${id}/publish`),
    onSuccess: () => client.invalidateQueries({ queryKey: ["review", id] }),
  });
  const items = (findings.data ?? []).filter(
    (v) =>
      (severity === "all" || v.severity === severity) &&
      (category === "all" || v.category === category),
  );
  const paths = [...new Set(items.map((v) => v.file_path))];
  return (
    <State query={query}>
      {run && (
        <>
          <Link to="/">← Review activity</Link>
          <div className={styles.heading}>
            <div>
              <p className={styles.eyebrow}>
                {run.repository} · #{run.pr_number}
              </p>
              <h1>{run.title || "Pull request review"}</h1>
              <p>
                <code>{short(run.head_sha)}</code> · {run.model} · Attempt{" "}
                {run.attempt}
                {run.author && ` · by ${run.author}`}
              </p>
            </div>
            <div className={styles.actions}>
              <a className={styles.button} href={gh(run.github_url)}>
                View on GitHub <ExternalLink size={14} />
              </a>
              <button
                disabled={!runtime?.analysis_enabled || rerun.isPending}
                onClick={() => rerun.mutate()}
              >
                Rerun review
              </button>
            </div>
          </div>
          <div className={styles.stage}>
            <Status value={run.status} />
            <span>{label(run.stage)}</span>
            <button
              onClick={() => {
                query.refetch();
                findings.refetch();
              }}
            >
              Refresh
            </button>
          </div>
          {run.outdated && (
            <div className={styles.warning}>
              This review is outdated. The pull request has changed.
            </div>
          )}
          {!run.coverage.complete && (
            <div className={styles.warning}>
              Coverage is incomplete. Check skipped and failed files before
              relying on these results.
            </div>
          )}
          {run.error && (
            <p className={styles.error} role="alert">
              Review error: {label(run.error)}
            </p>
          )}
          <Notice mutation={rerun} />
          <section className={styles.box}>
            <div className={styles.boxHeader}>
              <h2>Review summary</h2>
              <Status value={run.publication?.status ?? "not_requested"} />
            </div>
            <div className={styles.boxBody}>
              <p>{run.summary || "The review is waiting for processing."}</p>
              <div className={styles.coverage}>
                {["analysed", "skipped", "failed"].map((key) => (
                  <span key={key}>
                    <strong>{run.coverage[key] ?? 0}</strong> files {key}
                  </span>
                ))}
              </div>
              {["completed", "partial"].includes(run.status) && (
                <button
                  disabled={
                    publish.isPending ||
                    run.outdated ||
                    [
                      "queued",
                      "preparing",
                      "publishing",
                      "reconciling",
                      "published",
                    ].includes(run.publication?.status)
                  }
                  onClick={() => publish.mutate()}
                >
                  {run.publication?.status === "uncertain"
                    ? "Check publication on GitHub"
                    : "Publish review to GitHub"}
                </button>
              )}
              <Notice mutation={publish} />
              {run.publication?.error && (
                <p role="alert" className={styles.error}>
                  Publication: {label(run.publication.error)}
                </p>
              )}
            </div>
          </section>
          <div className={styles.toolbar}>
            <h2>
              Findings <span className={styles.badge}>{items.length}</span>
            </h2>
            <label>
              Severity{" "}
              <select
                value={severity}
                onChange={(e) => setSeverity(e.target.value)}
              >
                {["all", "critical", "high", "medium", "low"].map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
            <label>
              Category{" "}
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
              >
                {[
                  "all",
                  "correctness",
                  "security",
                  "performance",
                  "reliability",
                  "maintainability",
                ].map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
          </div>
          <State
            query={findings}
            empty={
              items.length === 0 && (
                <>
                  <h3>
                    {api.active(run.status)
                      ? "Review in progress"
                      : "No matching findings"}
                  </h3>
                  <p>
                    {run.coverage.complete
                      ? "No findings match the current filters."
                      : "No findings does not establish a clean review when coverage is incomplete."}
                  </p>
                </>
              )
            }
          >
            {paths.map((path) => {
              const file = run.files.find((v) => v.path === path);
              return (
                <section className={styles.box} key={path}>
                  <div className={styles.boxHeader}>
                    <code>{path}</code>
                  </div>
                  {file?.context_lines?.length ? (
                    <>
                      <p className={styles.boxBody}>
                        Context from{" "}
                        {file.context_lines[0]?.side === "LEFT"
                          ? "base"
                          : "head"}{" "}
                        commit{" "}
                        <code>
                          {short(
                            file.context_lines[0]?.side === "LEFT"
                              ? run.base_sha
                              : run.head_sha,
                          )}
                        </code>
                      </p>
                      <div className={styles.code}>
                        {file.context_lines.map((line) => (
                          <div key={line.line}>
                            <span>{line.line}</span>
                            <code>{line.text}</code>
                          </div>
                        ))}
                      </div>
                    </>
                  ) : (
                    <p className={styles.boxBody}>
                      Source snippet unavailable or expired. View the exact
                      commit on GitHub.
                    </p>
                  )}
                  {items
                    .filter((v) => v.file_path === path)
                    .map((v) => (
                      <Finding key={v.id} finding={v} run={run} />
                    ))}
                </section>
              );
            })}
          </State>
          <section className={styles.box}>
            <div className={styles.boxHeader}>
              <h2>File coverage</h2>
            </div>
            {run.files.map((file) => (
              <div key={file.path} className={styles.run}>
                <code className={styles.grow}>{file.path}</code>
                <span>{label(file.reason)}</span>
                <Status value={file.status} />
              </div>
            ))}
            {run.files.length === 0 && (
              <p className={styles.boxBody}>
                No files have been processed yet.
              </p>
            )}
          </section>
        </>
      )}
    </State>
  );
}

function Settings() {
  const { id } = useParams();
  const query = useQuery({
    queryKey: ["settings", id],
    queryFn: () => api.read(`/repositories/${id}/settings`, api.prefsSchema),
  });
  const [draft, setDraft] = useState(null);
  const value = draft ?? query.data;
  const mutation = useMutation({
    mutationFn: () => {
      const { version: _version, ...body } = value;
      body.ignored_paths = body.ignored_paths
        .map((v) => v.trim())
        .filter(Boolean);
      return api.write(`/repositories/${id}/settings`, body, "PATCH");
    },
  });
  return (
    <>
      <Link to={`/repositories/${id}`}>← Repository</Link>
      <div className={styles.heading}>
        <div>
          <h1>Review settings</h1>
          <p>
            Changes apply to subsequent reviews. Previous runs retain their
            configuration.
          </p>
        </div>
      </div>
      <State query={query}>
        {value && (
          <form
            className={`${styles.box} ${styles.form}`}
            onSubmit={(e) => {
              e.preventDefault();
              mutation.mutate();
            }}
          >
            <label className={styles.check}>
              <input
                type="checkbox"
                checked={value.auto_review}
                onChange={(e) =>
                  setDraft({ ...value, auto_review: e.target.checked })
                }
              />
              <span>
                <strong>Automatic reviews</strong>
                <small>
                  Review eligible PRs when opened, reopened, updated, or marked
                  ready.
                </small>
              </span>
            </label>
            <label className={styles.check}>
              <input
                type="checkbox"
                checked={value.publish}
                onChange={(e) =>
                  setDraft({ ...value, publish: e.target.checked })
                }
              />
              <span>
                <strong>Publish to GitHub</strong>
                <small>
                  Publish a COMMENT review after analysis. Approval and merging
                  remain manual.
                </small>
              </span>
            </label>
            <label>
              Minimum published severity
              <select
                value={value.severity_threshold}
                onChange={(e) =>
                  setDraft({ ...value, severity_threshold: e.target.value })
                }
              >
                {["critical", "high", "medium", "low"].map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
            <label>
              Ignored paths
              <textarea
                rows={6}
                placeholder={"dist/**\n**/*.min.js"}
                value={value.ignored_paths.join("\n")}
                onChange={(e) =>
                  setDraft({
                    ...value,
                    ignored_paths: e.target.value.split("\n"),
                  })
                }
              />
              <small>One repository glob pattern per line.</small>
            </label>
            <div>
              <button className={styles.primary} disabled={mutation.isPending}>
                {mutation.isPending ? "Saving…" : "Save settings"}
              </button>
            </div>
            <Notice mutation={mutation} />
          </form>
        )}
      </State>
    </>
  );
}

function Account({ user, runtime }) {
  const mutation = useMutation({
    mutationFn: () => api.write("/auth/logout"),
    onSuccess: () => window.location.assign("/"),
  });
  return (
    <>
      <div className={styles.heading}>
        <div>
          <h1>Your account</h1>
          <p>Manage your connected GitHub identity.</p>
        </div>
      </div>
      <section className={`${styles.box} ${styles.boxBody}`}>
        <h2>@{user.username}</h2>
        <p>
          Signed in with GitHub. Repository access is verified against your
          current installation permissions.
        </p>
        <button onClick={() => mutation.mutate()} disabled={mutation.isPending}>
          <LogOut size={15} /> Sign out
        </button>
        <Notice mutation={mutation} />
        <hr />
        <h2>Disconnect a repository</h2>
        <p>
          Open your GitHub installation settings to remove repositories,
          suspend, or uninstall the app. Removed access is checked before
          private review data is returned.
        </p>
        <a href="https://github.com/settings/installations">
          Manage GitHub installations <ExternalLink size={14} />
        </a>
        <p>
          <a href={gh(runtime?.github_install_url)}>
            Install on another personal repository
          </a>
        </p>
      </section>
    </>
  );
}

function Workspace() {
  const user = useQuery({ queryKey: ["me"], queryFn: api.me, retry: false });
  const runtime = useQuery({
    queryKey: ["runtime"],
    queryFn: () => api.read("/runtime"),
    retry: false,
  });
  if (user.isPending)
    return (
      <main className={styles.state} role="status">
        Loading workspace…
      </main>
    );
  if (user.error)
    return (
      <SignIn error={user.error.status === 401 ? null : user.error.message} />
    );
  return (
    <>
      <header className={styles.topbar}>
        <Link className={styles.brand} to="/">
          <GitPullRequest size={24} /> Code Review Agent
        </Link>
        <nav aria-label="Main navigation">
          <NavLink
            to="/"
            end
            className={({ isActive }) => (isActive ? styles.selected : "")}
          >
            Overview
          </NavLink>
          <NavLink
            to="/repositories"
            className={({ isActive }) => (isActive ? styles.selected : "")}
          >
            Repositories
          </NavLink>
          <NavLink
            to="/account"
            className={({ isActive }) => (isActive ? styles.selected : "")}
          >
            Account
          </NavLink>
        </nav>
        <span className={styles.username}>@{user.data.username}</span>
      </header>
      {api.demoMode ? (
        <div className={styles.demo}>
          Offline demo · all reviews are simulated · no provider requests{" "}
          <button onClick={api.exitDemo}>Exit demo</button>
        </div>
      ) : (
        !runtime.data?.analysis_enabled && (
          <div className={styles.demo}>
            Live AI analysis is paused. Claude API calls are disabled while the
            project is being built.
          </div>
        )
      )}
      <main className={styles.main}>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route
            path="/repositories"
            element={<Repositories runtime={runtime.data} />}
          />
          <Route
            path="/repositories/:id"
            element={<Repository runtime={runtime.data} />}
          />
          <Route path="/repositories/:id/settings" element={<Settings />} />
          <Route
            path="/reviews/:id"
            element={<Review runtime={runtime.data} />}
          />
          <Route
            path="/account"
            element={<Account user={user.data} runtime={runtime.data} />}
          />
          <Route
            path="*"
            element={
              <div className={styles.state}>
                <h1>Page not found</h1>
                <Link to="/">Return to overview</Link>
              </div>
            }
          />
        </Routes>
      </main>
      <footer className={styles.footer}>
        Code Review Agent · AI findings are advisory. Human review stays in
        control.
      </footer>
    </>
  );
}

export function App() {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: { queries: { staleTime: 10000, retry: 1 } },
      }),
  );
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <Workspace />
      </BrowserRouter>
    </QueryClientProvider>
  );
}
