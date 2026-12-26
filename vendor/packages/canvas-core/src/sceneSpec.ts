//
// 拾光剪影 · 中立场景协议 SceneSpec v0.1（2026-12-18）
// =====================================================
// 真相源：AI 输出 / 3D 导演台 / 预演渲染共用的一份可校验场景 JSON。
// 本文件是纯函数（无 React / 无 Three 运行时调用）；TypeScript 测试可直接覆盖。
//
// 约定：
// - 长度单位米；y 向上；position 的 y=0 为地面（模型自身以地面为原点建模）
// - rotationYDeg 为绕 Y 轴角度（度），导出/导入统一归一化到 (-180, 180]
// - assetId 稳定命名：model:<modelId> / humanoid:<variant>:<hairStyle> / prop:<legacyKind>
// - 所有写入走 normalizeSceneSpec / applyScenePatch：有 error 就整批拒绝，不静默半应用
//
import type { StageActor, StageCamera } from "./Stage3D";
import { MODEL_BY_ID, MODEL_ASSET_VERSION, PARAMETRIC_RECT_IDS, type Vec3 } from "./stage3dModelLibrary";

export type { Vec3 };
export const SCENE_SPEC_VERSION = "0.1";
export const SCENE_ASPECTS = ["auto", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"] as const;
export const LEGACY_PROP_KINDS = ["box", "cylinder", "sphere", "half-dome", "chair", "table"] as const;

export const SCENE_LIMITS = {
  maxEntities: 200,
  maxModelEntities: 160,
  maxIdLength: 64,
  posXZ: 500,
  posYMin: -100,
  posYMax: 200,
  dimMin: 0.05,
  dimMax: 30,
  modelScaleMin: 0.1,
  modelScaleMax: 6,
  actorScaleMin: 0.35,
  actorScaleMax: 2.2,
  maxCameras: 40,
  maxRoutePoints: 64,
} as const;

export type SceneEntityKind = "model" | "actor" | "prop";
export type SceneRoute = {
  points: Vec3[];
  shape: "smooth" | "polyline";
  speed: "uniform" | "soft" | "custom";
  /** 默认 true（Stage3D 历史行为）；false 时到终点停住 */
  loop?: boolean;
};
export type SceneEntity = {
  id: string;
  assetId: string;
  name: string;
  kind: SceneEntityKind;
  position: Vec3;
  rotationYDeg: number;
  scale: number;
  color: string;
  /** 仅基础矩形族支持：宽×高×深（米）。不传=用模型目录默认尺寸 */
  size?: Vec3;
  /** 资产版本（模型缺省 = 目录当前版本 1.0.0；character 资产可带角色版本） */
  assetVersion?: string;
  /** humanoid 资产参数 */
  variant?: string;
  hairStyle?: string;
  pose?: Record<string, number>;
  /** 角色移动路线（仅 kind=actor） */
  route?: SceneRoute;
};

export type SceneCameraPathPoint = { pos: Vec3; look: Vec3 };
export type SceneCamera = {
  id: string;
  name: string;
  position: Vec3;
  lookAt: Vec3;
  fov: number;
  shotSize?: string;
  pathPoints?: SceneCameraPathPoint[];
  pathDuration?: number;
};

export type SceneStageSettings = {
  fov: number;
  aspect: string;
  activeCameraId: string | null;
  lightPreset?: string;
  groundPreset?: string;
  /** 全景图环境贴图：仅 data:image/* 光栅、blob: 或 /assets/ 本地路径 */
  envEquirect?: string;
};

export type SceneSpec = {
  schemaVersion: typeof SCENE_SPEC_VERSION;
  units: "m";
  upAxis: "Y";
  meta: { revision: number; source: string; adapter: string };
  entities: SceneEntity[];
  cameras: SceneCamera[];
  stage: SceneStageSettings;
  poseTracks?: Record<string, unknown>;
};

export type ValidationIssue = { code: string; path: string; message: string };
export type SceneValidation = { scene: SceneSpec; errors: ValidationIssue[]; warnings: ValidationIssue[] };

export type ScenePatchOp =
  | { op: "add_entity"; entity: SceneEntity }
  | { op: "remove_entity"; id: string }
  | { op: "update_entity"; id: string; changes: Partial<SceneEntity> }
  | { op: "replace_entity"; entity: SceneEntity }
  | { op: "add_camera"; camera: SceneCamera }
  | { op: "remove_camera"; id: string }
  | { op: "update_camera"; id: string; changes: Partial<SceneCamera> }
  | { op: "replace_camera"; camera: SceneCamera }
  | { op: "set_stage"; stage: SceneStageSettings };

export type ScenePatch = {
  schemaVersion: typeof SCENE_SPEC_VERSION;
  baseRevision: number;
  ops: ScenePatchOp[];
};

const HEX_RE = /^#[0-9a-fA-F]{6}$/;
const ID_RE = /^[A-Za-z0-9_.:-]{1,64}$/;
const FALLBACK_COLOR = "#cbd5e1";

function isObj(v: unknown): v is Record<string, unknown> {
  return Boolean(v) && typeof v === "object" && !Array.isArray(v);
}
function isFiniteNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}
function issue(code: string, path: string, message: string): ValidationIssue {
  return { code, path, message };
}
function clamp(n: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, n));
}
function normalizeDeg(deg: number): number {
  let d = deg % 360;
  if (d > 180) d -= 360;
  if (d <= -180) d += 360;
  return Math.round(d * 1e6) / 1e6;
}
function radToDeg(rad: number): number {
  return normalizeDeg((rad * 180) / Math.PI);
}
function degToRad(deg: number): number {
  return (deg * Math.PI) / 180;
}
function clone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v)) as T;
}
function defaultSpec(): SceneSpec {
  return {
    schemaVersion: SCENE_SPEC_VERSION,
    units: "m",
    upAxis: "Y",
    meta: { revision: 0, source: "unknown", adapter: "sceneSpec-0.1" },
    entities: [],
    cameras: [],
    stage: { fov: 45, aspect: "9:16", activeCameraId: null },
  };
}
function emptyScene(): SceneSpec {
  return defaultSpec();
}

/** 演员的稳定资产 id（SceneSpec 与 Stage3D 之间的契约） */
export function assetIdForActor(a: StageActor): string {
  if (a.kind === "model") {
    const mid = a.modelId && MODEL_BY_ID.has(a.modelId) ? a.modelId : "cube";
    return `model:${mid}`;
  }
  if (a.kind === "actor") {
    if (a.assetId && (a.assetId.startsWith("character:") || a.assetId.startsWith("humanoid:") || a.assetId.startsWith("actor:"))) return a.assetId;
    return `humanoid:${a.variant || "male_std"}:${a.hairStyle || "none"}`;
  }
  return `prop:${a.kind}`;
}

