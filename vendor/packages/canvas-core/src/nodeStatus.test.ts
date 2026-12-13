/**
 * 9 态生成状态机（2026-12-13）。
 * 这些断言就是「状态机不许悄悄退化」的护栏。
 */
import { describe, expect, it } from "vitest";

import {
  ALL_NODE_STATUS,
  canTransition,
  fromGenJob,
  fromLegacyStatus,
  hasArtifact,
  isBusy,
  isTerminal,
  progressOf,
  resolveStatus,
  stageToStatus,
  statusHint,
} from "./nodeStatus";

describe("9 态枚举", () => {
  it("刚好 9 态且不重复", () => {
    expect(ALL_NODE_STATUS.length).toBe(9);
    expect(new Set(ALL_NODE_STATUS).size).toBe(9);
  });

  it("终态只有 success/failed/cancelled", () => {
    expect(ALL_NODE_STATUS.filter(isTerminal)).toEqual(["success", "failed", "cancelled"]);
  });

  it("进行中 = queued/running/postprocess（含排队，防止重复提交）", () => {
    expect(ALL_NODE_STATUS.filter(isBusy)).toEqual(["queued", "running", "postprocess"]);
  });

  it("有产物 = success/pending_review", () => {
    expect(ALL_NODE_STATUS.filter(hasArtifact)).toEqual(["success", "pending_review"]);
  });
});

describe("stage → 态", () => {
  it("后端 10 个 stage 全部有归属", () => {
    expect(stageToStatus("queued")).toBe("queued");
    expect(stageToStatus("retry_wait")).toBe("queued");
    expect(stageToStatus("dispatch")).toBe("running");
    expect(stageToStatus("await_provider")).toBe("running");
    expect(stageToStatus("download")).toBe("running");
    expect(stageToStatus("persist")).toBe("postprocess");
    expect(stageToStatus("postprocess")).toBe("postprocess");
    expect(stageToStatus("done")).toBe("success");
    expect(stageToStatus("failed")).toBe("failed");
    expect(stageToStatus("cancelled")).toBe("cancelled");
  });

  it("陌生 stage 返回 null（不瞎猜）", () => {
    expect(stageToStatus("whatever")).toBeNull();
    expect(stageToStatus("")).toBeNull();
  });
});

describe("任务状态 → 节点状态", () => {
  it("running + postprocess ⇒ postprocess（后处理可见）", () => {
    expect(resolveStatus({ status: "running", stage: "postprocess" })).toBe("postprocess");
    expect(resolveStatus({ status: "running", stage: "await_provider" })).toBe("running");
  });

  it("cancelling 归 running（收尾中），真正取消才落 cancelled", () => {
    expect(resolveStatus({ status: "cancelling" })).toBe("running");
    expect(resolveStatus({ status: "cancelled" })).toBe("cancelled");
  });

  it("取消不再被折叠成 idle（本次核心修复）", () => {
    expect(resolveStatus({ status: "cancelled" })).not.toBe("idle");
    expect(fromGenJob({ status: "cancelled" })).toBe("cancelled");
  });

  it("done ⇒ success，failed ⇒ failed，空 ⇒ idle", () => {
    expect(resolveStatus({ status: "done" })).toBe("success");
    expect(resolveStatus({ status: "failed" })).toBe("failed");
    expect(resolveStatus(null)).toBe("idle");
    expect(resolveStatus({})).toBe("idle");
  });
});

describe("旧值兼容", () => {
  it("旧 4 态能读回来", () => {
    expect(fromLegacyStatus("generating")).toBe("running");
    expect(fromLegacyStatus("success")).toBe("success");
    expect(fromLegacyStatus("idle")).toBe("idle");
  });

  it("脏数据不炸，回落 idle", () => {
    expect(fromLegacyStatus("weird")).toBe("idle");
    expect(fromLegacyStatus(undefined)).toBe("idle");
  });
});

describe("转移表", () => {
  it("正常链路可走", () => {
    expect(canTransition("idle", "queued")).toBe(true);
    expect(canTransition("queued", "running")).toBe(true);
    expect(canTransition("running", "postprocess")).toBe(true);
    expect(canTransition("postprocess", "success")).toBe(true);
    expect(canTransition("postprocess", "pending_review")).toBe(true);
  });

  it("终态之间不互跳", () => {
    expect(canTransition("success", "failed")).toBe(false);
    expect(canTransition("failed", "success")).toBe(false);
    expect(canTransition("cancelled", "success")).toBe(false);
  });

  it("重跑必须经过 queued", () => {
    expect(canTransition("failed", "queued")).toBe(true);
    expect(canTransition("cancelled", "queued")).toBe(true);
    expect(canTransition("success", "queued")).toBe(true);
  });

  it("同一态视为合法（幂等回写）", () => {
    for (const s of ALL_NODE_STATUS) expect(canTransition(s, s)).toBe(true);
  });
});

describe("提示文案与进度", () => {
  it("失败显示真实重试次数", () => {
    expect(statusHint("failed", { attempts: 2, maxAttempts: 3 })).toContain("2/3");
  });

  it("缓存命中要标出来", () => {
    expect(statusHint("success", { fromCache: true })).toBe("来自缓存");
  });

  it("进度只接受真值，null 不许编 0", () => {
    expect(progressOf({ progress: null })).toBeNull();
    expect(progressOf({})).toBeNull();
    expect(progressOf({ progress: Number.NaN })).toBeNull();
    expect(progressOf({ progress: 101 })).toBeNull();
    expect(progressOf({ progress: 42 })).toBe(42);
  });
});