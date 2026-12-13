/**
 * 任务中心的数据整理（2026-12-13，§40.44 X4 收尾）——纯函数，vitest 直测。
 *
 * 背景：`generationQueue.listGenerationJobs()` 早就有了，但**前端零消费**，
 * 用户提交一堆生成后只能盯单个节点卡片，看不到「谁在跑、谁在排队、排第几」。
 */
import type { GenJob, GenKind, GenStatus } from "./generationQueue";

export const KIND_LABEL: Record<GenKind, string> = {
  image: "图片",
  video: "视频",
  audio: "音频",
  music: "音乐",
};

export const STATUS_TEXT: Record<GenStatus, string> = {
  queued: "排队中",
  running: "生成中",
  cancelling: "取消中",
  done: "完成",
  failed: "失败",
  cancelled: "已取消",
};

/** 排序：先按「还活着的」，再按排队优先（数字大的靠前），最后按创建时间倒序。 */
export function sortJobs(jobs: readonly GenJob[]): GenJob[] {
  const alive = (j: GenJob) => (j.status === "queued" || j.status === "running" || j.status === "cancelling" ? 0 : 1);
  return [...jobs].sort((a, b) => {
    const la = alive(a);
    const lb = alive(b);
    if (la !== lb) return la - lb;
    const pa = Number((a as unknown as { priority?: number }).priority ?? 0);
    const pb = Number((b as unknown as { priority?: number }).priority ?? 0);
    if (pa !== pb) return pb - pa;
    return Number(b.created_at || 0) - Number(a.created_at || 0);
  });
}

export type TaskSummary = {
  running: number;
  queued: number;
  /** 排队里优先级最高的那个（用来告诉用户「下一个就是你」） */
  nextLabel: string;
  kinds: { kind: GenKind; queued: number; running: number }[];
};

export function summarize(jobs: readonly GenJob[]): TaskSummary {
  const kinds = new Map<GenKind, { queued: number; running: number }>();
  let running = 0;
  let queued = 0;
  let next: GenJob | null = null;
  for (const j of jobs) {
    const kind = j.kind;
    const slot = kinds.get(kind) || { queued: 0, running: 0 };
    if (j.status === "queued") {
      queued += 1;
      slot.queued += 1;
      const p = Number((j as unknown as { priority?: number }).priority ?? 0);
      const np = next ? Number((next as unknown as { priority?: number }).priority ?? 0) : -Infinity;
      if (!next || p > np || (p === np && Number(j.created_at) < Number(next.created_at))) next = j;
    } else if (j.status === "running" || j.status === "cancelling") {
      running += 1;
      slot.running += 1;
    } else {
      continue;
    }
    kinds.set(kind, slot);
  }
  return {
    running,
    queued,
    nextLabel: next ? String(next.label || next.job_id) : "",
    kinds: [...kinds.entries()].map(([kind, v]) => ({ kind, ...v })),
  };
}

/** 已用时：只显示有意义的秒/分，未开始的显示空（不编造 0s 进度）。 */
export function elapsedText(ms: number | null | undefined): string {
  const v = Number(ms || 0);
  if (!Number.isFinite(v) || v <= 0) return "";
  const s = Math.round(v / 1000);
  if (s < 60) return s + "s";
  const m = Math.floor(s / 60);
  return m + "m" + String(s % 60).padStart(2, "0") + "s";
}

/** 进度：只认上游真值（null 就是没有，不画假进度条）。 */
export function progressText(progress: number | null | undefined): string {
  const v = progress;
  if (typeof v !== "number" || !Number.isFinite(v) || v < 0 || v > 100) return "";
  return Math.round(v) + "%";
}

export function canCancel(job: GenJob): boolean {
  return job.status === "queued" || job.status === "running";
}