export function parseAssetId(assetId: string): {
  kind: SceneEntityKind;
  modelId?: string;
  variant?: string;
  hairStyle?: string;
  propKind?: string;
  characterId?: string;
} | null {
  if (assetId.startsWith("character:")) {
    const characterId = assetId.slice("character:".length);
    if (!characterId || characterId.length > 64) return null;
    return { kind: "actor", characterId };
  }
  if (assetId.startsWith("model:")) {
    const modelId = assetId.slice("model:".length);
    if (!MODEL_BY_ID.has(modelId)) return null;
    return { kind: "model", modelId };
  }
  if (assetId.startsWith("humanoid:") || assetId.startsWith("actor:")) {
    const parts = assetId.split(":");
    const variant = parts[1] || "male_std";
    const hairStyle = parts[2] || "none";
    return { kind: "actor", variant, hairStyle };
  }
  if (assetId.startsWith("prop:")) {
    const propKind = assetId.slice("prop:".length);
    if (!(LEGACY_PROP_KINDS as readonly string[]).includes(propKind)) return null;
    return { kind: "prop", propKind };
  }
  return null;
}

function readVec3(raw: unknown, path: string, errors: ValidationIssue[], fallback: Vec3 | null = null): Vec3 | null {
  if (raw == null) return fallback;
  if (!Array.isArray(raw) || raw.length < 3 || raw.slice(0, 3).some((v) => !isFiniteNum(Number(v)))) {
    errors.push(issue("INVALID_VEC3", path, "需要三个有限数值组成的数组 [x,y,z]"));
    return null;
  }
  return [Number(raw[0]), Number(raw[1]), Number(raw[2])];
}

function validateColor(raw: unknown, fallback: string, path: string, warnings: ValidationIssue[]): string {
  if (raw == null) return fallback;
  if (typeof raw === "string" && HEX_RE.test(raw)) return raw;
  warnings.push(issue("INVALID_COLOR", path, `颜色需 #rrggbb，已回退 ${fallback}`));
  return fallback;
}

function defaultName(kind: SceneEntityKind, spec: { modelId?: string; variant?: string; propKind?: string }): string {
  if (kind === "model" && spec.modelId) return MODEL_BY_ID.get(spec.modelId)?.name || spec.modelId;
  if (kind === "actor") return "角色";
  return spec.propKind || "几何体";
}

function defaultColor(kind: SceneEntityKind, spec: { modelId?: string; propKind?: string }, variant?: string): string {
  if (kind === "model" && spec.modelId) return MODEL_BY_ID.get(spec.modelId)?.color || FALLBACK_COLOR;
  if (kind === "actor") return variant === "female_std" ? "#f472b6" : "#f1f5f9";
  return FALLBACK_COLOR;
}

/** 角色路线：只保留有效点，坏点逐条 warning；0 个有效点 ⇒ 丢弃整条路线 */
function normalizeRoute(raw: unknown, path: string, warnings: ValidationIssue[]): SceneRoute | null {
  if (!isObj(raw)) {
    warnings.push(issue("INVALID_ROUTE", path, "route 必须是对象，已忽略"));
    return null;
  }
  const rawPoints = Array.isArray(raw.points) ? raw.points : [];
  if (rawPoints.length > SCENE_LIMITS.maxRoutePoints) {
    warnings.push(issue("ROUTE_TOO_MANY_POINTS", `${path}.points`, `路线点超过 ${SCENE_LIMITS.maxRoutePoints}，只保留前 ${SCENE_LIMITS.maxRoutePoints} 个`));
  }
  const points: Vec3[] = [];
  for (let i = 0; i < rawPoints.length && i < SCENE_LIMITS.maxRoutePoints; i++) {
    const p = rawPoints[i];
    const v = Array.isArray(p)
      ? readVec3(p, `${path}.points[${i}]`, warnings, null)
      : isObj(p)
        ? readVec3(p.pos ?? p.position, `${path}.points[${i}]`, warnings, null)
        : null;
    if (!v) {
      warnings.push(issue("INVALID_ROUTE_POINT", `${path}.points[${i}]`, "路线点无效，已忽略"));
      continue;
    }
    if (Math.abs(v[0]) > SCENE_LIMITS.posXZ || Math.abs(v[2]) > SCENE_LIMITS.posXZ || v[1] < SCENE_LIMITS.posYMin || v[1] > SCENE_LIMITS.posYMax) {
      warnings.push(issue("ROUTE_POINT_OUT_OF_RANGE", `${path}.points[${i}]`, "路线点超出允许范围，已忽略"));
      continue;
    }
    points.push([Math.round(v[0] * 1e6) / 1e6, Math.round(v[1] * 1e6) / 1e6, Math.round(v[2] * 1e6) / 1e6]);
  }
  if (!points.length) {
    warnings.push(issue("EMPTY_ROUTE", path, "路线没有有效点，已忽略"));
    return null;
  }
  let shape: SceneRoute["shape"] = "smooth";
  if (raw.shape === "polyline") shape = "polyline";
  else if (raw.shape != null && raw.shape !== "smooth") warnings.push(issue("INVALID_ROUTE_SHAPE", `${path}.shape`, "shape 仅支持 smooth/polyline，已回退 smooth"));
  let speed: SceneRoute["speed"] = "uniform";
  if (raw.speed === "soft" || raw.speed === "custom") speed = raw.speed;
  else if (raw.speed != null && raw.speed !== "uniform") warnings.push(issue("INVALID_ROUTE_SPEED", `${path}.speed`, "speed 仅支持 uniform/soft/custom，已回退 uniform"));
  let loop = true;
  if (typeof raw.loop === "boolean") loop = raw.loop;
  else if (raw.loop != null) warnings.push(issue("INVALID_ROUTE_LOOP", `${path}.loop`, "loop 必须是布尔值，已按 true 处理"));
  return { points, shape, speed, loop };
}

const ENV_EQUIRECT_DATA_RE = /^data:image\/(?:png|jpe?g|webp|avif);/i;
/** 全景图只接受本地/内联光栅图；远程 URL、data:text/html、带 .. 的路径一律拒绝 */
function normalizeEnvEquirect(raw: unknown, path: string, warnings: ValidationIssue[]): string | undefined {
  if (raw == null) return undefined;
  if (typeof raw !== "string" || !raw.trim()) {
    warnings.push(issue("INVALID_ENV_EQUIRECT", path, "envEquirect 必须是非空字符串，已忽略"));
    return undefined;
  }
  const v = raw.trim();
  if (ENV_EQUIRECT_DATA_RE.test(v)) return v;
  if (v.startsWith("blob:")) return v;
  if (v.startsWith("/assets/") && !v.includes("..")) return v;
  warnings.push(issue("ENV_EQUIRECT_REJECTED", path, "仅接受 data:image/(png|jpg|webp|avif)、blob: 或 /assets/ 本地全景图，远程/其他 URL 已拒绝"));
  return undefined;
}

