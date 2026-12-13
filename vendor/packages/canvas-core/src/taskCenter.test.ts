/**
 * 任务中心数据整理（2026-12-13）：排序/汇总/文案都必须「不编造」。
 */
import { describe, expect, it } from "vitest";

import type { GenJob } from "./generationQueue";
import { canCancel, elapsedText, progressText, sortJobs, summarize } from "./taskCenter";

function job(over: Partial<GenJob> & { priority?: number }): GenJob {
  return {
    job_id: "j1",
    kind: "image",
    label: "任务",
    status: "queued",
    stage: "queued",
    stage_label: "排队中",
    note: "",
    progress: null,
    attempts: 0,
    max_attempts: 1,
    error: "",
    created_at: 1,
    started_at: 0,
    finished_at: 0,
    updated_at: 1,
    elapsed_ms: 0,
    queue_ms: 0,
    cancellable: true,
    result: null,
    meta: {},
    ...(over as object),
  } as GenJob;
}

describe("sortJobs", () => {
  it("活着的排前面，终态沉底", () => {
    const list = sortJobs([job({ job_id: "a", status: "done" }), job({ job_id: "b", status: "queued" })]);
    expect(list.map((j) => j.job_id)).toEqual(["b", "a"]);
  });

  it("排队里优先级高的靠前", () => {
    const list = sortJobs([job({ job_id: "low", priority: 0 }), job({ job_id: "high", priority: 9 })]);
    expect(list.map((j) => j.job_id)).toEqual(["high", "low"]);
  });

  it("同优先级按创建时间倒序（新的在前）", () => {
    const list = sortJobs([job({ job_id: "old", created_at: 1 }), job({ job_id: "new", created_at: 5 })]);
    expect(list.map((j) => j.job_id)).toEqual(["new", "old"]);
  });

  it("不改原数组", () => {
    const src = [job({ job_id: "a", status: "done" }), job({ job_id: "b" })];
    const copy = [...src];
    sortJobs(src);
    expect(src).toEqual(copy);
  });
});

describe("summarize", () => {
  it("统计在跑/排队，并指出下一个（优先级最高的排队任务）", () => {
    const s = summarize([
      job({ job_id: "r", status: "running" }),
      job({ job_id: "q1", label: "普通", priority: 1 }),
      job({ job_id: "q2", label: "紧急", priority: 8 }),
      job({ job_id: "d", status: "done" }),
    ]);
    expect(s.running).toBe(1);
    expect(s.queued).toBe(2);
    expect(s.nextLabel).toBe("紧急");
  });

  it("没有排队时 nextLabel 为空（不要编「下一个是…」）", () => {
    const s = summarize([job({ status: "running" })]);
    expect(s.nextLabel).toBe("");
    expect(s.queued).toBe(0);
  });

  it("按类型分组只统计活跃任务", () => {
    const s = summarize([
      job({ kind: "video", status: "running" }),
      job({ kind: "video", status: "queued" }),
      job({ kind: "image", status: "done" }),
    ]);
    expect(s.kinds).toEqual([{ kind: "video", queued: 1, running: 1 }]);
  });

  it("空列表不炸", () => {
    expect(summarize([])).toEqual({ running: 0, queued: 0, nextLabel: "", kinds: [] });
  });
});

describe("文案只认真值", () => {
  it("elapsedText：0/null 返回空，不显示 0s", () => {
    expect(elapsedText(0)).toBe("");
    expect(elapsedText(null)).toBe("");
    expect(elapsedText(1500)).toBe("2s");
    expect(elapsedText(65_000)).toBe("1m05s");
  });

  it("progressText：null/越界返回空，不编百分比", () => {
    expect(progressText(null)).toBe("");
    expect(progressText(undefined)).toBe("");
    expect(progressText(-1)).toBe("");
    expect(progressText(101)).toBe("");
    expect(progressText(42.6)).toBe("43%");
  });
});

describe("canCancel", () => {
  it("只有排队/运行中可取消", () => {
    expect(canCancel(job({ status: "queued" }))).toBe(true);
    expect(canCancel(job({ status: "running" }))).toBe(true);
    expect(canCancel(job({ status: "done" }))).toBe(false);
    expect(canCancel(job({ status: "cancelled" }))).toBe(false);
  });
});