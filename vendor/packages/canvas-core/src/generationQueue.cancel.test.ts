import { afterEach, expect, it, vi } from "vitest";
import { awaitGeneration, runGeneration } from "./generationQueue";

vi.mock("./bridge", () => ({ BRIDGE: "http://localhost", bridgeToken: () => "test" }));
afterEach(() => vi.unstubAllGlobals());

it("does not submit an already cancelled generation", async () => {
  const ctrl = new AbortController();
  ctrl.abort();
  const request = vi.fn();
  vi.stubGlobal("fetch", request);
  await expect(runGeneration("video", {}, { signal: ctrl.signal })).rejects.toMatchObject({ name: "AbortError" });
  expect(request).not.toHaveBeenCalled();
});

it.each(["before sleep", "during sleep"])("notifies the backend on abort %s", async (when) => {
  const ctrl = new AbortController();
  const request = vi.fn(async (url: string) => ({
    json: async () => url.includes("/cancel") ? { ok: true } : { ok: true, job: { status: "running" } },
  }));
  vi.stubGlobal("fetch", request);
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    await expect(awaitGeneration("job-1", {
      signal: ctrl.signal,
      onProgress() {
        if (when === "before sleep") ctrl.abort();
        else timer = setTimeout(() => ctrl.abort(), 5);
      },
    })).rejects.toMatchObject({ name: "AbortError" });
    expect(request.mock.calls.filter(([url]) => url.includes("/cancel"))).toHaveLength(1);
  } finally {
    clearTimeout(timer);
  }
});