function normalizeEntity(
  raw: unknown,
  idx: number,
  seenIds: Set<string>,
  errors: ValidationIssue[],
  warnings: ValidationIssue[],
  knownCharacterIds?: ReadonlySet<string>,
): SceneEntity | null {
  const path = `entities[${idx}]`;
  if (!isObj(raw)) {
    errors.push(issue("INVALID_ENTITY", path, "必须是对象"));
    return null;
  }
  const id = typeof raw.id === "string" ? raw.id.trim() : "";
  if (!id || !ID_RE.test(id)) {
    errors.push(issue("INVALID_ID", `${path}.id`, "id 必填，且只能含字母数字 _ . : -（≤64）"));
    return null;
  }
  if (seenIds.has(id)) {
    errors.push(issue("DUPLICATE_ID", `${path}.id`, `id 重复：${id}`));
    return null;
  }
  seenIds.add(id);

  let assetRaw = typeof raw.assetId === "string" ? raw.assetId.trim() : "";
  if (!assetRaw && typeof raw.modelId === "string" && raw.modelId.trim()) assetRaw = `model:${raw.modelId.trim()}`;
  if (!assetRaw && raw.kind === "actor") {
    const variant = typeof raw.variant === "string" && raw.variant ? raw.variant : "male_std";
    const hair = typeof raw.hairStyle === "string" && raw.hairStyle ? raw.hairStyle : "none";
    assetRaw = `humanoid:${variant}:${hair}`;
  }
  if (!assetRaw && typeof raw.kind === "string" && (LEGACY_PROP_KINDS as readonly string[]).includes(raw.kind)) {
    assetRaw = `prop:${raw.kind}`;
  }
  let parsed = parseAssetId(assetRaw);
  if (!parsed && MODEL_BY_ID.has(assetRaw)) {
    // AI 简写：assetId 直接写模型目录 id（如 "wall"）→ 规范化为 model:wall
    assetRaw = `model:${assetRaw}`;
    parsed = parseAssetId(assetRaw);
  }
  if (!parsed) {
    errors.push(issue("UNKNOWN_ASSET", `${path}.assetId`, `未知或缺失的资产：${assetRaw || "(空)"}`));
    return null;
  }
  if (parsed.kind === "actor" && assetRaw.startsWith("character:") && knownCharacterIds && knownCharacterIds.size > 0 && !knownCharacterIds.has(parsed.characterId || "")) {
    errors.push(issue("UNKNOWN_CHARACTER", `${path}.assetId`, `未知角色资产：${assetRaw}`));
    return null;
  }
  if (raw.kind && typeof raw.kind === "string" && raw.kind !== parsed.kind) {
    warnings.push(issue("KIND_MISMATCH", `${path}.kind`, `kind=${raw.kind} 与 assetId 推导类型 ${parsed.kind} 不一致，以 assetId 为准`));
  }

  // position（范围错误，不静默夹取）
  const rawPos = raw.position ?? raw.pos;
  const pos = readVec3(rawPos, `${path}.position`, errors, [0, 0, 0]);
  if (!pos) return null;
  if (Math.abs(pos[0]) > SCENE_LIMITS.posXZ || Math.abs(pos[2]) > SCENE_LIMITS.posXZ || pos[1] < SCENE_LIMITS.posYMin || pos[1] > SCENE_LIMITS.posYMax) {
    errors.push(issue("POSITION_OUT_OF_RANGE", `${path}.position`, "position 超出允许范围（x/z ±500，y -100..200）"));
    return null;
  }

  const rawRot = raw.rotationYDeg ?? raw.rot ?? raw.rotationY ?? 0;
  if (!isFiniteNum(rawRot)) {
    errors.push(issue("INVALID_ROTATION", `${path}.rotationYDeg`, "rotationYDeg 必须是有限数字"));
    return null;
  }
  const rotationYDeg = normalizeDeg(rawRot);

  const rawScale = raw.scale ?? 1;
  if (!isFiniteNum(rawScale)) {
    errors.push(issue("INVALID_SCALE", `${path}.scale`, "scale 必须是有限数字"));
    return null;
  }
  const sMin = parsed.kind === "actor" ? SCENE_LIMITS.actorScaleMin : SCENE_LIMITS.modelScaleMin;
  const sMax = parsed.kind === "actor" ? SCENE_LIMITS.actorScaleMax : SCENE_LIMITS.modelScaleMax;
  const scale = clamp(rawScale, sMin, sMax);
  if (scale !== rawScale) warnings.push(issue("SCALE_CLAMPED", `${path}.scale`, `scale=${rawScale} 超出 ${sMin}..${sMax}，已夹取为 ${scale}`));

  const assetId = assetRaw;
  const fallbackColor = defaultColor(parsed.kind, parsed, parsed.variant);
  const color = validateColor(raw.color, fallbackColor, `${path}.color`, warnings);
  const fallbackName = defaultName(parsed.kind, parsed);
  const name = typeof raw.name === "string" && raw.name.trim() ? raw.name.trim().slice(0, 40) : fallbackName;

  const entity: SceneEntity = {
    id,
    assetId,
    name,
    kind: parsed.kind,
    position: [Math.round(pos[0] * 1e6) / 1e6, Math.round(pos[1] * 1e6) / 1e6, Math.round(pos[2] * 1e6) / 1e6],
    rotationYDeg,
    scale,
    color,
  };

  if (parsed.kind === "actor") {
    entity.variant = typeof raw.variant === "string" && raw.variant.trim() ? raw.variant.trim().slice(0, 30) : (parsed.variant || "male_std");
    entity.hairStyle = typeof raw.hairStyle === "string" && raw.hairStyle.trim() ? raw.hairStyle.trim().slice(0, 30) : (parsed.hairStyle || "none");
    if (isObj(raw.pose)) {
      const pose: Record<string, number> = {};
      let poseOk = true;
      for (const [k, v] of Object.entries(raw.pose)) {
        if (!isFiniteNum(v)) { poseOk = false; break; }
        pose[k] = v;
      }
      if (poseOk) entity.pose = pose;
      else warnings.push(issue("INVALID_POSE", `${path}.pose`, "pose 含非有限数字，已忽略"));
    }
    if (raw.route != null) {
      const route = normalizeRoute(raw.route, `${path}.route`, warnings);
      if (route) entity.route = route;
    }
  } else if (raw.route != null) {
    warnings.push(issue("ROUTE_IGNORED", `${path}.route`, "route 仅支持角色实体（kind=actor），已忽略"));
  }

  if (typeof raw.assetVersion === "string" && /^[A-Za-z0-9_.-]{1,24}$/.test(raw.assetVersion)) {
    entity.assetVersion = raw.assetVersion;
  } else if (raw.assetVersion != null) {
    warnings.push(issue("INVALID_ASSET_VERSION", `${path}.assetVersion`, "assetVersion 只能含字母数字 _ . -（≤24），已忽略"));
  }
  if (parsed.kind === "model" && !entity.assetVersion) entity.assetVersion = MODEL_ASSET_VERSION;

  if (parsed.kind === "model" && parsed.modelId) {
    if (PARAMETRIC_RECT_IDS.has(parsed.modelId)) {
      const rawSize = raw.size ?? raw.dims;
      if (rawSize != null) {
        if (!Array.isArray(rawSize) || rawSize.length < 3 || rawSize.slice(0, 3).some((v) => !isFiniteNum(Number(v)))) {
          errors.push(issue("INVALID_SIZE", `${path}.size`, "size 需要 [宽,高,深] 三个有限数字"));
          return null;
        }
        const size: Vec3 = [0, 0, 0];
        for (let k = 0; k < 3; k++) {
          const v = Number(rawSize[k]);
          size[k] = Math.round(clamp(v, SCENE_LIMITS.dimMin, SCENE_LIMITS.dimMax) * 1e6) / 1e6;
        }
        entity.size = size;
      }
    } else if (raw.size != null || raw.dims != null) {
      warnings.push(issue("SIZE_IGNORED", `${path}.size`, `模型 ${parsed.modelId} 不支持参数化尺寸，已忽略 size（可用整体 scale）`));
    }
  }
  return entity;
}

