/**
 * 模型候选路由客户端（E2）回归锁：查询拼装 + 失败诚实 + 不做最终路由。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ModelCapabilityRecord } from "./modelCapabilities";
import {
  buildModelRouteQuery,
  describeRouteResult,
  routeModelCandidates,
  type ModelRouteResult,
} from "./modelRouter";

function rec(id: string, label: string): ModelCapabilityRecord {
  return {
    id,
    asset_id: id,
    raw_id: id,
    kind: "local_model",
    capability: "video",
    runtime: "local",
    label,
    modes: ["i2v"],
    constraints: {},
    availability: {
      installed: true,
      verified: "unverified",
      license: "",
      dir: "",
      engines: [],
      source: "test",
    },
    version: "",
    version_source: "unknown",
    notes: [],
  };
}

describe("modelRouter · 查询拼装", () => {
  it("空请求不写任何参数（不让后端把空串当条件）", () => {
    expect(buildModelRouteQuery()).toBe("");
    expect(buildModelRouteQuery({ requireInstalled: false, limit: -1, maxDurationS: 0 })).toBe("");
  });

  it("合法条件全部写入，布尔用 1/不写", () => {
    const qs = buildModelRouteQuery({
      mode: "i2v",
      capability: "video",
      runtime: "local",
      requireInstalled: true,
      maxDurationS: 4,
      resolution: "1280x720",
      limit: 3.8,
    });
    const p = new URLSearchParams(qs);
    expect(p.get("mode")).toBe("i2v");
    expect(p.get("capability")).toBe("video");
    expect(p.get("runtime")).toBe("local");
    expect(p.get("require_installed")).toBe("1");
    expect(p.get("max_duration_s")).toBe("4");
    expect(p.get("resolution")).toBe("1280x720");
    expect(p.get("limit")).toBe("3");
  });
});

describe("modelRouter · 结果文案", () => {
  it("有候选：说清前几个 + 总数 + 排除数", () => {
    const result: ModelRouteResult = {
      ok: true,
      kept: [rec("a", "模型A"), rec("b", "模型B"), rec("c", "模型C"), rec("d", "模型D")],
      dropped: [{ id: "x", reasons: ["超时长"] }],
      note: "只读候选",
    };
    expect(describeRouteResult(result)).toBe("候选：模型A、模型B、模型C 等 4 个；排除 1 个");
  });

  it("无候选：如实说「没有满足条件」，不编默认模型", () => {
    const result: ModelRouteResult = {
      ok: true,
      kept: [],
      dropped: [{ id: "x", reasons: ["超时长"] }],
      note: "",
    };
    expect(describeRouteResult(result)).toBe("没有满足条件的候选（1 个被排除）");
  });

  it("失败：直接展示后端/网络 message", () => {
    expect(describeRouteResult({ ok: false, message: "mode 未登记：magic" })).toBe("mode 未登记：magic");
  });
});

describe("modelRouter · HTTP 封装", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("window", { __SHIGUANG_BRIDGE_TOKEN: "test-token" });
    vi.stubGlobal("localStorage", {
      getItem: () => null,
      setItem: () => {},
      removeItem: () => {},
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("GET /host/model-route 带条件与 token，透传 kept/dropped/note", async () => {
    fetchMock.mockResolvedValue({
      status: 200,
      json: async () => ({
        ok: true,
        kept: [rec("a", "模型A")],
        dropped: [{ id: "x", reasons: ["超时长（请求 999s > 上限 10s）"] }],
        note: "只读候选：不是最终路由",
      }),
    });
    const res = await routeModelCandidates({ mode: "i2v", capability: "video", limit: 5 });
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.kept[0].label).toBe("模型A");
      expect(res.dropped[0].reasons[0]).toContain("超时长");
      expect(res.note).toContain("不是最终路由");
    }
    const [url, init] = fetchMock.mock.calls[0];
    const text = String(url);
    expect(text).toContain("/host/model-route?");
    expect(text).toContain("mode=i2v");
    expect(text).toContain("capability=video");
    expect(text).toContain("limit=5");
    expect((init.headers as Record<string, string>)["X-Shiguang-Token"]).toBe("test-token");
  });

  it("后端 400：ok=false 且原样带回原因", async () => {
    fetchMock.mockResolvedValue({ status: 400, json: async () => ({ ok: false, message: "limit 不能为负" }) });
    const res = await routeModelCandidates({ limit: -1 });
    expect(res.ok).toBe(false);
    if (!res.ok) expect(res.message).toBe("limit 不能为负");
  });

  it("返回缺 kept/dropped：拒绝展示而不是当成空候选", async () => {
    fetchMock.mockResolvedValue({ status: 200, json: async () => ({ ok: true }) });
    const res = await routeModelCandidates();
    expect(res.ok).toBe(false);
    if (!res.ok) expect(res.message).toContain("缺少 kept / dropped");
  });

  it("网络异常：ok=false + message，不抛", async () => {
    fetchMock.mockRejectedValue(new Error("ECONNREFUSED"));
    const res = await routeModelCandidates();
    expect(res.ok).toBe(false);
    if (!res.ok) expect(res.message).toContain("ECONNREFUSED");
  });
});
