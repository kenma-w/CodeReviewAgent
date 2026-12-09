import assert from "node:assert/strict";
import definition from "./railway.ts";
import { createRailwayContext, project } from "railway/iac";

// Evaluate only the local definition; no credentials, CLI or cloud API calls.
const result = await definition(createRailwayContext({ environment: "production" }), project);
const resources = result.resources.flat();
assert.deepEqual(resources.map((resource) => resource.name), [
  "postgres", "redis", "api", "worker", "dispatcher",
]);
const services = resources.filter((resource) => resource.type === "service");
for (const service of services) {
  assert.equal(service.build.builder, "DOCKERFILE");
  assert.equal(service.build.dockerfilePath, "backend/Dockerfile");
  assert.deepEqual(service.variables.CLAUDE_API_ENABLED, { type: "literal", value: "true" });
  assert.equal(service.deploy.sleepApplication, false);
  assert.equal(service.deploy.numReplicas, 1);
  assert.deepEqual(service.variables.FRONTEND_URL, service.variables.PUBLIC_API_URL);
}
const api = services.find((service) => service.name === "api");
assert.equal(api.deploy.healthcheckPath, "/health/ready");
assert.deepEqual(api.deploy.preDeployCommand, ["alembic upgrade head"]);
for (const service of services.filter((service) => service.name !== "api")) {
  assert.match(service.deploy.startCommand, /python -m app.wait_for_schema/);
  assert.equal(service.networking?.serviceDomains, undefined);
}
console.log("Railway definition passed: API, worker, dispatcher, private databases and enabled analysis");