function normalizeCamera(
  raw: unknown,
  idx: number,
  seenIds: Set<string>,
  errors: ValidationIssue[],
  warnings: ValidationIssue[],
): SceneCamera | null {
  const path = `cameras[${idx}]`;
  if (!isObj(raw)) { errors.push(issue("INVALID_CAMERA", path, "机位必须是对象")); return null; }
  const id = typeof raw.id === "string" ? raw.id.trim() : "";
  if (!id || !ID_RE.test(id)) { errors.push(issue("INVALID_CAMERA_ID", `${path}.id`, "机位 id 必填且合法")); return null; }
  if (seenIds.has(id)) { errors.push(issue("DUPLICATE_CAMERA_ID", `${path}.id`, `机位 id 重复：${id}`)); return null; }
  seenIds.add(id);
  const pos = readVec3(raw.position ?? raw.pos, `${path}.position`, errors, [0, 1.6, 4.5]);
  const lookAt = readVec3(raw.lookAt ?? raw.look ?? raw.target, `${path}.lookAt`, errors, [0, 1.2, 0]);
  if (!pos || !lookAt) return null;
  const rawFov = raw.fov == null ? 45 : raw.fov;
  if (!isFiniteNum(rawFov)) { errors.push(issue("INVALID_FOV", `${path}.fov`, "fov 必须是有限数字")); return null; }
  const fov = clamp(rawFov, 10, 130);
  if (fov !== rawFov) warnings.push(issue("FOV_CLAMPED", `${path}.fov`, `fov 已夹取为 ${fov}`));
  const camera: SceneCamera = {
    id,
    name: typeof raw.name === "string" && raw.name.trim() ? raw.name.trim().slice(0, 40) : id,
    position: [...pos] as Vec3,
    lookAt: [...lookAt] as Vec3,
    fov,
  };
  if (typeof raw.shotSize === "string") camera.shotSize = raw.shotSize.slice(0, 20);
  if (Array.isArray(raw.pathPoints)) {
    const pts: SceneCameraPathPoint[] = [];
    for (let k = 0; k < raw.pathPoints.length; k++) {
      const p = raw.pathPoints[k];
      if (!isObj(p)) { warnings.push(issue("INVALID_CAMERA_PATH_POINT", `${path}.pathPoints[${k}]`, "路径点无效，已忽略")); continue; }
      const pp = readVec3(p.pos ?? p.position, `${path}.pathPoints[${k}].pos`, warnings, null);
      const pl = readVec3(p.look ?? p.lookAt, `${path}.pathPoints[${k}].look`, warnings, null);
      if (pp && pl) pts.push({ pos: pp, look: pl });
    }
    if (pts.length) camera.pathPoints = pts;
  }
  if (raw.pathDuration != null) {
    if (isFiniteNum(raw.pathDuration) && raw.pathDuration >= 0) camera.pathDuration = raw.pathDuration;
    else warnings.push(issue("INVALID_PATH_DURATION", `${path}.pathDuration`, "pathDuration 无效，已忽略"));
  }
  return camera;
}

/** 简单 AABB 重叠预检（仅 warnings，不阻塞写入；忽略地面类/屋顶） */
function checkOverlaps(entities: SceneEntity[], warnings: ValidationIssue[]): void {
  const boxes: { id: string; min: Vec3; max: Vec3 }[] = [];
  for (const e of entities) {
    let dims: Vec3;
    if (e.kind === "model" && e.assetId.startsWith("model:")) {
      const mid = e.assetId.slice("model:".length);
      if (mid === "plane" || mid === "floor_slab" || mid === "roof_gable") continue;
      dims = e.size ?? MODEL_BY_ID.get(mid)?.size ?? [1, 1, 1];
    } else if (e.kind === "actor") {
      dims = [0.5, 1.7, 0.42];
    } else {
      dims = [0.6, 0.6, 0.6];
    }
    const sc = e.scale;
    boxes.push({
      id: e.id,
      min: [e.position[0] - (dims[0] * sc) / 2, e.position[1], e.position[2] - (dims[2] * sc) / 2],
      max: [e.position[0] + (dims[0] * sc) / 2, e.position[1] + dims[1] * sc, e.position[2] + (dims[2] * sc) / 2],
    });
  }
  let emitted = 0;
  for (let i = 0; i < boxes.length && emitted < 40; i++) {
    for (let j = i + 1; j < boxes.length && emitted < 40; j++) {
      const a = boxes[i], b = boxes[j];
      const ix = Math.min(a.max[0], b.max[0]) - Math.max(a.min[0], b.min[0]);
      const iy = Math.min(a.max[1], b.max[1]) - Math.max(a.min[1], b.min[1]);
      const iz = Math.min(a.max[2], b.max[2]) - Math.max(a.min[2], b.min[2]);
      if (ix <= 0.01 || iy <= 0.01 || iz <= 0.01) continue;
      const va = (a.max[0]-a.min[0])*(a.max[1]-a.min[1])*(a.max[2]-a.min[2]);
      const vb = (b.max[0]-b.min[0])*(b.max[1]-b.min[1])*(b.max[2]-b.min[2]);
      const smaller = Math.min(va, vb);
      if (smaller > 0 && (ix * iy * iz) / smaller > 0.25) {
        warnings.push(issue("ENTITIES_OVERLAP", "entities", `实体 ${a.id} 与 ${b.id} 体积重叠 >25%（AXis AABB 近似，仅提示）`));
        emitted++;
      }
    }
  }
}

export type SceneNormalizeOptions = {
  source?: string;
  adapter?: string;
  /** 已知角色 id 集合；传入空集合表示「角色库已加载但为空」 */
  knownCharacterIds?: ReadonlySet<string>;
  /** 严格模式：场景含 character:<id> 而角色库为空时直接拒绝（Agent / 测试用） */
  requireKnownCharacters?: boolean;
};

