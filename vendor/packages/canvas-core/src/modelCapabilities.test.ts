/**
 * 模型能力表客户端（E1）回归锁：展示口径 + 失败诚实。
 * vitest 是 node 环境、无 jsdom ⇒ 组件渲染零覆盖，只测纯函数与 fetch 薄封装。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  availabilityLabel,
  constraintSummary,
  fetchModelCapabilities,
  groupModelsByCapability,
  modesLabel,
  summarizeSnapshot,
  verifiedLabel,
  violationsHeadline,
  wiredLabel,
  type ModelCapabilitiesSnapshot,
  type ModelCapabilityRecord,
} from "./modelCapabilities";

const LABELS = { t2v: "文生视频", i2v: "图生视频", t2i: "文生图" };

function rec(overrides: Partial<ModelCapabilityRecord> = {}): ModelCapabilityRecord {
  return {
    id: "local:video:fake",
    asset_id: "local:video:fake",
    raw_id: "fake",
    kind: "local_model",
    capability: "video",
    runtime: "local",
    label: "假模型",
    modes: ["t2v"],
    constraints: {},
    availability: {
      installed: null,
      verified: "",
      license: "",
      dir: "",
      engines: [],
      source: "test",
      wired: true,
    },
    version: "",
    version_source: "unknown",
    notes: [],
    ...overrides,
  };
}

function snapshot(overrides: Partial<ModelCapabilitiesSnapshot> = {}): ModelCapabilitiesSnapshot {
  return {
    schema_version: 1,
    matrix: {
      schema_version: 1,
      total: 2,
      by_runtime: { local: 1, cloud: 1 },
      by_capability: { image: 1, video: 1 },
      by_mode: { t2v: 1, t2i: 1 },
      installed_local: 1,
      verified: 1,
    },
    models: [rec({ availability: { ...rec().availability, installed: true } })],
    violations: [],
    mode_labels: LABELS,
    ...overrides,
  };
}

describe("modelCapabilities · 展示口径", () => {
  it("本地三态：true=已下载 / false=不在盘 / null=未探测（未知不是否定）", () => {
    expect(availabilityLabel(rec({ availability: { ...rec().availability, installed: true } }))).toBe("已下载");
    expect(availabilityLabel(rec({ availability: { ...rec().availability, installed: false } }))).toBe("不在盘");
    expect(availabilityLabel(rec({ availability: { ...rec().availability, installed: null } }))).toBe("未探测");
  });

  it("云端渠道不显示「安装」概念", () => {
    expect(availabilityLabel(rec({ runtime: "cloud" }))).toBe("云端");
  });

  it("验证态四档逐字映射，未知不编成「已验证」", () => {
    expect(verifiedLabel(rec({ availability: { ...rec().availability, verified: "verified" } }))).toBe("已验证");
    expect(verifiedLabel(rec({ availability: { ...rec().availability, verified: "unverified" } }))).toBe("未验证");
    expect(verifiedLabel(rec({ availability: { ...rec().availability, verified: "blocked" } }))).toBe("已阻断");
    expect(verifiedLabel(rec())).toBe("未评估");
  });

  it("接线口径三态：有客户端=已接线 / 没有=未接线 / 未知不吹成已接线", () => {
    expect(wiredLabel(rec({ availability: { ...rec().availability, wired: true } }))).toBe("已接线");
    expect(wiredLabel(rec({ availability: { ...rec().availability, wired: false } }))).toBe("未接线");
    expect(wiredLabel(rec({ availability: { ...rec().availability, wired: null } }))).toBe("未评估");
  });

  it("mode 标签来自后端 mode_labels；缺失时原样显示 id", () => {
    expect(modesLabel(rec({ modes: ["t2v", "i2v"] }), LABELS)).toBe("文生视频 · 图生视频");
    expect(modesLabel(rec({ modes: ["mystery"] }), LABELS)).toBe("mystery");
    expect(modesLabel(rec({ modes: [] }), LABELS)).toBe("—");
  });

  it("约束摘要只展示真有值的项", () => {
    expect(constraintSummary(rec())).toBe("—");
    expect(
      constraintSummary(
        rec({
          constraints: {
            max_duration_s: 10,
            resolutions: ["1280x720", "720x1280", "1920x1080"],
            vram_gb: 6,
            download_gb: 1.3,
          },
        }),
      ),
    ).toBe("≤10s · 1280x720/720x1280 · 显存 6G · 下载 1.3G");
  });

  it("分组保持后端顺序（不排序、不去重）", () => {
    const g = groupModelsByCapability([
      rec({ id: "v2", capability: "video" }),
      rec({ id: "i1", capability: "image" }),
      rec({ id: "v1", capability: "video" }),
      rec({ id: "x", capability: "audio" }),
    ]);
    expect(g.video.map((r) => r.id)).toEqual(["v2", "v1"]);
    expect(g.image.map((r) => r.id)).toEqual(["i1"]);
    expect(g.other.map((r) => r.id)).toEqual(["x"]);
  });

  it("摘要与自检结论都取自后端数字/清单", () => {
    expect(summarizeSnapshot(snapshot())).toBe(
      "2 个模型 · 本地 1 / 云端 1 · 图像 1 / 视频 1 · 已下载 1 · 已验证 1 · 自检通过",
    );
    expect(violationsHeadline(snapshot())).toContain("自检通过");
    const bad = snapshot({ violations: ["a: modes 为空", "b: 重复"] });
    expect(summarizeSnapshot(bad)).toContain("自检 2 项问题");
    expect(violationsHeadline(bad)).toContain("a: modes 为空");
  });
});

describe("modelCapabilities · HTTP 封装", () => {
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

  it("GET /host/model-capabilities，带 token，映射为快照", async () => {
    fetchMock.mockResolvedValue({
      status: 200,
      json: async () => ({ ok: true, ...snapshot() }),
    });
    const res = await fetchModelCapabilities();
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.snapshot.matrix.total).toBe(2);
      expect(res.snapshot.mode_labels.t2v).toBe("文生视频");
    }
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toContain("/host/model-capabilities");
    expect((init.headers as Record<string, string>)["X-Shiguang-Token"]).toBe("test-token");
  });

  it("后端 ok=false：原样带回 message，不伪造空表", async () => {
    fetchMock.mockResolvedValue({ status: 500, json: async () => ({ ok: false, message: "注册表炸了" }) });
    const res = await fetchModelCapabilities();
    expect(res.ok).toBe(false);
    if (!res.ok) expect(res.message).toBe("注册表炸了");
  });

  it("返回缺 models/matrix：拒绝展示而不是渲染「0 个模型」", async () => {
    fetchMock.mockResolvedValue({ status: 200, json: async () => ({ ok: true }) });
    const res = await fetchModelCapabilities();
    expect(res.ok).toBe(false);
    if (!res.ok) expect(res.message).toContain("缺少 models / matrix");
  });

  it("网络异常：ok=false + message，不抛", async () => {
    fetchMock.mockRejectedValue(new Error("ECONNREFUSED"));
    const res = await fetchModelCapabilities();
    expect(res.ok).toBe(false);
    if (!res.ok) expect(res.message).toContain("ECONNREFUSED");
  });
});
