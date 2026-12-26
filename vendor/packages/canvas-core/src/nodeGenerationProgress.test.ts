import { describe, expect, it } from "vitest";
import type { Node } from "@xyflow/react";
import type { GenJob } from "./generationQueue";
import {
  generatableTargets,
  jobProgressPatch,
  jobProgressText,
} from "./nodeGenerationProgress";

function job(overrides: Partial<GenJob> = {}): GenJob {
  return {
    job_id: "j1",
    kind: "image",
    label: "测试",
    status: "running",
    stage: "await_provider",
    stage_label: "生成中",
    note: "",
    progress: null,
    attempts: 1,
    max_attempts: 1,
    error: "",
    created_at: 0,
    started_at: 0,
    finished_at: 0,
    updated_at: 0,
    elapsed_ms: 0,
    queue_ms: 0,
    cancellable: true,
    result: null,
    meta: {},
    ...overrides,
  };
}

function node(id: string, kind: string): Node {
  return { id, data: { kind } } as unknown as Node;
}

describe("生成进度上报口径", () => {
  it("progress=null 不编造百分比，只拼接阶段与已用时", () => {
    expect(jobProgressText(job({ stage_label: "上传中", elapsed_ms: 2300 }))).toBe(
      "上传中 · 已用时 2s",
    );
  });

  it("有真实进度才显示百分比", () => {
    expect(jobProgressText(job({ progress: 40, elapsed_ms: 900 }))).toBe(
      "生成中 40%（已用时 1s）",
    );
  });

  it("写入排队、运行、后处理阶段，避免一直显示排队", () => {
    expect(jobProgressPatch(job({ status: "queued", progress: null }))).toEqual({
      status: "queued",
    });
    expect(jobProgressPatch(job({ status: "running", stage: "persist", progress: 90 }))).toEqual({
      progress: 90,
      status: "postprocess",
    });
    expect(jobProgressPatch(job({ status: "running", stage: "await_provider", progress: 20 }))).toEqual({
      progress: 20,
      status: "running",
    });
  });
});

describe("批量目标过滤", () => {
  const nodes = [
    node("a", "shot"),
    node("b", "video"),
    node("c", "audio"),
    node("d", "image"),
  ];

  it("未给 targetIds 时选全部可生成类型并保持原顺序", () => {
    expect(generatableTargets(nodes).map((n) => n.id)).toEqual(["a", "b", "d"]);
  });

  it("targetIds 只限定集合内节点，空集合不扩成全量", () => {
    expect(generatableTargets(nodes, new Set(["d", "b", "c"])).map((n) => n.id)).toEqual([
      "b",
      "d",
    ]);
    expect(generatableTargets(nodes, new Set())).toEqual([]);
  });
});