/** 归一化 + 校验：返回可安全写入的 SceneSpec（即使有 errors，返回的是尽力构造的只读诊断结果） */
export function normalizeSceneSpec(raw: unknown, opts: SceneNormalizeOptions = {}): SceneValidation {
  const errors: ValidationIssue[] = [];
  const warnings: ValidationIssue[] = [];
  const base = emptyScene();
  if (!isObj(raw)) {
    errors.push(issue("INVALID_SCENE", "$", "场景必须是对象"));
    return { scene: base, errors, warnings };
  }
  const sv = raw.schemaVersion;
  if (sv == null) warnings.push(issue("SCHEMA_VERSION_DEFAULTED", "schemaVersion", `缺少 schemaVersion，按 ${SCENE_SPEC_VERSION} 处理`));
  else if (typeof sv !== "string" || sv !== SCENE_SPEC_VERSION) {
    errors.push(issue("UNSUPPORTED_SCHEMA_VERSION", "schemaVersion", `仅支持 SceneSpec ${SCENE_SPEC_VERSION}，收到 ${String(sv)}`));
    return { scene: base, errors, warnings };
  }
  if (raw.units == null) warnings.push(issue("UNITS_DEFAULTED", "units", "缺少 units，按 m 处理"));
  else if (raw.units !== "m") errors.push(issue("UNSUPPORTED_UNITS", "units", "仅支持米（m）"));
  if (raw.upAxis == null) warnings.push(issue("UPAXIS_DEFAULTED", "upAxis", "缺少 upAxis，按 Y 处理"));
  else if (raw.upAxis !== "Y") errors.push(issue("UNSUPPORTED_UPAXIS", "upAxis", "仅支持 upAxis=Y"));
  if (errors.length) return { scene: base, errors, warnings };

  const rawMeta = isObj(raw.meta) ? raw.meta : {};
  const revision = Number.isInteger(rawMeta.revision) && (rawMeta.revision as number) >= 0 ? (rawMeta.revision as number) : 0;
  const meta = {
    revision,
    source: typeof rawMeta.source === "string" && rawMeta.source ? rawMeta.source.slice(0, 60) : (opts.source || "unknown"),
    adapter: typeof rawMeta.adapter === "string" && rawMeta.adapter ? rawMeta.adapter.slice(0, 60) : (opts.adapter || "sceneSpec-0.1"),
  };

  const entities: SceneEntity[] = [];
  const seenIds = new Set<string>();
  if (raw.entities != null && !Array.isArray(raw.entities)) errors.push(issue("INVALID_ENTITIES", "entities", "entities 必须是数组"));
  const rawEntities = Array.isArray(raw.entities) ? raw.entities : [];
  if (rawEntities.length > SCENE_LIMITS.maxEntities) {
    errors.push(issue("TOO_MANY_ENTITIES", "entities", `实体数 ${rawEntities.length} 超过上限 ${SCENE_LIMITS.maxEntities}`));
  }
  let modelCount = 0;
  for (let i = 0; i < rawEntities.length && i < SCENE_LIMITS.maxEntities; i++) {
    const e = normalizeEntity(rawEntities[i], i, seenIds, errors, warnings, opts.knownCharacterIds);
    if (!e) continue;
    if (e.kind === "model") {
      modelCount++;
      if (modelCount > SCENE_LIMITS.maxModelEntities) {
        errors.push(issue("TOO_MANY_MODELS", `entities[${i}]`, `模型实例数超过上限 ${SCENE_LIMITS.maxModelEntities}`));
        break;
      }
    }
    if (e.position[1] < -0.02) warnings.push(issue("BELOW_GROUND", `entities[${i}].position`, `实体 ${e.id} 的 y=${e.position[1]} 位于地面以下`));
    entities.push(e);
  }

  // 角色库真实状态：空集合 ≠ 未提供。含 character:<id> 时不能假装校验过。
  const knownCharacters = opts.knownCharacterIds;
  const hasCharacterAsset = rawEntities.some(
    (e) => isObj(e) && typeof e.assetId === "string" && e.assetId.trim().startsWith("character:"),
  );
  if (hasCharacterAsset) {
    if (opts.requireKnownCharacters && (!knownCharacters || knownCharacters.size === 0)) {
      errors.push(issue("CHARACTER_LIBRARY_EMPTY", "entities", "场景含 character:<id> 资产，但角色库为空；严格模式拒绝应用"));
    } else if (knownCharacters && knownCharacters.size === 0) {
      warnings.push(issue("CHARACTER_LIBRARY_EMPTY", "entities", "角色库为空或未加载：仅做结构校验，character:<id> 资产未验证"));
    }
  }

  const cameras: SceneCamera[] = [];
  const seenCamIds = new Set<string>();
  if (raw.cameras != null && !Array.isArray(raw.cameras)) errors.push(issue("INVALID_CAMERAS", "cameras", "cameras 必须是数组"));
  const rawCams = Array.isArray(raw.cameras) ? raw.cameras : [];
  if (rawCams.length > SCENE_LIMITS.maxCameras) errors.push(issue("TOO_MANY_CAMERAS", "cameras", `机位数超过上限 ${SCENE_LIMITS.maxCameras}`));
  for (let i = 0; i < rawCams.length && i < SCENE_LIMITS.maxCameras; i++) {
    const c = normalizeCamera(rawCams[i], i, seenCamIds, errors, warnings);
    if (c) cameras.push(c);
  }

  const rawStage = isObj(raw.stage) ? raw.stage : {};
  const rawFov = rawStage.fov == null ? 45 : rawStage.fov;
  let fov = 45;
  if (!isFiniteNum(rawFov)) errors.push(issue("INVALID_STAGE_FOV", "stage.fov", "stage.fov 必须是有限数字"));
  else {
    fov = clamp(rawFov, 15, 120);
    if (fov !== rawFov) warnings.push(issue("STAGE_FOV_CLAMPED", "stage.fov", `stage.fov 已夹取为 ${fov}`));
  }
  let aspect = "9:16";
  if (typeof rawStage.aspect === "string") {
    if ((SCENE_ASPECTS as readonly string[]).includes(rawStage.aspect)) aspect = rawStage.aspect;
    else warnings.push(issue("UNSUPPORTED_ASPECT", "stage.aspect", `不支持的画幅 ${rawStage.aspect}，回退 9:16`));
  }
  let activeCameraId: string | null = null;
  if (typeof rawStage.activeCameraId === "string" && rawStage.activeCameraId) {
    if (cameras.some((c) => c.id === rawStage.activeCameraId)) activeCameraId = rawStage.activeCameraId;
    else warnings.push(issue("UNKNOWN_ACTIVE_CAMERA", "stage.activeCameraId", "activeCameraId 不在 cameras 中，已置空"));
  } else if (cameras.length) {
    activeCameraId = cameras[0].id;
  }
  const stage: SceneStageSettings = { fov, aspect, activeCameraId };
  if (typeof rawStage.lightPreset === "string") stage.lightPreset = rawStage.lightPreset.slice(0, 30);
  if (typeof rawStage.groundPreset === "string") stage.groundPreset = rawStage.groundPreset.slice(0, 30);
  const envEquirect = normalizeEnvEquirect(rawStage.envEquirect, "stage.envEquirect", warnings);
  if (envEquirect) stage.envEquirect = envEquirect;

  const scene: SceneSpec = {
    schemaVersion: SCENE_SPEC_VERSION,
    units: "m",
    upAxis: "Y",
    meta,
    entities,
    cameras,
    stage,
  };
  if (isObj(raw.poseTracks)) {
    try { scene.poseTracks = clone(raw.poseTracks); } catch { warnings.push(issue("INVALID_POSE_TRACKS", "poseTracks", "poseTracks 无法序列化，已忽略")); }
  }
  if (!errors.length) checkOverlaps(entities, warnings);
  return { scene, errors, warnings };
}

