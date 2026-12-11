import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AppSettings, ModelInfo } from "@/api/types";
import { SettingsForm } from "./SettingsForm";

const models: ModelInfo[] = [
  { id: "loc-a", label: "Local A", local: true, use_for: ["thinking", "fast"] },
  { id: "loc-b", label: "Local B", local: true, use_for: ["thinking", "fast"] },
  { id: "cloud-t", label: "Cloud T", local: false, use_for: ["thinking"] },
  { id: "cloud-f", label: "Cloud F", local: false, use_for: ["fast"] },
];
const settings: AppSettings = {
  thinking_model: "loc-a",
  fast_model: "loc-a",
  word_target: 2000,
  doc_relevance_cutoff: 0.5,
  max_cycles: 3,
  max_feedback_cycles: 2,
  max_results: 2,
  max_doc_chars: 12000,
};

const fetchMock = vi.fn();
let putResponse: () => Response;

beforeEach(() => {
  fetchMock.mockReset();
  putResponse = () => Response.json(settings);
  fetchMock.mockImplementation(async (input: Request) => {
    const path = new URL(input.url).pathname;
    if (input.method === "GET" && path === "/api/models") return Response.json(models);
    if (input.method === "GET" && path === "/api/settings") return Response.json(settings);
    if (input.method === "PUT") return putResponse();
    if (input.method === "POST") return Response.json({ ...settings, word_target: 2000 });
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
});

function renderForm() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 0 } } });
  render(
    <QueryClientProvider client={qc}>
      <SettingsForm />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

const calls = (method: string) =>
  fetchMock.mock.calls.map((c) => c[0] as Request).filter((r) => r.method === method);

const optionNames = (select: HTMLElement) =>
  Array.from(select.querySelectorAll("option")).map((o) => o.textContent);

describe("SettingsForm", () => {
  it("lists models by use_for and marks cloud ones", async () => {
    renderForm();
    const thinking = await screen.findByLabelText(/Thinking model/);
    const fast = screen.getByLabelText(/Fast model/);
    expect(optionNames(thinking)).toEqual(["Local A", "Local B", "Cloud T · cloud"]);
    expect(optionNames(fast)).toEqual(["Local A", "Local B", "Cloud F · cloud"]);
  });

  it("notes that a cloud choice sends sources out", async () => {
    const user = renderForm();
    const thinking = await screen.findByLabelText(/Thinking model/);
    expect(screen.queryByText("Sends sources and drafts to the provider.")).not.toBeInTheDocument();
    await user.selectOptions(thinking, "cloud-t");
    expect(screen.getByText("Sends sources and drafts to the provider.")).toBeInTheDocument();
  });

  it("warns when two different local models are chosen", async () => {
    const user = renderForm();
    const fast = await screen.findByLabelText(/Fast model/);
    expect(screen.queryByText(/model reloads/)).not.toBeInTheDocument();
    await user.selectOptions(fast, "loc-b");
    expect(
      screen.getByText("Two different local models may cause model reloads on the GPU."),
    ).toBeInTheDocument();
  });

  it("Save sends the full object with the edited value", async () => {
    putResponse = () => Response.json({ ...settings, word_target: 2500 });
    const user = renderForm();
    const words = await screen.findByLabelText(/Article word target/);
    await user.clear(words);
    await user.type(words, "2500");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(await calls("PUT")[0].json()).toEqual({ ...settings, word_target: 2500 });
  });

  it("Saved. clears on the next edit", async () => {
    const user = renderForm();
    const words = await screen.findByLabelText(/Article word target/);
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    await user.clear(words);
    await user.type(words, "2500");
    expect(screen.queryByText("Saved.")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/Fast model/), "loc-b");
    expect(screen.queryByText("Saved.")).not.toBeInTheDocument();
  });

  it("shows 422 messages and keeps input", async () => {
    putResponse = () =>
      Response.json(
        {
          detail: [
            { loc: ["body"], msg: "thinking_model x is not an enabled thinking model", type: "value_error" },
          ],
        },
        { status: 422 },
      );
    const user = renderForm();
    const words = await screen.findByLabelText(/Article word target/);
    await user.clear(words);
    await user.type(words, "2500");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(
      await screen.findByText("thinking_model x is not an enabled thinking model"),
    ).toBeInTheDocument();
    expect(words).toHaveValue(2500);
    expect(screen.queryByText("Saved.")).not.toBeInTheDocument();
  });

  it("Reset sends nothing until confirmed, Keep sends nothing", async () => {
    const user = renderForm();
    const words = await screen.findByLabelText(/Article word target/);
    await user.clear(words);
    await user.type(words, "2500");
    await user.click(screen.getByRole("button", { name: "Reset to defaults" }));
    expect(screen.getByText("Reset all settings to their defaults for everyone?")).toBeInTheDocument();
    expect(calls("POST")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Keep" }));
    expect(calls("POST")).toHaveLength(0);
    expect(words).toHaveValue(2500);

    await user.click(screen.getByRole("button", { name: "Reset to defaults" }));
    await user.click(screen.getByRole("button", { name: "Reset" }));
    await waitFor(() => expect(calls("POST")).toHaveLength(1));
    expect(new URL(calls("POST")[0].url).pathname).toBe("/api/settings/reset");
    await waitFor(() => expect(words).toHaveValue(2000));
  });
});
