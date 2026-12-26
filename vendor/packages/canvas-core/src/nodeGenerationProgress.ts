/**
 * 生成进度 → 节点/状态栏（2026-12-26）。
 *
 * 单节点生成与批量生成共用同一条上报口径：progress 为 null 时只显示阶段与已用时，
 * 不编造百分比；只写中间态，终态等产物处理完成后由调用者写入。
 */
import type { Node } from "@xyflow/react";
import type { GenJob } from "./generationQueue";
import type { NodeData } from "./store";
import { useCanvasStore } from "./store";
import { resolveStatus } from "./nodeStatus";

export type JobProgressPatch = {
  progress?: number;
  status?: "queued" | "running" | "postprocess";
};

/** 状态栏文案：真实进度 + 已用时；progress=null 时不出现百分比。 */
export function jobProgressText(job: GenJob): string {
  const secs = Math.round((job.elapsed_ms || 0) / 1000);
  return job.progress != null
    ? `${job.stage_label} ${job.progress}%（已用时 ${secs}s）`
    : `${job.stage_label} · 已用时 ${secs}s`;
}

/** 只产出实际进度与中间状态。 */
export function jobProgressPatch(job: GenJob): JobProgressPatch {
  const patch: JobProgressPatch = {};
  if (job.progress != null) patch.progress = job.progress;
  const nextStatus = resolveStatus(job);
  if (nextStatus === "queued" || nextStatus === "running" || nextStatus === "postprocess") patch.status = nextStatus;
  return patch;
}

/** 一次任务上报的落点：状态栏 + 节点数据（单节点/批量同一实现）。 */
export function applyNodeGenerationProgress(
  nodeId: string,
  job: GenJob,
  setStatus: (s: string) => void,
): void {
  setStatus(jobProgressText(job));
  const patch = jobProgressPatch(job);
  if (Object.keys(patch).length) {
    useCanvasStore.getState().updateNodeData(nodeId, patch);
  }
}

/** 批量目标：未给 targetIds 时全选可生成类型；给了就只取集合内节点（保持原顺序）。 */
export function generatableTargets(nodes: Node[], targetIds?: Set<string>): Node[] {
  return nodes.filter((n) => {
    if (targetIds && !targetIds.has(n.id)) return false;
    const kind = (n.data as NodeData).kind;
    return kind === "shot" || kind === "image" || kind === "video";
  });
}