/**
 * merge 应用：把 incoming 场景合并到 base 上。
 * - 同 id 实体/机位：用 incoming 的字段覆盖（未给字段保留 base 值）
 * - 新 id：追加
 * - base 独有：保留（merge 只加不删；删除请用 patch remove_*）
 * - incoming 内重复 id / 未知资产：整包拒绝，不半应用
 * 返回的 scene.meta.revision 仍为 base 的 revision，由调用方递增。
 */
export function mergeSceneSpec(
  base: SceneSpec,
  incoming: unknown,
  opts: SceneNormalizeOptions = {},
): SceneValidation {
  const errors: ValidationIssue[] = [];
  const warnings: ValidationIssue[] = [];
  if (!isObj(incoming)) {
    errors.push(issue("INVALID_SCENE", "$", "场景必须是对象"));
    return { scene: base, errors, warnings };
  }
  if (incoming.schemaVersion != null && incoming.schemaVersion !== SCENE_SPEC_VERSION) {
    errors.push(issue("UNSUPPORTED_SCHEMA_VERSION", "schemaVersion", `仅支持 SceneSpec ${SCENE_SPEC_VERSION}，收到 ${String(incoming.schemaVersion)}`));
  }
  if (incoming.units != null && incoming.units !== "m") errors.push(issue("UNSUPPORTED_UNITS", "units", "仅支持米（m）"));
  if (incoming.upAxis != null && incoming.upAxis !== "Y") errors.push(issue("UNSUPPORTED_UPAXIS", "upAxis", "仅支持 upAxis=Y"));
  if (incoming.entities != null && !Array.isArray(incoming.entities)) {
    errors.push(issue("INVALID_ENTITIES", "entities", "entities 必须是数组"));
  }
  if (incoming.cameras != null && !Array.isArray(incoming.cameras)) {
    errors.push(issue("INVALID_CAMERAS", "cameras", "cameras 必须是数组"));
  }
  if (incoming.stage != null && !isObj(incoming.stage)) {
    errors.push(issue("INVALID_STAGE", "stage", "stage 必须是对象"));
  }
  if (errors.length) return { scene: base, errors, warnings };

  const entityMap = new Map<string, Record<string, unknown>>();
  for (const e of base.entities) entityMap.set(e.id, clone(e) as unknown as Record<string, unknown>);
  const incomingEntityIds = new Set<string>();
  const rawEntities = incoming.entities == null ? [] : (incoming.entities as unknown[]);
  // 严格模式只针对「本次传入」的 character 资产；base 里已有的角色不因本次模型改动被连带拒绝。
  const incomingHasCharacter = rawEntities.some(
    (e) => isObj(e) && typeof e.assetId === "string" && e.assetId.trim().startsWith("character:"),
  );
  if (incomingHasCharacter && opts.requireKnownCharacters && (!opts.knownCharacterIds || opts.knownCharacterIds.size === 0)) {
    errors.push(issue("CHARACTER_LIBRARY_EMPTY", "entities", "本次合并含 character:<id> 资产，但角色库为空；严格模式拒绝应用"));
    return { scene: base, errors, warnings };
  }
  for (let i = 0; i < rawEntities.length; i++) {
    const raw = rawEntities[i];
    const path = `entities[${i}]`;
    if (!isObj(raw)) { errors.push(issue("INVALID_ENTITY", path, "必须是对象")); continue; }
    const id = typeof raw.id === "string" ? raw.id.trim() : "";
    if (!id || !ID_RE.test(id)) { errors.push(issue("INVALID_ID", `${path}.id`, "id 必填，且只能含字母数字 _ . : -（≤64）")); continue; }
    if (incomingEntityIds.has(id)) { errors.push(issue("DUPLICATE_ID", `${path}.id`, `id 重复：${id}`)); continue; }
    incomingEntityIds.add(id);
    const next = clone(raw) as Record<string, unknown>;
    next.id = id;
    const prev = entityMap.get(id);
    entityMap.set(id, prev ? { ...prev, ...next } : next);
  }

  const cameraMap = new Map<string, Record<string, unknown>>();
  for (const c of base.cameras) cameraMap.set(c.id, clone(c) as unknown as Record<string, unknown>);
  const incomingCameraIds = new Set<string>();
  const rawCameras = incoming.cameras == null ? [] : (incoming.cameras as unknown[]);
  for (let i = 0; i < rawCameras.length; i++) {
    const raw = rawCameras[i];
    const path = `cameras[${i}]`;
    if (!isObj(raw)) { errors.push(issue("INVALID_CAMERA", path, "机位必须是对象")); continue; }
    const id = typeof raw.id === "string" ? raw.id.trim() : "";
    if (!id || !ID_RE.test(id)) { errors.push(issue("INVALID_CAMERA_ID", `${path}.id`, "机位 id 必填且合法")); continue; }
    if (incomingCameraIds.has(id)) { errors.push(issue("DUPLICATE_CAMERA_ID", `${path}.id`, `机位 id 重复：${id}`)); continue; }
    incomingCameraIds.add(id);
    const next = clone(raw) as Record<string, unknown>;
    next.id = id;
    const prev = cameraMap.get(id);
    cameraMap.set(id, prev ? { ...prev, ...next } : next);
  }

  let stage: SceneStageSettings = clone(base.stage);
  if (isObj(incoming.stage)) stage = { ...stage, ...clone(incoming.stage) } as SceneStageSettings;

  const mergedRaw: Record<string, unknown> = {
    schemaVersion: SCENE_SPEC_VERSION,
    units: "m",
    upAxis: "Y",
    meta: { ...base.meta, source: opts.source || base.meta.source, adapter: opts.adapter || base.meta.adapter },
    entities: [...entityMap.values()],
    cameras: [...cameraMap.values()],
    stage,
  };
  if (incoming.poseTracks !== undefined) mergedRaw.poseTracks = clone(incoming.poseTracks);
  else if (base.poseTracks) mergedRaw.poseTracks = clone(base.poseTracks);

  if (errors.length) return { scene: base, errors, warnings };
  // 合并后的整体校验：已有角色/本次角色都照常报 warning；严格拦截已在上面按 incoming 做过。
  return normalizeSceneSpec(mergedRaw, { ...opts, requireKnownCharacters: false });
}

