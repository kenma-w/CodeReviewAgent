# Project working preferences

- Build the frontend in JavaScript/JSX with GitHub-inspired styling.
- Keep live Claude calls disabled while building. Use fake provider transports
  and the offline demo for verification until the user confirms credits are
  available. Do not schedule automatic paid tests or enable calls by date alone.
- After each completed implementation step, run the relevant checks, commit the
  code, and push it to the user's `kenma-w/CodeReviewAgent` repository.
- Use short, natural commit messages, such as `fix publishing retries`.
- Keep `.env`, private keys, tokens, local caches, test artifacts and dependencies
  out of commits and container build contexts. Keep `.env.example` placeholders.
- Preserve unrelated user edits and use ordinary pushes; do not force-push.
