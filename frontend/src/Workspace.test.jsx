import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App.jsx";
import * as api from "./api.js";
import { demoRequest } from "./demo.js";

vi.mock("./api.js", async (original) => ({
  ...(await original()),
  me: vi.fn(),
  read: vi.fn(),
  write: vi.fn(),
}));
beforeEach(() => {
  window.history.replaceState({}, "", "/");
  api.me.mockResolvedValue({
    id: "u",
    username: "octocat",
    csrf_token: "fake",
  });
  api.read.mockImplementation((path) => demoRequest(path));
  api.write.mockImplementation((path, data) =>
    demoRequest(path, { method: "POST", body: JSON.stringify(data) }),
  );
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Workspace", () => {
  it("offers GitHub login and an offline demo for signed-out users", async () => {
    api.me.mockRejectedValue(
      Object.assign(new Error("Sign in"), { status: 401 }),
    );
    render(<App />);
    expect(
      await screen.findByRole("link", { name: /Sign in with GitHub/ }),
    ).toHaveAttribute("href", "/api/v1/auth/github/start");
    expect(
      screen.getByRole("button", { name: /offline demo/ }),
    ).toBeInTheDocument();
  });
  it("navigates repositories and filters search results", async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(
      await screen.findByRole("link", { name: "Repositories", exact: true }),
    );
    expect(
      await screen.findByText("octocat / review-playground"),
    ).toBeInTheDocument();
    await user.type(
      screen.getByRole("textbox", { name: "Search repositories" }),
      "missing",
    );
    expect(
      await screen.findByText("No matching repositories"),
    ).toBeInTheDocument();
  });
  it("shows findings and filters without executing source text", async () => {
    window.history.replaceState({}, "", "/reviews/demo-review");
    const user = userEvent.setup();
    render(<App />);
    expect(
      await screen.findByRole("heading", {
        name: "Empty input causes division by zero",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("return sum(values) / len(values)", { exact: false }),
    ).toBeInTheDocument();
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Severity" }),
      "critical",
    );
    expect(await screen.findByText("No matching findings")).toBeInTheDocument();
  });
});