// ── Stage3D ↔ SceneSpec 映射 ─────────────────────────────────────
export type StageSceneSnapshot = {
  actors: StageActor[];
  cameras: StageCamera[];
  fov: number;
  aspect: string;
  activeCamId: string | null;
  lightPreset?: string;
  groundPreset?: string;
  envEquirect?: string | null;
  poseTracks?: Record<string, unknown>;
};

function copyVec(v: [number, number, number]): Vec3 {
  return [v[0], v[1], v[2]];
}

export function stageStateToSceneSpec(
  state: StageSceneSnapshot,
  meta?: { revision?: number; source?: string; adapter?: string },
): SceneSpec {
  const entities: SceneEntity[] = state.actors.map((a) => {
    const kind: SceneEntityKind = a.kind === "model" ? "model" : a.kind === "actor" ? "actor" : "prop";
    const base: SceneEntity = {
      id: a.id,
      assetId: assetIdForActor(a),
      name: a.name,
      kind,
      position: copyVec(a.position),
      rotationYDeg: radToDeg(a.rotationY),
      scale: a.scale,
      color: a.color || FALLBACK_COLOR,
    };
    if (kind === "model") base.assetVersion = a.assetVersion || MODEL_ASSET_VERSION;
    else if (a.assetVersion) base.assetVersion = a.assetVersion;
    if (kind === "model" && a.dims) base.size = copyVec(a.dims);
    if (kind === "actor") {
      base.variant = a.variant || "male_std";
      base.hairStyle = a.hairStyle || "none";
      if (a.pose) {
        const pose: Record<string, number> = {};
        for (const [k, v] of Object.entries(a.pose)) if (isFiniteNum(v)) pose[k] = v;
        if (Object.keys(pose).length) base.pose = pose;
      }
      if (a.route?.points?.length) {
        base.route = {
          points: a.route.points.map(copyVec),
          shape: a.route.shape,
          speed: a.route.speed,
          loop: a.route.loop !== false,
        };
      }
    }
    return base;
  });
  const cameras: SceneCamera[] = state.cameras.map((c) => {
    const out: SceneCamera = {
      id: c.id,
      name: c.name,
      position: copyVec(c.position),
      lookAt: copyVec(c.lookAt),
      fov: c.fov,
    };
    if (c.shotSize) out.shotSize = c.shotSize;
    if (c.pathPoints && c.pathPoints.length) out.pathPoints = c.pathPoints.map((p) => ({ pos: copyVec(p.pos), look: copyVec(p.look) }));
    if (c.pathDuration != null) out.pathDuration = c.pathDuration;
    return out;
  });
  const scene: SceneSpec = {
    schemaVersion: SCENE_SPEC_VERSION,
    units: "m",
    upAxis: "Y",
    meta: {
      revision: meta?.revision ?? 0,
      source: meta?.source || "stage3d",
      adapter: meta?.adapter || "sceneSpec-0.1",
    },
    entities,
    cameras,
    stage: {
      fov: state.fov,
      aspect: state.aspect,
      activeCameraId: state.activeCamId,
      ...(state.lightPreset ? { lightPreset: state.lightPreset } : {}),
      ...(state.groundPreset ? { groundPreset: state.groundPreset } : {}),
      ...(state.envEquirect ? { envEquirect: state.envEquirect } : {}),
    },
  };
  if (state.poseTracks) scene.poseTracks = clone(state.poseTracks);
  return scene;
}

export function sceneSpecToStageState(scene: SceneSpec): StageSceneSnapshot {
  const actors: StageActor[] = [];
  for (const e of scene.entities) {
    const base = {
      id: e.id,
      name: e.name,
      color: e.color,
      position: copyVec(e.position),
      rotationY: degToRad(e.rotationYDeg),
      scale: e.scale,
      ...(e.assetVersion ? { assetVersion: e.assetVersion } : {}),
    };
    if (e.kind === "model") {
      const mid = e.assetId.startsWith("model:") ? e.assetId.slice("model:".length) : "cube";
      actors.push({ ...base, kind: "model", assetId: e.assetId, modelId: mid, ...(e.size ? { dims: copyVec(e.size) } : {}) });
    } else if (e.kind === "actor") {
      actors.push({
        ...base,
        kind: "actor",
        assetId: e.assetId,
        variant: (e.variant || "male_std") as StageActor["variant"],
        hairStyle: (e.hairStyle || "none") as StageActor["hairStyle"],
        ...(e.pose ? { pose: e.pose as unknown as NonNullable<StageActor["pose"]> } : {}),
        ...(e.route && e.route.points.length ? {
          route: {
            points: e.route.points.map(copyVec),
            shape: e.route.shape,
            speed: e.route.speed,
            loop: e.route.loop !== false,
            playing: false,
          },
        } : {}),
      });
    } else {
      const propKind = (e.assetId.startsWith("prop:") ? e.assetId.slice("prop:".length) : "box") as StageActor["kind"];
      actors.push({ ...base, kind: propKind, assetId: e.assetId });
    }
  }
  const cameras: StageCamera[] = scene.cameras.map((c) => ({
    id: c.id,
    name: c.name,
    position: copyVec(c.position),
    lookAt: copyVec(c.lookAt),
    fov: c.fov,
    ...(c.shotSize ? { shotSize: c.shotSize } : {}),
    ...(c.pathPoints && c.pathPoints.length ? { pathPoints: c.pathPoints.map((p) => ({ pos: copyVec(p.pos), look: copyVec(p.look) })) } : {}),
    ...(c.pathDuration != null ? { pathDuration: c.pathDuration } : {}),
  }));
  return {
    actors,
    cameras,
    fov: scene.stage.fov,
    aspect: scene.stage.aspect,
    activeCamId: scene.stage.activeCameraId,
    ...(scene.stage.lightPreset ? { lightPreset: scene.stage.lightPreset } : {}),
    ...(scene.stage.groundPreset ? { groundPreset: scene.stage.groundPreset } : {}),
    ...(scene.stage.envEquirect ? { envEquirect: scene.stage.envEquirect } : {}),
    ...(scene.poseTracks ? { poseTracks: clone(scene.poseTracks) } : {}),
  };
}

// ── 差异 / 增量 patch ────────────────────────────────────────────
function jsonEqual(a: unknown, b: unknown): boolean {
  return JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
}

