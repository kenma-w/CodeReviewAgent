import { defineRailway, github, postgres, project, redis, service } from "railway/iac";

export default defineRailway((ctx) => {
  const database = postgres("postgres");
  const broker = redis("redis");
  const source = github("kenma-w/CodeReviewAgent", { branch: "main" });
  const env = {
    APP_ENV: "production",
    LOG_LEVEL: "INFO",
    DATABASE_URL: database.env.DATABASE_URL,
    CELERY_BROKER_URL: broker.env.REDIS_URL,
    FRONTEND_URL: ctx.shared.FRONTEND_URL,
    // Browser OAuth callbacks go through Vercel's proxy to keep host-only cookies.
    PUBLIC_API_URL: ctx.shared.FRONTEND_URL,
    SESSION_SECRET: ctx.shared.SESSION_SECRET,
    GITHUB_APP_ID: ctx.shared.GITHUB_APP_ID,
    GITHUB_CLIENT_ID: ctx.shared.GITHUB_CLIENT_ID,
    GITHUB_CLIENT_SECRET: ctx.shared.GITHUB_CLIENT_SECRET,
    GITHUB_PRIVATE_KEY: ctx.shared.GITHUB_PRIVATE_KEY,
    GITHUB_WEBHOOK_SECRET: ctx.shared.GITHUB_WEBHOOK_SECRET,
    GITHUB_APP_SLUG: ctx.shared.GITHUB_APP_SLUG,
    CLAUDE_API_ENABLED: "true",
    ANTHROPIC_API_KEY: ctx.shared.ANTHROPIC_API_KEY,
    CLAUDE_MODEL: "claude-sonnet-5-5",
    REVIEW_CONCURRENCY: "2",
  };
  const build = {
    builder: "DOCKERFILE" as const,
    dockerfilePath: "backend/Dockerfile",
    watchPatterns: ["backend/**", ".dockerignore", ".railway/railway.ts"],
  };
  const deploy = {
    restartPolicyType: "ON_FAILURE" as const,
    restartPolicyMaxRetries: 10,
    sleepApplication: false,
    drainingSeconds: 190,
  };
  const api = service("api", {
    source, build, env, deploy,
    replicas: 1,
    preDeploy: "alembic upgrade head",
    start: "sh -ec 'exec uvicorn app.asgi:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log --proxy-headers --forwarded-allow-ips=\"*\"'",
    healthcheck: "/health/ready",
    healthcheckTimeout: 120,
    cdn: { enabled: false },
  });
  const worker = service("worker", {
    source, build, env, deploy,
    replicas: 1,
    start: "sh -ec 'python -m app.wait_for_schema && exec celery -A app.tasks.celery_app:celery_app worker --loglevel=INFO --concurrency=2 --hostname=worker@%h'",
  });
  const dispatcher = service("dispatcher", {
    source, build, env, deploy,
    // One beat process avoids duplicate schedules.
    replicas: 1,
    start: "sh -ec 'python -m app.wait_for_schema && exec celery -A app.tasks.celery_app:celery_app beat --loglevel=INFO --schedule=/tmp/celerybeat-schedule --pidfile=/tmp/celerybeat.pid'",
  });
  return project("CodeReviewAgent", {
    variables: { ignore: ["RAILWAY_*", "PORT"] },
    resources: [database, broker, api, worker, dispatcher],
  });
});
