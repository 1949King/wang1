/**
 * 统一模型能力表客户端（E1 · 2026-12-19）
 *
 * 单一事实源在 Python：`app/core/ai/model_capability_registry.py`。
 * 本文件**只做 fetch 薄封装 + 展示口径**，不复制任何模型清单、不猜版本号、
 * 不在前端另算「谁可用」。后端返回 `installed: null` 时显示「未探测」而不是
 * 「不可用」——未知不等于否定。
 *
 * 端点：`GET /host/model-capabilities`（只读快照，不下载、不联网、不触发生成）。
 */
import { BRIDGE, authHeaders } from "./bridge";

export type ModelAvailability = {
  installed: boolean | null;
  verified: "verified" | "unverified" | "blocked" | "";
  license: string;
  dir: string;
  engines: string[];
  source: string;
  /** 是否真有可调用的客户端/执行入口；null/缺省 = 未评估（不猜）。 */
  wired?: boolean | null;
};

export type ModelConstraints = {
  max_duration_s?: number | string | null;
  resolutions?: string[] | null;
  vram_gb?: number | string | null;
  download_gb?: number | string | null;
  price_per_clip?: number | string | null;
  [key: string]: unknown;
};

export type ModelCapabilityRecord = {
  id: string;
  asset_id: string;
  raw_id: string;
  kind: string;
  capability: string;
  runtime: string;
  label: string;
  modes: string[];
  constraints: ModelConstraints;
  availability: ModelAvailability;
  version: string;
  version_source: string;
  notes: string[];
};

export type CapabilityMatrix = {
  schema_version?: number;
  total?: number;
  by_runtime?: Record<string, number>;
  by_capability?: Record<string, number>;
  by_mode?: Record<string, number>;
  installed_local?: number;
  verified?: number;
};

export type ModelCapabilitiesSnapshot = {
  schema_version: number;
  matrix: CapabilityMatrix;
  models: ModelCapabilityRecord[];
  violations: string[];
  mode_labels: Record<string, string>;
};

export type ModelCapabilitiesResult =
  | { ok: true; snapshot: ModelCapabilitiesSnapshot }
  | { ok: false; message: string };

function _str(value: unknown): string {
  return typeof value === "string" ? value : value == null ? "" : String(value);
}

/** 拉取能力表。网络/格式失败一律 `ok:false`，不返回假数据。 */
export async function fetchModelCapabilities(): Promise<ModelCapabilitiesResult> {
  try {
    const res = await fetch(`${BRIDGE}/host/model-capabilities`, {
      headers: authHeaders(),
      cache: "no-store",
    });
    const data = await res.json();
    if (!data || data.ok !== true) {
      return { ok: false, message: _str(data?.message) || `能力表读取失败（HTTP ${res.status}）` };
    }
    if (!Array.isArray(data.models) || !data.matrix || typeof data.matrix !== "object") {
      return { ok: false, message: "后端返回的能力表缺少 models / matrix，拒绝展示" };
    }
    return {
      ok: true,
      snapshot: {
        schema_version: Number(data.schema_version) || 0,
        matrix: data.matrix as CapabilityMatrix,
        models: data.models as ModelCapabilityRecord[],
        violations: Array.isArray(data.violations) ? data.violations.map(_str) : [],
        mode_labels:
          data.mode_labels && typeof data.mode_labels === "object"
            ? (data.mode_labels as Record<string, string>)
            : {},
      },
    };
  } catch (e) {
    return {
      ok: false,
      message: `无法连接本地服务：${e instanceof Error ? e.message : String(e)}`,
    };
  }
}

/** 本地可用性口径：云端没有「安装」概念；null = 未探测，不是「没下载」。 */
export function availabilityLabel(rec: ModelCapabilityRecord): string {
  if (rec.runtime === "cloud") return "云端";
  const installed = rec.availability?.installed;
  if (installed === true) return "已下载";
  if (installed === false) return "不在盘";
  return "未探测";
}

export function verifiedLabel(rec: ModelCapabilityRecord): string {
  const v = rec.availability?.verified || "";
  if (v === "verified") return "已验证";
  if (v === "unverified") return "未验证";
  if (v === "blocked") return "已阻断";
  return "未评估";
}

/** 接线口径：真有可调用客户端才算「已接线」；未知不吹成已接线。 */
export function wiredLabel(rec: ModelCapabilityRecord): string {
  const wired = rec.availability?.wired;
  if (wired === true) return "已接线";
  if (wired === false) return "未接线";
  return "未评估";
}

/** mode 中文标签全部来自后端 `mode_labels`；缺失时原样显示 id，不硬编一套。 */
export function modesLabel(rec: ModelCapabilityRecord, labels: Record<string, string>): string {
  const modes = Array.isArray(rec.modes) ? rec.modes : [];
  if (!modes.length) return "—";
  return modes.map((m) => labels[m] || m).join(" · ");
}

function _num(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/** 约束摘要：只展示注册表里真有值的项，缺省显示「—」。 */
export function constraintSummary(rec: ModelCapabilityRecord): string {
  const c = rec.constraints || {};
  const parts: string[] = [];
  const duration = _num(c.max_duration_s);
  if (duration !== null) parts.push(`≤${duration}s`);
  const resolutions = Array.isArray(c.resolutions) ? c.resolutions.filter((r) => typeof r === "string") : [];
  if (resolutions.length) parts.push(resolutions.slice(0, 2).join("/"));
  const vram = _num(c.vram_gb);
  if (vram !== null) parts.push(`显存 ${vram}G`);
  const download = _num(c.download_gb);
  if (download !== null) parts.push(`下载 ${download}G`);
  const price = _num(c.price_per_clip);
  if (price !== null) parts.push(`￥${price}/条`);
  return parts.length ? parts.join(" · ") : "—";
}

export type ModelGroups = {
  image: ModelCapabilityRecord[];
  video: ModelCapabilityRecord[];
  other: ModelCapabilityRecord[];
};

/** 按能力分组，保持后端顺序（不排序、不去重）。 */
export function groupModelsByCapability(models: ModelCapabilityRecord[]): ModelGroups {
  const out: ModelGroups = { image: [], video: [], other: [] };
  for (const rec of models || []) {
    if (rec.capability === "image") out.image.push(rec);
    else if (rec.capability === "video") out.video.push(rec);
    else out.other.push(rec);
  }
  return out;
}

/** 一句话摘要：所有数字都取自后端 matrix，前端不自己数。 */
export function summarizeSnapshot(snapshot: ModelCapabilitiesSnapshot): string {
  const m = snapshot.matrix || {};
  const local = m.by_runtime?.local ?? 0;
  const cloud = m.by_runtime?.cloud ?? 0;
  const image = m.by_capability?.image ?? 0;
  const video = m.by_capability?.video ?? 0;
  const issues = snapshot.violations.length;
  return [
    `${m.total ?? snapshot.models.length} 个模型`,
    `本地 ${local} / 云端 ${cloud}`,
    `图像 ${image} / 视频 ${video}`,
    `已下载 ${m.installed_local ?? 0}`,
    `已验证 ${m.verified ?? 0}`,
    issues ? `自检 ${issues} 项问题` : "自检通过",
  ].join(" · ");
}

/** 自检问题逐条展示（有就红，没有就说通过；不吞）。 */
export function violationsHeadline(snapshot: ModelCapabilitiesSnapshot): string {
  if (!snapshot.violations.length) return "自检通过：没有重复 id / 空 mode / 假装已下载";
  return `自检 ${snapshot.violations.length} 项问题：${snapshot.violations.slice(0, 3).join("；")}`;
}