export function diffSceneSpec(before: SceneSpec, after: SceneSpec): ScenePatch {
  const ops: ScenePatchOp[] = [];
  const oldE = new Map(before.entities.map((e) => [e.id, e]));
  const newE = new Map(after.entities.map((e) => [e.id, e]));
  for (const e of after.entities) {
    const old = oldE.get(e.id);
    if (!old) { ops.push({ op: "add_entity", entity: clone(e) }); continue; }
    if (jsonEqual(old, e)) continue;
    const oldKeys = Object.keys(old).filter((k) => !jsonEqual((old as Record<string, unknown>)[k], (e as Record<string, unknown>)[k]));
    const newHasKey = oldKeys.every((k) => k in e);
    if (!newHasKey) { ops.push({ op: "replace_entity", entity: clone(e) }); continue; }
    const changes: Record<string, unknown> = {};
    for (const k of oldKeys) changes[k] = clone((e as Record<string, unknown>)[k]);
    ops.push({ op: "update_entity", id: e.id, changes: changes as Partial<SceneEntity> });
  }
  for (const old of before.entities) if (!newE.has(old.id)) ops.push({ op: "remove_entity", id: old.id });

  const oldC = new Map(before.cameras.map((c) => [c.id, c]));
  const newC = new Map(after.cameras.map((c) => [c.id, c]));
  for (const c of after.cameras) {
    const old = oldC.get(c.id);
    if (!old) { ops.push({ op: "add_camera", camera: clone(c) }); continue; }
    if (jsonEqual(old, c)) continue;
    const oldKeys = Object.keys(old).filter((k) => !jsonEqual((old as Record<string, unknown>)[k], (c as Record<string, unknown>)[k]));
    const newHasKey = oldKeys.every((k) => k in c);
    if (!newHasKey) { ops.push({ op: "replace_camera", camera: clone(c) }); continue; }
    const changes: Record<string, unknown> = {};
    for (const k of oldKeys) changes[k] = clone((c as Record<string, unknown>)[k]);
    ops.push({ op: "update_camera", id: c.id, changes: changes as Partial<SceneCamera> });
  }
  for (const old of before.cameras) if (!newC.has(old.id)) ops.push({ op: "remove_camera", id: old.id });

  if (!jsonEqual(before.stage, after.stage)) ops.push({ op: "set_stage", stage: clone(after.stage) });
  return { schemaVersion: SCENE_SPEC_VERSION, baseRevision: before.meta.revision, ops };
}

export function applyScenePatch(
  baseInput: SceneSpec,
  patchInput: unknown,
  expectedRevision?: number | null,
): { ok: boolean; scene: SceneSpec; errors: ValidationIssue[]; warnings: ValidationIssue[]; applied: boolean } {
  const errors: ValidationIssue[] = [];
  const warnings: ValidationIssue[] = [];
  if (!isObj(patchInput)) {
    return { ok: false, scene: baseInput, errors: [issue("INVALID_PATCH", "$", "patch 必须是对象")], warnings, applied: false };
  }
  const patch = patchInput as Partial<ScenePatch>;
  if (patch.schemaVersion !== SCENE_SPEC_VERSION) {
    return { ok: false, scene: baseInput, errors: [issue("UNSUPPORTED_PATCH_VERSION", "patch.schemaVersion", `仅支持 ${SCENE_SPEC_VERSION}`)], warnings, applied: false };
  }
  if (!Array.isArray(patch.ops)) {
    return { ok: false, scene: baseInput, errors: [issue("INVALID_PATCH_OPS", "patch.ops", "patch.ops 必须是数组")], warnings, applied: false };
  }
  if (expectedRevision != null && baseInput.meta.revision !== expectedRevision) {
    return {
      ok: false,
      scene: baseInput,
      errors: [issue("REVISION_CONFLICT", "expectedRevision", `场景修订号已变：预期 ${expectedRevision}，当前 ${baseInput.meta.revision}`)],
      warnings,
      applied: false,
    };
  }
  const candidate = clone(baseInput);
  const findEntity = (id: string) => candidate.entities.findIndex((e) => e.id === id);
  const findCamera = (id: string) => candidate.cameras.findIndex((c) => c.id === id);
  for (let i = 0; i < patch.ops.length; i++) {
    const op = patch.ops[i] as ScenePatchOp;
    const path = `patch.ops[${i}]`;
    if (!isObj(op) || typeof op.op !== "string") { errors.push(issue("INVALID_PATCH_OP", path, "操作项缺少 op")); break; }
    if (op.op === "add_entity") {
      if (findEntity(op.entity.id) >= 0) { errors.push(issue("DUPLICATE_ID", `${path}.entity.id`, `已存在实体 ${op.entity.id}`)); break; }
      candidate.entities.push(clone(op.entity));
    } else if (op.op === "remove_entity") {
      const idx = findEntity(op.id); if (idx < 0) { errors.push(issue("UNKNOWN_ENTITY", `${path}.id`, `找不到实体 ${op.id}`)); break; }
      candidate.entities.splice(idx, 1);
    } else if (op.op === "update_entity") {
      const idx = findEntity(op.id); if (idx < 0) { errors.push(issue("UNKNOWN_ENTITY", `${path}.id`, `找不到实体 ${op.id}`)); break; }
      const merged = { ...candidate.entities[idx], ...op.changes, id: op.id };
      candidate.entities[idx] = merged as SceneEntity;
    } else if (op.op === "replace_entity") {
      const idx = findEntity(op.entity.id); if (idx < 0) { errors.push(issue("UNKNOWN_ENTITY", `${path}.entity.id`, `找不到实体 ${op.entity.id}`)); break; }
      candidate.entities[idx] = clone(op.entity);
    } else if (op.op === "add_camera") {
      if (findCamera(op.camera.id) >= 0) { errors.push(issue("DUPLICATE_CAMERA_ID", `${path}.camera.id`, `已存在机位 ${op.camera.id}`)); break; }
      candidate.cameras.push(clone(op.camera));
    } else if (op.op === "remove_camera") {
      const idx = findCamera(op.id); if (idx < 0) { errors.push(issue("UNKNOWN_CAMERA", `${path}.id`, `找不到机位 ${op.id}`)); break; }
      candidate.cameras.splice(idx, 1);
    } else if (op.op === "update_camera") {
      const idx = findCamera(op.id); if (idx < 0) { errors.push(issue("UNKNOWN_CAMERA", `${path}.id`, `找不到机位 ${op.id}`)); break; }
      candidate.cameras[idx] = { ...candidate.cameras[idx], ...op.changes, id: op.id } as SceneCamera;
    } else if (op.op === "replace_camera") {
      const idx = findCamera(op.camera.id); if (idx < 0) { errors.push(issue("UNKNOWN_CAMERA", `${path}.camera.id`, `找不到机位 ${op.camera.id}`)); break; }
      candidate.cameras[idx] = clone(op.camera);
    } else if (op.op === "set_stage") {
      candidate.stage = clone(op.stage);
    } else {
      errors.push(issue("UNKNOWN_PATCH_OP", path, `不支持的操作：${String((op as { op?: unknown }).op)}`)); break;
    }
  }
  if (errors.length) return { ok: false, scene: baseInput, errors, warnings, applied: false };
  const normalized = normalizeSceneSpec(candidate, { source: baseInput.meta.source, adapter: baseInput.meta.adapter });
  if (normalized.errors.length) return { ok: false, scene: baseInput, errors: normalized.errors, warnings: normalized.warnings, applied: false };
  normalized.scene.meta.revision = baseInput.meta.revision + 1;
  return { ok: true, scene: normalized.scene, errors: [], warnings: normalized.warnings, applied: true };
}

export function emptySceneSpec(): SceneSpec {
  return emptyScene();
}
