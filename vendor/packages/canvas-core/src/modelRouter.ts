/**
 * 模型候选路由客户端（E2 · 2026-12-19）
 *
 * 纪律：这里**不做最终路由**。后端 `model_capability_registry.select_models`
 * 只回答「谁满足条件」，最终选谁仍归 `execution_planner` / `provider_caps.resolve_order`。
 * 前端只负责：拼查询 → 展示 kept / dropped 与原因 → 如实报错。
 *
 * 端点：`GET /host/model-route`（只读筛选，不执行生成）。
 */
import { BRIDGE, authHeaders } from "./bridge";
import type { ModelCapabilityRecord } from "./modelCapabilities";

export type ModelRouteRequest = {
  mode?: string;
  capability?: "image" | "video" | "";
  runtime?: "local" | "cloud" | "";
  requireInstalled?: boolean;
  maxDurationS?: number;
  resolution?: string;
  limit?: number;
};

export type ModelRouteDropped = { id: string; reasons: string[] };

export type ModelRouteOk = {
  ok: true;
  kept: ModelCapabilityRecord[];
  dropped: ModelRouteDropped[];
  note: string;
};

export type ModelRouteResult = ModelRouteOk | { ok: false; message: string };

/** 纯函数：把请求拼成查询串（空值不写，避免后端把 "" 当条件）。 */
export function buildModelRouteQuery(req: ModelRouteRequest = {}): string {
  const p = new URLSearchParams();
  if (req.mode) p.set("mode", req.mode);
  if (req.capability) p.set("capability", req.capability);
  if (req.runtime) p.set("runtime", req.runtime);
  if (req.requireInstalled) p.set("require_installed", "1");
  if (typeof req.maxDurationS === "number" && Number.isFinite(req.maxDurationS) && req.maxDurationS > 0) {
    p.set("max_duration_s", String(req.maxDurationS));
  }
  if (req.resolution) p.set("resolution", req.resolution);
  if (typeof req.limit === "number" && Number.isFinite(req.limit) && req.limit >= 0) {
    p.set("limit", String(Math.floor(req.limit)));
  }
  return p.toString();
}

/** 调后端取候选。失败一律 `ok:false`，不把「连不上」说成「没有模型」。 */
export async function routeModelCandidates(req: ModelRouteRequest = {}): Promise<ModelRouteResult> {
  const qs = buildModelRouteQuery(req);
  try {
    const res = await fetch(`${BRIDGE}/host/model-route${qs ? `?${qs}` : ""}`, {
      headers: authHeaders(),
      cache: "no-store",
    });
    const data = await res.json();
    if (!data || data.ok !== true) {
      const message = typeof data?.message === "string" ? data.message : `候选路由失败（HTTP ${res.status}）`;
      return { ok: false, message };
    }
    if (!Array.isArray(data.kept) || !Array.isArray(data.dropped)) {
      return { ok: false, message: "后端返回的候选路由缺少 kept / dropped，拒绝展示" };
    }
    return {
      ok: true,
      kept: data.kept as ModelCapabilityRecord[],
      dropped: data.dropped as ModelRouteDropped[],
      note: typeof data.note === "string" ? data.note : "",
    };
  } catch (e) {
    return {
      ok: false,
      message: `无法连接本地服务：${e instanceof Error ? e.message : String(e)}`,
    };
  }
}

/** 一句话结果：说清「候选几个 / 排除几个 / 为什么」，不替用户选。 */
export function describeRouteResult(result: ModelRouteResult, maxNames = 3): string {
  if (!result.ok) return result.message;
  if (!result.kept.length) {
    return `没有满足条件的候选（${result.dropped.length} 个被排除）`;
  }
  const names = result.kept.slice(0, maxNames).map((m) => m.label || m.id);
  const more = result.kept.length > names.length ? ` 等 ${result.kept.length} 个` : "";
  const dropped = result.dropped.length ? `；排除 ${result.dropped.length} 个` : "";
  return `候选：${names.join("、")}${more}${dropped}`;
}
