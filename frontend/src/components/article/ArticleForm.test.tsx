import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { budgetOf } from "@/test/budget";
import { makeArticle } from "@/test/factories";
import { testModels } from "@/test/meta";
import { ArticleForm } from "./ArticleForm";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const fetchMock = vi.fn();
let postResponse: () => Promise<Response>;
let companiesResponse: () => Promise<Response>;

beforeEach(() => {
  push.mockReset();
  fetchMock.mockReset();
  localStorage.clear();
  postResponse = async () =>
    new Response(JSON.stringify(makeArticle({ id: "new1" })), { status: 201 });
  companiesResponse = async () => new Response(JSON.stringify(["chromeye", "streameye"]), { status: 200 });
  fetchMock.mockImplementation((req: Request) =>
    req.method === "POST" ? postResponse() : companiesResponse(),
  );
  vi.stubGlobal("fetch", fetchMock);
});

function renderForm(props: Parameters<typeof ArticleForm>[0] = { mode: "new" }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ArticleForm {...props} />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

const posts = () => fetchMock.mock.calls.filter((c) => (c[0] as Request).method === "POST");

describe("ArticleForm (new)", () => {
  it("offers the companies with their labels", async () => {
    renderForm();
    expect(await screen.findByRole("option", { name: "Chromeye" })).toHaveValue("chromeye");
    expect(screen.getByRole("option", { name: "Streameye" })).toHaveValue("streameye");
  });

  it("prefills the author from storage", async () => {
    localStorage.setItem("blogAgent.author", "Sam");
    renderForm();
    await waitFor(() => expect(screen.getByLabelText("Author")).toHaveValue("Sam"));
  });

  it("shows Loading… while companies load", () => {
    companiesResponse = () => new Promise(() => {});
    renderForm();
    expect(screen.getByRole("option", { name: "Loading…" })).toBeDisabled();
  });

  it("explains a companies load failure", async () => {
    companiesResponse = async () => new Response(JSON.stringify({ detail: "Database down" }), { status: 500 });
    renderForm();
    expect(await screen.findByRole("alert")).toHaveTextContent(/Server error|Database down/);
    expect(screen.getByRole("button", { name: "Start article" })).toBeDisabled();
  });

  it("says when no companies are configured", async () => {
    companiesResponse = async () => new Response("[]", { status: 200 });
    renderForm();
    expect(await screen.findByText("No companies configured.")).toBeInTheDocument();
  });

  it("stays disabled after a successful create while navigating", async () => {
    const user = renderForm();
    await screen.findByRole("option", { name: "Chromeye" });
    await user.type(screen.getByLabelText("Article title / topic"), "T");
    await user.click(screen.getByRole("button", { name: "Start article" }));
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(screen.getByRole("button", { name: "Start article" })).toBeDisabled();
  });

  it("posts the article, remembers the author and navigates", async () => {
    const user = renderForm();
    await screen.findByRole("option", { name: "Streameye" });
    await user.type(screen.getByLabelText("Article title / topic"), "Video codecs");
    await user.selectOptions(screen.getByLabelText("Company"), "streameye");
    await user.type(screen.getByLabelText("Author"), "Nick");
    await user.click(screen.getByRole("button", { name: "Start article" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/articles/new1"));
    const body = await (posts()[0][0] as Request).clone().json();
    expect(body).toEqual({ topic: "Video codecs", company: "streameye", author: "Nick" });
    expect(localStorage.getItem("blogAgent.author")).toBe("Nick");
  });

  it("disables the button while the topic is empty", async () => {
    const user = renderForm();
    await screen.findByRole("option", { name: "Chromeye" });
    const button = screen.getByRole("button", { name: "Start article" });
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText("Article title / topic"), "x");
    expect(button).toBeEnabled();
  });

  it("shows a 422 message and keeps the inputs", async () => {
    postResponse = async () =>
      new Response(JSON.stringify({ detail: [{ loc: ["body"], msg: "Unknown company", type: "value_error" }] }), {
        status: 422,
      });
    const user = renderForm();
    await screen.findByRole("option", { name: "Chromeye" });
    await user.type(screen.getByLabelText("Article title / topic"), "Video codecs");
    await user.click(screen.getByRole("button", { name: "Start article" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Unknown company");
    expect(screen.getByLabelText("Article title / topic")).toHaveValue("Video codecs");
    expect(push).not.toHaveBeenCalled();
  });

  it("posts once on a double click", async () => {
    postResponse = () => new Promise(() => {});
    const user = renderForm();
    await screen.findByRole("option", { name: "Chromeye" });
    await user.type(screen.getByLabelText("Article title / topic"), "Video codecs");
    await user.dblClick(screen.getByRole("button", { name: "Start article" }));
    expect(posts()).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Start article" })).toBeDisabled();
  });

  it("limits the lengths", async () => {
    renderForm();
    expect(await screen.findByLabelText("Article title / topic")).toHaveAttribute("maxlength", "500");
    expect(screen.getByLabelText("Author")).toHaveAttribute("maxlength", "100");
  });
});

describe("ArticleForm (readonly)", () => {
  it("shows the article's topic, company and author without inputs", () => {
    renderForm({ mode: "readonly", article: makeArticle({ topic: "AV1 adoption", company: "chromeye", author: "Sam" }) });
    expect(screen.getByText("AV1 adoption")).toBeInTheDocument();
    expect(screen.getByText("Chromeye")).toBeInTheDocument();
    expect(screen.getByText("Sam")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start article" })).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("ArticleForm (new) at the monthly cap", () => {
  const BLOCKED = "Monthly budget reached. Articles using only local models still work.";

  function withSettings(thinking: string, fast: string) {
    fetchMock.mockImplementation(async (req: Request) => {
      const path = new URL(req.url).pathname;
      if (path === "/api/budget") return Response.json(budgetOf("reached", 50, 50));
      if (path === "/api/models") return Response.json(testModels);
      if (path === "/api/settings") return Response.json({ thinking_model: thinking, fast_model: fast });
      if (path === "/api/companies") return Response.json(["chromeye", "streameye"]);
      return postResponse();
    });
  }

  it("disables Start when a Settings model is paid", async () => {
    withSettings("thinking", "fast");
    const user = renderForm();
    await user.type(screen.getByLabelText("Article title / topic"), "AI video");
    expect(await screen.findByText(BLOCKED)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start article" })).toBeDisabled();
  });

  it("keeps Start enabled when both Settings models are local", async () => {
    withSettings("fast", "fast");
    const user = renderForm();
    await user.type(screen.getByLabelText("Article title / topic"), "AI video");
    await screen.findByRole("option", { name: "Chromeye" });
    await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(4));
    expect(screen.queryByText(BLOCKED)).toBeNull();
    expect(screen.getByRole("button", { name: "Start article" })).toBeEnabled();
  });
});
