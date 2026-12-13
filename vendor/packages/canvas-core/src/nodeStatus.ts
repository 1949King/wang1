/**
 * 生成状态机（9 态）— 纯函数，零依赖，vitest 直测。
 *
 * 为什么需要它（2026-12-13 审计）：
 * - 节点侧只有 4 态 idle|generating|success|failed（stores/node-factory.ts:19），
 *   而任务侧有 6 态（generationQueue.ts:19-25）且**不回写节点** ⇒ 重试次数、排队、后处理全部不可见；
 * - 用户点「取消」时被直接折叠回 idle（App.tsx:1041-1086）⇒ 看不出「取消过」，违反可追溯底线；
 * - 后端 postprocess / retry_wait 只作为 stage_label 字符串存在（canvas_gen_jobs.py:48-60）。
 *
 * 本模块只做**判定与映射**，不写 store、不碰 React：
 * 写节点仍统一走 store 的 updateNodeData，避免 14 个调用点各写一套。
 */

/** 9 态：节点卡片上「真实发生的事」 */
export type NodeRunStatus =
  | "idle" // 待生成：从来没有生成过
  | "awaiting_confirm" // 待确认：出过执行计划，等用户点确认（dry_run）
  | "queued" // 排队中：已提交，等并发位（含失败重试等待）
  | "running" // 生成中：模型正在算
  | "postprocess" // 后处理：超分/补帧/落盘校验
  | "success" // 成功
  | "failed" // 失败（可看 attempts/max_attempts）
  | "cancelled" // 已取消（用户主动中止，不得折叠成 idle）
  | "pending_review" // 待审阅：产物需人确认才进下游
  ;

export const ALL_NODE_STATUS: readonly NodeRunStatus[] = [
  "idle",
  "awaiting_confirm",
  "queued",
  "running",
  "postprocess",
  "success",
  "failed",
  "cancelled",
  "pending_review",
] as const;

/** 卡片上直接显示的中文（不在此处改造文案风格，只保证唯一真源） */
export const STATUS_LABEL: Record<NodeRunStatus, string> = {
  idle: "待生成",
  awaiting_confirm: "待确认",
  queued: "排队中",
  running: "生成中",
  postprocess: "后处理",
  success: "已生成",
  failed: "失败",
  cancelled: "已取消",
  pending_review: "待审阅",
};

/** 终态：不会自己再变，只能被用户动作（重跑/重拍/审阅）推出 */
export const TERMINAL_STATUS: readonly NodeRunStatus[] = ["success", "failed", "cancelled"] as const;

export function isTerminal(s: NodeRunStatus): boolean {
  return TERMINAL_STATUS.includes(s);
}

/** 进行中（需要显示 spinner / 禁止重复提交） */
export function isBusy(s: NodeRunStatus): boolean {
  return s === "queued" || s === "running" || s === "postprocess";
}

/** 有产物可展示 */
export function hasArtifact(s: NodeRunStatus): boolean {
  return s === "success" || s === "pending_review";
}

/**
 * 合法转移表。
 * 规则：终态之间不互相跳（必须经过 queued/idle 重新开始），
 * 其余按「用户能做的下一步」放行；未列出的转移一律 false（宁严不宽）。
 */
const TRANSITIONS: Record<NodeRunStatus, readonly NodeRunStatus[]> = {
  idle: ["awaiting_confirm", "queued"],
  awaiting_confirm: ["idle", "queued", "cancelled"],
  queued: ["running", "cancelled", "failed", "idle"],
  running: ["postprocess", "success", "failed", "cancelled"],
  postprocess: ["success", "failed", "cancelled", "pending_review"],
  success: ["queued", "pending_review", "idle"],
  failed: ["queued", "idle"],
  cancelled: ["queued", "idle"],
  pending_review: ["success", "queued", "failed"],
};

export function canTransition(from: NodeRunStatus, to: NodeRunStatus): boolean {
  if (from === to) return true;
  return TRANSITIONS[from].includes(to);
}

/** 后端 stage 名（canvas_gen_jobs.py STAGE_LABELS）→ 9 态 */
export function stageToStatus(stage: string): NodeRunStatus | null {
  switch (String(stage || "").trim()) {
    case "queued":
    case "retry_wait":
      return "queued";
    case "dispatch":
    case "await_provider":
    case "download":
      return "running";
    case "persist":
    case "postprocess":
      return "postprocess";
    case "done":
      return "success";
    case "failed":
      return "failed";
    case "cancelled":
      return "cancelled";
    default:
      return null;
  }
}

/** 任务状态（GenStatus 6 态）→ 9 态；stage 更细时以 stage 为准 */
export function fromGenJob(job: { status?: string; stage?: string } | null | undefined): NodeRunStatus {
  if (!job) return "idle";
  const stage = stageToStatus(String(job.stage || ""));
  switch (String(job.status || "")) {
    case "queued":
      return "queued";
    case "cancelling":
      return "running"; // 收尾中：真正结束由 status=cancelled 决定
    case "running":
      return stage && (stage === "running" || stage === "postprocess") ? stage : "running";
    case "done":
      return "success";
    case "failed":
      return "failed";
    case "cancelled":
      return "cancelled";
    default:
      return "idle";
  }
}

/**
 * 把「任务状态 + stage」合成为 9 态。
 * cancelling 归到 running（还在收尾），真正结束由 status=cancelled 决定。
 */
export function resolveStatus(job: { status?: string; stage?: string } | null | undefined): NodeRunStatus {
  if (!job) return "idle";
  const st = String(job.status || "");
  if (st === "cancelling") return "running";
  return fromGenJob(job);
}

/** 旧 4 态（工程文件/历史卡片里存的值）→ 9 态；不认识的一律 idle */
export function fromLegacyStatus(v: string | null | undefined): NodeRunStatus {
  switch (String(v || "").trim()) {
    case "idle":
      return "idle";
    case "generating":
      return "running";
    case "success":
      return "success";
    case "failed":
      return "failed";
    case "queued":
      return "queued";
    case "postprocess":
      return "postprocess";
    case "awaiting_confirm":
      return "awaiting_confirm";
    case "cancelled":
      return "cancelled";
    case "pending_review":
      return "pending_review";
    default:
      return "idle";
  }
}

/** 卡片副标题：只在这几态需要解释，其余返回空串（不要每条都塞字） */
export function statusHint(
  s: NodeRunStatus,
  extra?: { attempts?: number; maxAttempts?: number; progress?: number | null; fromCache?: boolean },
): string {
  const e = extra || {};
  if (s === "failed" && e.maxAttempts && e.maxAttempts > 1) {
    return "已重试 " + String(e.attempts ?? 0) + "/" + String(e.maxAttempts) + " 次";
  }
  if (s === "success" && e.fromCache) return "来自缓存";
  if (s === "queued") return "等待空闲并发位";
  if (s === "postprocess") return "超分/补帧/落盘校验";
  if (s === "cancelled") return "已中止，可重新生成";
  return "";
}

/**
 * 进度：只接受上游真值。
 * 审计发现 App.tsx:1199 用 (i+1)/N*100 伪造批量百分比，违反 generationQueue.ts:38 契约；
 * 这里统一收口——null 就是没有，前端不得自己算。
 */
export function progressOf(job: { progress?: number | null } | null | undefined): number | null {
  const p = job ? job.progress : null;
  if (typeof p !== "number" || !Number.isFinite(p)) return null;
  if (p < 0 || p > 100) return null;
  return p;
}