//
// 3D 导演台 · 程序化模型库（Blender 式添加/摆放的轻量实现）
// ============================================================
// 为什么用程序化几何而不是外部 GLB：
// · 零外部资源、零网络请求，首屏/导演台分包不增体积；
// · 每个条目都有稳定 modelId + 中文名 + 尺寸，AI 可以用极短的场景规格
// （stage3dModelScene: [{modelId:"wall", pos:[0,0,-2], rot:0}]）搭白模预演，
// 不必先生成图片/视频 ⇒ 明显降低视频生成的 token 消耗；
// · 全部模型是「主色可替换」的 MeshStandardMaterial，几何/材质由
// disposeObject3D 正常回收。
//
// 注意：本文件不在 stage3d-core 冻结区；Stage3D.tsx 只做薄接线（3 行）。
//
import { useEffect, useMemo, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import * as THREE from "three";
import type { StageActor } from "./Stage3D";

export type ModelCategoryId = "basic" | "architecture" | "furniture" | "outdoor" | "props";
export type Vec3 = [number, number, number];
export type Rot3 = [number, number, number];

export const MODEL_CATEGORIES: { id: ModelCategoryId; label: string; icon: string }[] = [
  { id: "basic", label: "基础矩形", icon: "▦" },
  { id: "architecture", label: "建筑构件", icon: "▥" },
  { id: "furniture", label: "家具", icon: "▤" },
  { id: "outdoor", label: "自然与户外", icon: "◈" },
  { id: "props", label: "场景道具", icon: "◇" },
];

export type StageModelSpec = {
  id: string;
  name: string;
  category: ModelCategoryId;
  /** 大致包围盒尺寸（宽 × 高 × 深，单位米），供 UI 展示与 AI 排布参考 */
  size: Vec3;
  color: string;
  icon: string;
  keywords: string;
  /** 资产元数据（T1.5）：缺省走目录默认（version 1.0.0 / slots [color] / anchor ground / license builtin-procedural） */
  version?: string;
  slots?: string[];
  anchor?: "ground" | "center";
  license?: string;
  thumbnail?: string;
};

export const MODEL_ASSET_VERSION = "1.0.0";

export type ModelAssetManifest = {
  assetId: string;
  modelId: string;
  name: string;
  category: ModelCategoryId;
  version: string;
  size: Vec3;
  slots: string[];
  anchor: "ground" | "center";
  license: string;
  thumbnail?: string;
  parametric: boolean;
  color: string;
  keywords: string;
};

/** 模型资产清单（稳定 assetId + 版本/槽位/锚点/许可），给 AI/资产包/SceneSpec 共用 */
export function getModelAssetManifest(modelId: string): ModelAssetManifest | null {
  const spec = MODEL_BY_ID.get(modelId);
  if (!spec) return null;
  return {
    assetId: `model:${spec.id}`,
    modelId: spec.id,
    name: spec.name,
    category: spec.category,
    version: spec.version || MODEL_ASSET_VERSION,
    size: [...spec.size] as Vec3,
    slots: spec.slots ? [...spec.slots] : ["color"],
    anchor: spec.anchor || "ground",
    license: spec.license || "builtin-procedural",
    ...(spec.thumbnail ? { thumbnail: spec.thumbnail } : {}),
    parametric: PARAMETRIC_RECT_IDS.has(spec.id),
    color: spec.color,
    keywords: spec.keywords,
  };
}

/** 模型目录：id 是稳定契约（AI prompt / 场景存档都依赖它，禁止改名） */
export const MODEL_CATALOG: StageModelSpec[] = [
  // ── 基础矩形（用户明确要求必须包含） ──────────────────────────
  { id: "cube", name: "立方体", category: "basic", size: [1, 1, 1], color: "#cbd5e1", icon: "■", keywords: "cube box 立方体 方块 正方体 基础 矩形" },
  { id: "cuboid", name: "长方体", category: "basic", size: [1.6, 0.9, 0.8], color: "#94a3b8", icon: "▬", keywords: "cuboid rectangular box 长方体 矩形块 方块 基础" },
  { id: "plane", name: "平面 / 地台", category: "basic", size: [4, 0.04, 4], color: "#8b95a5", icon: "▬", keywords: "plane floor ground 平面 地板 地面 矩形 基础" },
  { id: "panel", name: "薄板", category: "basic", size: [2, 1.2, 0.06], color: "#d7dde6", icon: "▯", keywords: "panel sheet board 薄板 板 墙板 矩形 基础" },
  { id: "beam", name: "横梁 / 长条", category: "basic", size: [3, 0.18, 0.18], color: "#9aa5b1", icon: "━", keywords: "beam bar 横梁 长条 梁 矩形 基础" },
  { id: "column_square", name: "方柱", category: "basic", size: [0.45, 2.6, 0.45], color: "#cbd5e1", icon: "▮", keywords: "column pillar 方柱 矩形柱 柱子 基础" },
  { id: "cylinder", name: "圆柱体", category: "basic", size: [0.8, 1.2, 0.8], color: "#94a3b8", icon: "⬤", keywords: "cylinder 圆柱 圆柱体 基础 几何" },
  { id: "sphere", name: "球体", category: "basic", size: [0.8, 0.8, 0.8], color: "#cbd5e1", icon: "●", keywords: "sphere ball 球体 球 基础 几何" },
  { id: "cone", name: "圆锥体", category: "basic", size: [1.1, 1.2, 1.1], color: "#94a3b8", icon: "▲", keywords: "cone 圆锥 圆锥体 基础 几何" },
  { id: "pyramid", name: "四棱锥", category: "basic", size: [1.4, 1.0, 1.4], color: "#cbd5e1", icon: "◆", keywords: "pyramid 棱锥 金字塔 基础 几何" },
  // ── 建筑构件 ──────────────────────────────────────────────────
  { id: "wall", name: "墙体", category: "architecture", size: [4, 2.8, 0.2], color: "#e2e8f0", icon: "▥", keywords: "wall 墙 墙体 围墙 隔断 建筑" },
  { id: "wall_door", name: "门洞墙", category: "architecture", size: [4, 2.8, 0.2], color: "#e2e8f0", icon: "▣", keywords: "wall door 门洞 门框 门洞墙 建筑" },
  { id: "wall_window", name: "窗墙", category: "architecture", size: [4, 2.8, 0.2], color: "#e2e8f0", icon: "▤", keywords: "window wall 窗 窗户 窗墙 建筑" },
  { id: "floor_slab", name: "地台 / 楼板", category: "architecture", size: [5, 0.2, 4], color: "#7b8794", icon: "▬", keywords: "floor slab platform 地台 楼板 地板 平台 建筑" },
  { id: "roof_gable", name: "双坡屋顶", category: "architecture", size: [4.5, 1.4, 4.2], color: "#a85a4a", icon: "⌂", keywords: "roof 屋顶 双坡屋顶 房顶 建筑" },
  { id: "stairs", name: "楼梯", category: "architecture", size: [1.4, 1.5, 2.0], color: "#b0bac5", icon: "◪", keywords: "stairs steps 楼梯 台阶 梯子 建筑" },
  { id: "railing", name: "栏杆", category: "architecture", size: [2, 1.0, 0.08], color: "#9aa5b1", icon: "▥", keywords: "railing 栏杆 护栏 扶手 建筑" },
  { id: "round_column", name: "罗马柱", category: "architecture", size: [0.5, 2.6, 0.5], color: "#e8e4d9", icon: "▮", keywords: "column pillar 罗马柱 圆柱 柱子 建筑" },
  { id: "door", name: "门扇", category: "architecture", size: [1, 2.1, 0.12], color: "#8b5e3c", icon: "▯", keywords: "door 门 门扇 木门 建筑" },
  { id: "arch", name: "拱门", category: "architecture", size: [2, 2.4, 0.45], color: "#e2e8f0", icon: "∩", keywords: "arch gateway 拱门 门楼 建筑" },
  // ── 家具 ──────────────────────────────────────────────────────
  { id: "table", name: "餐桌", category: "furniture", size: [1.4, 0.76, 0.8], color: "#b08a5a", icon: "▭", keywords: "table desk 餐桌 桌子 桌 家具" },
  { id: "chair", name: "椅子", category: "furniture", size: [0.5, 0.95, 0.5], color: "#9b7653", icon: "🪑", keywords: "chair 椅子 座椅 凳子 家具" },
  { id: "stool", name: "凳子", category: "furniture", size: [0.4, 0.46, 0.4], color: "#9b7653", icon: "▴", keywords: "stool 凳子 圆凳 家具" },
  { id: "sofa", name: "沙发", category: "furniture", size: [1.8, 0.9, 0.85], color: "#5b7c99", icon: "▭", keywords: "sofa couch 沙发 客厅 家具" },
  { id: "bed", name: "床", category: "furniture", size: [1.5, 0.9, 2.0], color: "#d9dde3", icon: "▬", keywords: "bed 床 卧室 家具" },
  { id: "shelf", name: "置物架", category: "furniture", size: [1.0, 1.8, 0.35], color: "#a07850", icon: "▤", keywords: "shelf bookcase 置物架 书架 货架 家具" },
  { id: "cabinet", name: "柜子", category: "furniture", size: [0.9, 1.8, 0.5], color: "#b38b62", icon: "▯", keywords: "cabinet closet 柜子 衣柜 橱柜 家具" },
  { id: "counter", name: "吧台 / 柜台", category: "furniture", size: [2.0, 1.05, 0.7], color: "#8b6b4a", icon: "▭", keywords: "counter bar 吧台 柜台 收银台 家具" },
  { id: "floor_lamp", name: "落地灯", category: "furniture", size: [0.56, 1.66, 0.56], color: "#e8d7b0", icon: "✦", keywords: "lamp light 落地灯 灯 照明 家具" },
  // ── 自然与户外 ────────────────────────────────────────────────
  { id: "tree", name: "树", category: "outdoor", size: [1.6, 2.6, 1.6], color: "#2f8f4e", icon: "♣", keywords: "tree 树 树木 森林 植物 户外" },
  { id: "rock", name: "岩石", category: "outdoor", size: [1.2, 0.7, 1.0], color: "#7a7f87", icon: "⬟", keywords: "rock stone boulder 岩石 石头 户外" },
  { id: "bush", name: "灌木", category: "outdoor", size: [1.2, 0.72, 0.9], color: "#3a9a5a", icon: "♣", keywords: "bush shrub 灌木 草丛 植物 户外" },
  { id: "bench", name: "长椅", category: "outdoor", size: [1.5, 0.9, 0.55], color: "#9b7653", icon: "▭", keywords: "bench 长椅 公园椅 户外" },
  { id: "streetlight", name: "路灯", category: "outdoor", size: [0.86, 2.98, 0.32], color: "#6e7783", icon: "✧", keywords: "streetlight lamp 路灯 街灯 照明 户外" },
  { id: "house", name: "小屋", category: "outdoor", size: [4.5, 3.15, 4.2], color: "#e3d6c0", icon: "⌂", keywords: "house cabin 小屋 房子 建筑 场景" },
  // ── 场景道具 ──────────────────────────────────────────────────
  { id: "crate", name: "木箱", category: "props", size: [0.7, 0.7, 0.7], color: "#b08a5a", icon: "▣", keywords: "crate box 木箱 箱子 货箱 道具" },
  { id: "barrel", name: "圆桶", category: "props", size: [0.62, 0.9, 0.62], color: "#7f8c9a", icon: "⬤", keywords: "barrel drum 圆桶 油桶 桶 道具" },
  { id: "barrier", name: "路障", category: "props", size: [1.2, 0.9, 0.4], color: "#f59e0b", icon: "▰", keywords: "barrier 路障 围栏 施工 道具" },
  { id: "signpost", name: "路牌", category: "props", size: [0.9, 2.0, 0.12], color: "#eab308", icon: "▯", keywords: "signpost sign 路牌 指示牌 标牌 道具" },
  { id: "screen", name: "立式屏幕", category: "props", size: [1.4, 1.3, 0.45], color: "#334155", icon: "▭", keywords: "screen monitor tv 屏幕 电视 显示器 道具" },
];

export const MODEL_BY_ID: ReadonlyMap<string, StageModelSpec> = new Map(MODEL_CATALOG.map((m) => [m.id, m]));
// 注：PARAMETRIC_RECT_IDS 定义在下方，getModelAssetManifest 运行时才读取它，安全。

/** 常见别名（旧习惯 / AI 简写）→ 稳定 id */
const MODEL_ALIASES: Record<string, string> = {
  box: "cube", block: "cube", cube_box: "cuboid", rect: "cuboid", rectangular: "cuboid",
  floor: "plane", ground: "plane", slab: "floor_slab", platform: "floor_slab",
  board: "panel", plank: "panel", bar: "beam", pillar: "column_square", column: "column_square",
  cylinder_round: "cylinder", ball: "sphere", pyramid_square: "pyramid",
  wall_plain: "wall", door_wall: "wall_door", window_wall: "wall_window", roof: "roof_gable",
  stair: "stairs", step: "stairs", fence: "railing", column_round: "round_column", gateway: "arch",
  desk: "table", couch: "sofa", bookcase: "shelf", closet: "cabinet", bar_counter: "counter",
  lamp: "floor_lamp", plant: "bush", stone: "rock", cabin: "house", box_wood: "crate", drum: "barrel",
  sign: "signpost", tv: "screen", monitor: "screen",
};

const HEX_RE = /^#[0-9a-fA-F]{6}$/;
const MAX_PLACEMENTS = 160;

export type NormalizedModelPlacement = {
  modelId: string;
  name: string;
  color: string;
  position: Vec3;
  rotationY: number;
  scale: number;
  /** 仅基础矩形族可自定义宽×高×深（米） */
  size?: Vec3;
};

/** 支持 size:[w,h,d] 参数化宽高的基础矩形族（其余模型只用整体 scale） */
export const PARAMETRIC_RECT_IDS: ReadonlySet<string> = new Set(["cube", "cuboid", "plane", "panel", "beam", "column_square"]);

function num(v: unknown, fallback: number): number {
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : fallback;
}

function clamp(n: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, n));
}

/** 宽松但安全的 AI 场景规格归一化：未知模型逐条报错，不静默造模型 */
export function normalizeModelPlacements(raw: unknown): { items: NormalizedModelPlacement[]; errors: string[] } {
  const list = Array.isArray(raw) ? raw : raw && typeof raw === "object" ? [raw] : [];
  const items: NormalizedModelPlacement[] = [];
  const errors: string[] = [];
  for (let i = 0; i < list.length; i++) {
    if (items.length >= MAX_PLACEMENTS) { errors.push(`超过单次上限 ${MAX_PLACEMENTS} 个模型，其余已忽略`); break; }
    const entry = list[i];
    const obj = (typeof entry === "string" ? { modelId: entry } : entry) as Record<string, unknown> | null;
    if (!obj || typeof obj !== "object") { errors.push(`第 ${i + 1} 项不是模型规格`); continue; }
    const rawId = String(obj.modelId ?? obj.id ?? obj.model ?? obj.type ?? "").trim();
    const modelId = MODEL_ALIASES[rawId] ?? rawId;
    const spec = MODEL_BY_ID.get(modelId);
    if (!spec) { errors.push(`未知模型「${rawId || "?"}」`); continue; }
    const p = obj.pos ?? obj.position;
    let position: Vec3;
    if (Array.isArray(p) && p.length >= 3 && p.slice(0, 3).every((v) => Number.isFinite(Number(v)))) {
      position = [clamp(Number(p[0]), -500, 500), clamp(Number(p[1]), -100, 200), clamp(Number(p[2]), -500, 500)];
    } else if (obj.x != null || obj.y != null || obj.z != null) {
      position = [clamp(num(obj.x, 0), -500, 500), clamp(num(obj.y, 0), -100, 200), clamp(num(obj.z, 0), -500, 500)];
    } else {
      position = [0, 0, 0];
    }
    const rawRot = obj.rot ?? obj.rotY ?? obj.rotationY ?? 0;
    const rotDeg = num(rawRot, 0);
    const rotationY = ((rotDeg % 360) * Math.PI) / 180;
    const scale = clamp(num(obj.scale, 1), 0.1, 6);
    const color = typeof obj.color === "string" && HEX_RE.test(obj.color) ? obj.color : spec.color;
    const name = typeof obj.name === "string" && obj.name.trim() ? obj.name.trim().slice(0, 40) : spec.name;
    let size: Vec3 | undefined;
    const rawSize = obj.size ?? obj.dims;
    if (PARAMETRIC_RECT_IDS.has(spec.id) && rawSize != null) {
      if (Array.isArray(rawSize) && rawSize.length >= 3 && rawSize.slice(0, 3).every((v) => Number.isFinite(Number(v)))) {
        size = [
          clamp(Number(rawSize[0]), 0.05, 30),
          clamp(Number(rawSize[1]), 0.05, 30),
          clamp(Number(rawSize[2]), 0.05, 30),
        ];
      } else {
        errors.push(`第 ${i + 1} 项 size 无效（需 [宽,高,深] 正数）`);
        continue;
      }
    }
    items.push({ modelId, name, color, position, rotationY, scale, ...(size ? { size } : {}) });
  }
  return { items, errors };
}

let modelUidCounter = 0;
export function modelUid(): string {
  modelUidCounter += 1;
  return `m_${Date.now().toString(36)}_${modelUidCounter.toString(36)}`;
}

/** 构造一个模型库演员（纯函数，可单测） */
export function buildModelActor(modelId: string, index = 0, placement?: Partial<NormalizedModelPlacement>): StageActor {
  const spec = MODEL_BY_ID.get(modelId) ?? MODEL_BY_ID.get("cube")!;
  return {
    id: modelUid(),
    name: placement?.name || spec.name,
    kind: "model",
    modelId: spec.id,
    color: placement?.color || spec.color,
    position: placement?.position || [0.8 + (index % 3) * 0.4, 0, 0.8 + Math.floor(index / 3) * 0.4],
    rotationY: placement?.rotationY ?? 0,
    scale: placement?.scale ?? 1,
    ...(placement?.size ? { dims: placement.size } : {}),
  };
}

/**
 * 换资产（A4）：把任意选中实体转成模型库实例，只保留摆放（位置/旋转/缩放）与颜色槽位。
 * 角色/旧几何专属字段（pose/variant/hairStyle/route）整体丢弃，避免「模型却带人体关节」的脏数据往返。
 * 未知 modelId 返回 null（调用方应保持原实体不变，不静默换成 cube）。
 */
export function convertActorToLibraryModel(actor: StageActor, modelId: string): StageActor | null {
  const spec = MODEL_BY_ID.get(modelId);
  if (!spec) return null;
  return {
    id: actor.id,
    name: actor.name,
    kind: "model",
    color: spec.color,
    position: actor.position,
    rotationY: actor.rotationY,
    scale: actor.scale,
    modelId: spec.id,
    assetId: `model:${spec.id}`,
    ...(PARAMETRIC_RECT_IDS.has(spec.id) && actor.dims ? { dims: actor.dims } : {}),
  };
}

/** 把 AI/批量摆放应用到演员数组：clear 只清模型库实例，绝不动人模与机位 */
export function applyModelPlacements(
  actors: StageActor[],
  items: NormalizedModelPlacement[],
  opts: { clear?: boolean; ids?: string[] } = {},
): { actors: StageActor[]; addedIds: string[] } {
  const base = opts.clear ? actors.filter((a) => a.kind !== "model") : actors.slice();
  const added: StageActor[] = items.map((p, i) => {
    const actor = buildModelActor(p.modelId, base.length + i, p);
    if (opts.ids && opts.ids[i]) actor.id = opts.ids[i];
    return actor;
  });
  return { actors: [...base, ...added], addedIds: added.map((a) => a.id) };
}

// ── Three.js 几何构建 ───────────────────────────────────────────
type PartOpts = { rot?: Rot3; roughness?: number; metalness?: number; emissive?: string; opacity?: number; transparent?: boolean; flatShading?: boolean };

function makeMaterial(color: string, opts: PartOpts = {}): THREE.MeshStandardMaterial {
  const mat = new THREE.MeshStandardMaterial({
    color,
    roughness: opts.roughness ?? 0.65,
    metalness: opts.metalness ?? 0,
    flatShading: opts.flatShading ?? false,
  });
  if (opts.emissive) { mat.emissive = new THREE.Color(opts.emissive); mat.emissiveIntensity = 0.55; }
  if (opts.transparent) { mat.transparent = true; mat.opacity = opts.opacity ?? 0.45; }
  return mat;
}

function finishMesh(g: THREE.Group, geo: THREE.BufferGeometry, color: string, pos: Vec3, opts: PartOpts = {}): THREE.Mesh {
  const mesh = new THREE.Mesh(geo, makeMaterial(color, opts));
  mesh.position.set(pos[0], pos[1], pos[2]);
  if (opts.rot) mesh.rotation.set(opts.rot[0], opts.rot[1], opts.rot[2]);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  mesh.userData.propBody = true;
  g.add(mesh);
  return mesh;
}

function addBox(g: THREE.Group, color: string, size: Vec3, pos: Vec3, opts: PartOpts = {}): THREE.Mesh {
  return finishMesh(g, new THREE.BoxGeometry(size[0], size[1], size[2]), color, pos, opts);
}

function addCyl(g: THREE.Group, color: string, rTop: number, rBottom: number, h: number, pos: Vec3, opts: PartOpts & { seg?: number } = {}): THREE.Mesh {
  return finishMesh(g, new THREE.CylinderGeometry(rTop, rBottom, h, opts.seg ?? 20), color, pos, opts);
}

function addSphere(g: THREE.Group, color: string, radius: number, pos: Vec3, opts: PartOpts & { seg?: number; scale?: Vec3 } = {}): THREE.Mesh {
  const mesh = finishMesh(g, new THREE.SphereGeometry(radius, opts.seg ?? 16, 12), color, pos, opts);
  if (opts.scale) mesh.scale.set(opts.scale[0], opts.scale[1], opts.scale[2]);
  return mesh;
}

const DARK = "#2b313a";
const METAL = "#7c8590";
const GLASS = "#8fc7e8";

/** 每种模型的程序化几何：尺寸必须与 MODEL_CATALOG.size 对齐（单测校验） */
export function buildModelGeometry(modelId: string, color: string, size?: Vec3): THREE.Group {
  const g = new THREE.Group();
  switch (modelId) {
    case "cube": { const s = size ?? [1, 1, 1]; addBox(g, color, s, [0, s[1] / 2, 0]); break; }
    case "cuboid": { const s = size ?? [1.6, 0.9, 0.8]; addBox(g, color, s, [0, s[1] / 2, 0]); break; }
    case "plane": { const s = size ?? [4, 0.04, 4]; addBox(g, color, s, [0, s[1] / 2, 0]); break; }
    case "panel": { const s = size ?? [2, 1.2, 0.06]; addBox(g, color, s, [0, s[1] / 2, 0]); break; }
    case "beam": { const s = size ?? [3, 0.18, 0.18]; addBox(g, color, s, [0, s[1] / 2, 0]); break; }
    case "column_square": { const s = size ?? [0.45, 2.6, 0.45]; addBox(g, color, s, [0, s[1] / 2, 0]); break; }
    case "cylinder": addCyl(g, color, 0.4, 0.4, 1.2, [0, 0.6, 0], { seg: 24 }); break;
    case "sphere": addSphere(g, color, 0.4, [0, 0.4, 0], { seg: 20 }); break;
    case "cone": addCyl(g, color, 0, 0.55, 1.2, [0, 0.6, 0], { seg: 24 }); break;
    case "pyramid": addCyl(g, color, 0, 0.99, 1.0, [0, 0.5, 0], { seg: 4, rot: [0, Math.PI / 4, 0], flatShading: true }); break;
    case "wall": addBox(g, color, [4, 2.8, 0.2], [0, 1.4, 0]); break;
    case "wall_door": {
      addBox(g, color, [1.5, 2.8, 0.2], [-1.25, 1.4, 0]);
      addBox(g, color, [1.5, 2.8, 0.2], [1.25, 1.4, 0]);
      addBox(g, color, [1.0, 0.7, 0.2], [0, 2.45, 0]);
      break;
    }
    case "wall_window": {
      addBox(g, color, [4, 0.8, 0.2], [0, 0.4, 0]);
      addBox(g, color, [4, 0.8, 0.2], [0, 2.4, 0]);
      addBox(g, color, [1.0, 1.2, 0.2], [-1.5, 1.4, 0]);
      addBox(g, color, [1.0, 1.2, 0.2], [1.5, 1.4, 0]);
      addBox(g, GLASS, [2, 1.1, 0.04], [0, 1.4, 0], { transparent: true, opacity: 0.35, roughness: 0.15 });
      addBox(g, "#e8edf2", [0.06, 1.2, 0.1], [0, 1.4, 0]);
      addBox(g, "#e8edf2", [2, 0.06, 0.1], [0, 1.4, 0]);
      break;
    }
    case "floor_slab": addBox(g, color, [5, 0.2, 4], [0, 0.1, 0]); break;
    case "roof_gable": {
      const ang = Math.atan2(1.3, 2.2);
      const len = Math.hypot(2.2, 1.3);
      addBox(g, color, [len, 0.12, 4.2], [1.1, 0.72, 0], { rot: [0, 0, -ang] });
      addBox(g, color, [len, 0.12, 4.2], [-1.1, 0.72, 0], { rot: [0, 0, ang] });
      break;
    }
    case "stairs": {
      for (let i = 0; i < 6; i++) {
        const h = (i + 1) * 0.25;
        addBox(g, i % 2 ? "#a3afbc" : color, [1.4, h, 2.0 / 6], [0, h / 2, -1.0 + (i + 0.5) * (2.0 / 6)]);
      }
      break;
    }
    case "railing": {
      addBox(g, color, [2, 0.08, 0.08], [0, 0.96, 0]);
      addBox(g, color, [2, 0.06, 0.06], [0, 0.2, 0]);
      for (const x of [-0.95, -0.475, 0, 0.475, 0.95]) addBox(g, color, [0.06, 1.0, 0.06], [x, 0.5, 0]);
      break;
    }
    case "round_column": {
      addCyl(g, color, 0.25, 0.25, 0.12, [0, 0.06, 0], { seg: 16 });
      addCyl(g, color, 0.19, 0.22, 2.3, [0, 1.27, 0], { seg: 20 });
      addBox(g, color, [0.5, 0.18, 0.5], [0, 2.51, 0]);
      break;
    }
    case "door": {
      addBox(g, color, [1, 2.1, 0.08], [0, 1.05, 0]);
      addBox(g, color, [0.86, 0.86, 0.02], [0, 1.45, 0.05], { roughness: 0.5 });
      addBox(g, color, [0.86, 0.76, 0.02], [0, 0.5, 0.05], { roughness: 0.5 });
      addBox(g, "#d4af6a", [0.06, 0.16, 0.04], [0.36, 1.0, 0.06], { metalness: 0.5 });
      break;
    }
    case "arch": {
      addBox(g, color, [0.45, 2.4, 0.45], [-0.775, 1.2, 0]);
      addBox(g, color, [0.45, 2.4, 0.45], [0.775, 1.2, 0]);
      addBox(g, color, [2.0, 0.4, 0.45], [0, 2.2, 0]);
      break;
    }
    case "table": {
      addBox(g, color, [1.4, 0.06, 0.8], [0, 0.73, 0]);
      for (const x of [-0.62, 0.62]) for (const z of [-0.34, 0.34]) addBox(g, DARK, [0.07, 0.7, 0.07], [x, 0.35, z]);
      break;
    }
    case "chair": {
      addBox(g, color, [0.5, 0.06, 0.5], [0, 0.45, 0]);
      addBox(g, color, [0.5, 0.5, 0.05], [0, 0.7, -0.225]);
      for (const x of [-0.21, 0.21]) for (const z of [-0.21, 0.21]) addBox(g, DARK, [0.04, 0.42, 0.04], [x, 0.21, z]);
      break;
    }
    case "stool": {
      addCyl(g, color, 0.2, 0.2, 0.06, [0, 0.43, 0], { seg: 20 });
      for (const [x, z] of [[-0.15, -0.15], [-0.15, 0.15], [0.15, -0.15], [0.15, 0.15]] as [number, number][]) addBox(g, DARK, [0.04, 0.4, 0.04], [x, 0.2, z]);
      break;
    }
    case "sofa": {
      addBox(g, color, [1.8, 0.42, 0.85], [0, 0.21, 0]);
      addBox(g, color, [1.8, 0.5, 0.2], [0, 0.65, -0.325]);
      addBox(g, color, [0.18, 0.58, 0.85], [-0.81, 0.29, 0]);
      addBox(g, color, [0.18, 0.58, 0.85], [0.81, 0.29, 0]);
      addBox(g, "#e2e8f0", [0.66, 0.1, 0.6], [-0.39, 0.47, 0.05], { roughness: 0.85 });
      addBox(g, "#e2e8f0", [0.66, 0.1, 0.6], [0.39, 0.47, 0.05], { roughness: 0.85 });
      break;
    }
    case "bed": {
      addBox(g, color, [1.5, 0.3, 2.0], [0, 0.15, 0]);
      addBox(g, "#f1f5f9", [1.44, 0.2, 1.94], [0, 0.4, 0]);
      addBox(g, color, [1.5, 0.6, 0.08], [0, 0.6, -0.96]);
      addBox(g, "#ffffff", [0.62, 0.12, 0.32], [0, 0.56, -0.72], { roughness: 0.9 });
      break;
    }
    case "shelf": {
      addBox(g, color, [0.04, 1.8, 0.35], [-0.48, 0.9, 0]);
      addBox(g, color, [0.04, 1.8, 0.35], [0.48, 0.9, 0]);
      addBox(g, "#8b6b4a", [0.92, 1.72, 0.02], [0, 0.9, -0.165]);
      for (const y of [0.02, 0.46, 0.9, 1.34, 1.78]) addBox(g, color, [0.92, 0.04, 0.35], [0, y, 0]);
      break;
    }
    case "cabinet": {
      addBox(g, color, [0.9, 1.8, 0.44], [0, 0.9, 0]);
      addBox(g, "#a8825c", [0.42, 1.7, 0.02], [-0.22, 0.9, 0.23]);
      addBox(g, "#a8825c", [0.42, 1.7, 0.02], [0.22, 0.9, 0.23]);
      addBox(g, "#d4af6a", [0.025, 0.16, 0.02], [-0.04, 0.95, 0.245], { metalness: 0.5 });
      addBox(g, "#d4af6a", [0.025, 0.16, 0.02], [0.04, 0.95, 0.245], { metalness: 0.5 });
      break;
    }
    case "counter": {
      addBox(g, color, [2.0, 1.0, 0.7], [0, 0.5, 0]);
      addBox(g, "#d9d2c5", [2.0, 0.05, 0.7], [0, 1.025, 0], { roughness: 0.3 });
      break;
    }
    case "floor_lamp": {
      addCyl(g, DARK, 0.2, 0.22, 0.04, [0, 0.02, 0], { seg: 20 });
      addCyl(g, METAL, 0.025, 0.025, 1.32, [0, 0.70, 0], { seg: 10, metalness: 0.4 });
      addCyl(g, color, 0.17, 0.28, 0.3, [0, 1.51, 0], { seg: 20, emissive: "#ffe6a8" });
      break;
    }
    case "tree": {
      addCyl(g, "#6b4a2f", 0.09, 0.14, 1.4, [0, 0.7, 0], { seg: 12 });
      addSphere(g, color, 0.8, [0, 1.8, 0], { seg: 18 });
      addSphere(g, color, 0.45, [0.35, 1.55, 0.15], { seg: 14 });
      addSphere(g, color, 0.45, [-0.35, 1.55, -0.15], { seg: 14 });
      break;
    }
    case "rock": {
      const mesh = finishMesh(g, new THREE.IcosahedronGeometry(0.6, 0), color, [0, 0.35, 0], { flatShading: true, roughness: 0.9 });
      mesh.scale.set(1.18, 0.69, 0.98);
      break;
    }
    case "bush": {
      addSphere(g, color, 0.45, [0, 0.36, 0], { seg: 14, scale: [1, 0.8, 1] });
      addSphere(g, color, 0.3, [0.3, 0.3, 0.1], { seg: 12, scale: [1, 0.8, 1] });
      addSphere(g, color, 0.3, [-0.3, 0.3, -0.1], { seg: 12, scale: [1, 0.8, 1] });
      break;
    }
    case "bench": {
      addBox(g, color, [1.5, 0.08, 0.55], [0, 0.48, 0]);
      addBox(g, color, [1.5, 0.35, 0.06], [0, 0.72, -0.245]);
      for (const x of [-0.6, 0.6]) {
        addBox(g, DARK, [0.08, 0.44, 0.5], [x, 0.22, 0]);
        addBox(g, DARK, [0.06, 0.4, 0.06], [x, 0.7, -0.25]);
      }
      break;
    }
    case "streetlight": {
      addCyl(g, DARK, 0.14, 0.16, 0.12, [0, 0.06, 0], { seg: 16 });
      addCyl(g, color, 0.05, 0.065, 2.82, [0, 1.53, 0], { seg: 12, metalness: 0.3 });
      addBox(g, color, [0.6, 0.07, 0.08], [0.25, 2.94, 0], { metalness: 0.3 });
      addBox(g, "#fef3c7", [0.28, 0.12, 0.2], [0.56, 2.88, 0], { emissive: "#ffe6a8", roughness: 0.3 });
      break;
    }
    case "house": {
      addBox(g, color, [3.9, 2.4, 4.0], [0, 1.2, 0]);
      const ang = Math.atan2(0.7, 2.2);
      const len = Math.hypot(2.2, 0.7);
      addBox(g, "#a85a4a", [len, 0.1, 4.2], [1.1, 2.75, 0], { rot: [0, 0, -ang] });
      addBox(g, "#a85a4a", [len, 0.1, 4.2], [-1.1, 2.75, 0], { rot: [0, 0, ang] });
      addBox(g, "#5a3a22", [0.9, 1.9, 0.06], [0, 0.95, 2.0]);
      addBox(g, GLASS, [0.7, 0.7, 0.05], [-1.3, 1.5, 2.01], { transparent: true, opacity: 0.5, roughness: 0.2 });
      addBox(g, GLASS, [0.7, 0.7, 0.05], [1.3, 1.5, 2.01], { transparent: true, opacity: 0.5, roughness: 0.2 });
      break;
    }
    case "crate": {
      addBox(g, color, [0.7, 0.7, 0.7], [0, 0.35, 0]);
      addBox(g, "#8b6b4a", [0.70, 0.08, 0.70], [0, 0.35, 0]);
      break;
    }
    case "barrel": {
      addCyl(g, color, 0.3, 0.3, 0.9, [0, 0.45, 0], { seg: 20, metalness: 0.2 });
      addCyl(g, METAL, 0.31, 0.31, 0.06, [0, 0.16, 0], { seg: 20, metalness: 0.4 });
      addCyl(g, METAL, 0.31, 0.31, 0.06, [0, 0.74, 0], { seg: 20, metalness: 0.4 });
      break;
    }
    case "barrier": {
      addBox(g, color, [1.2, 0.28, 0.06], [0, 0.65, 0]);
      addBox(g, color, [1.2, 0.12, 0.06], [0, 0.35, 0]);
      for (const x of [-0.4, 0.4]) {
        addBox(g, DARK, [0.08, 0.9, 0.08], [x, 0.45, 0]);
        addBox(g, DARK, [0.18, 0.06, 0.4], [x, 0.03, 0]);
      }
      break;
    }
    case "signpost": {
      addCyl(g, METAL, 0.035, 0.04, 2.0, [0, 1.0, 0], { seg: 10, metalness: 0.4 });
      addBox(g, color, [0.9, 0.5, 0.06], [0, 1.65, 0.05]);
      break;
    }
    case "screen": {
      addBox(g, DARK, [0.8, 0.05, 0.45], [0, 0.025, 0]);
      addBox(g, DARK, [0.08, 0.35, 0.08], [0, 0.2, 0]);
      addBox(g, DARK, [1.4, 0.9, 0.08], [0, 0.85, 0]);
      addBox(g, GLASS, [1.28, 0.78, 0.02], [0, 0.85, 0.05], { emissive: "#7dd3fc", roughness: 0.15 });
      break;
    }
    default: addBox(g, color, [1, 1, 1], [0, 0.5, 0]); break;
  }
  g.traverse((ch) => {
    if (ch instanceof THREE.Mesh) { ch.castShadow = true; ch.receiveShadow = true; }
  });
  return g;
}

/** 实例化一个模型库模型（Stage3D 的 makeProp 唯一入口） */
export function makeLibraryModel(modelId: string | undefined, color?: string, dims?: Vec3): THREE.Object3D {
  const spec = (modelId && MODEL_BY_ID.get(modelId)) || MODEL_BY_ID.get("cube")!;
  const useDims = dims && PARAMETRIC_RECT_IDS.has(spec.id) ? dims : undefined;
  const g = buildModelGeometry(spec.id, color || spec.color, useDims);
  g.name = `model:${spec.id}`;
  g.userData.modelId = spec.id;
  g.userData.propBody = true;
  return g;
}

// ── AI 通道：AgentPanel → 3D 导演台（不经过冻结的 store.ts） ─────────────
export type StageModelSceneResult = {
  ok: boolean;
  count: number;
  errors: string[];
  applied: boolean;
  queued: boolean;
  message: string;
};

export type ModelRequest = { items: NormalizedModelPlacement[]; clear: boolean; errors: string[] };
let modelRequestHandler: ((req: ModelRequest) => StageModelSceneResult) | null = null;
const modelPendingRequests: ModelRequest[] = [];

/** 3D 导演台挂载时注册消费端；返回卸载函数 */
export function setStage3dModelHandler(handler: ((req: ModelRequest) => StageModelSceneResult) | null): () => void {
  modelRequestHandler = handler;
  if (handler) {
    while (modelPendingRequests.length) {
      const next = modelPendingRequests.shift()!;
      try { handler(next); } catch { /* 消费端自身异常已由 onStatus 上报 */ }
    }
  }
  return () => { if (modelRequestHandler === handler) modelRequestHandler = null; };
}

/** 给 AI / 自动化调用：摆放或清空模型库实例（只动 kind==="model"，不碰人模/机位） */
export function requestStage3dModelScene(rawItems: unknown, opts: { clear?: boolean } = {}): StageModelSceneResult {
  const { items, errors } = normalizeModelPlacements(rawItems);
  if (!items.length) {
    return { ok: false, count: 0, errors, applied: false, queued: false, message: errors.join("；") || "没有可摆放的模型" };
  }
  const req: ModelRequest = { items, clear: Boolean(opts.clear), errors };
  if (!modelRequestHandler) {
    modelPendingRequests.push(req);
    return { ok: true, count: items.length, errors, applied: false, queued: true, message: `已缓存 ${items.length} 个模型，打开 3D 导演台后自动摆放` };
  }
  const res = modelRequestHandler(req);
  return { ...res, errors: res.errors.length ? res.errors : errors, count: items.length };
}

/** 测试用：清空待处理队列/处理器并读出队列长度 */
export function _resetStage3dModelChannelForTest(): void { modelRequestHandler = null; modelPendingRequests.length = 0; }
export function _pendingStage3dModelCountForTest(): number { return modelPendingRequests.length; }
export function _handleStage3dModelRawForTest(raw: unknown, opts: { clear?: boolean } = {}): StageModelSceneResult {
  const { items, errors } = normalizeModelPlacements(raw);
  if (!items.length) return { ok: false, count: 0, errors, applied: false, queued: false, message: errors.join("；") };
  return { ok: true, count: items.length, errors, applied: true, queued: false, message: "ok" };
}

export type Stage3dModelDeps = {
  setActors: Dispatch<SetStateAction<StageActor[]>>;
  setSelectedId: (id: string | null) => void;
  onStatus: (message: string) => void;
  pushUndo: () => void;
};

/** Stage3D 挂载时消费模型摆放请求（与角色库/灯位通道同风格，但存储在本模块，不碰冻结 store） */
export function useStage3dModelLibrary(deps: Stage3dModelDeps): void {
  const depsRef = useRef(deps);
  depsRef.current = deps;
  useEffect(() => {
    const release = setStage3dModelHandler((req) => {
      const d = depsRef.current;
      try {
        d.pushUndo();
        const ids = req.items.map(() => modelUid());
        let addedIds: string[] = [];
        d.setActors((prev) => {
          const res = applyModelPlacements(prev, req.items, { clear: req.clear, ids });
          addedIds = res.addedIds;
          return res.actors;
        });
        d.setSelectedId(ids[ids.length - 1] ?? null);
        d.onStatus(`已摆放 ${req.items.length} 个模型库模型${req.clear ? "（已清空旧模型）" : ""}${req.errors.length ? `；跳过 ${req.errors.length} 项` : ""}`);
        return { ok: true, count: req.items.length, errors: req.errors, applied: true, queued: false, message: "已摆放" };
      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        d.onStatus(`模型库摆放失败：${msg}`);
        return { ok: false, count: 0, errors: [...req.errors, msg], applied: false, queued: false, message: msg };
      }
    });
    return release;
  }, []);
}

// ── 侧栏 UI：搜索 / 分类 / 点卡片加入场景 ──────────────────────────
export function Stage3dModelLibraryPanel({ onAdd, selectedModel, onSwap }: { onAdd: (modelId: string) => void; selectedModel?: { id: string; name: string; modelId?: string } | null; onSwap?: (modelId: string) => void }) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<"all" | ModelCategoryId>("all");
  const [swapMode, setSwapMode] = useState(false);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return MODEL_CATALOG.filter((m) => {
      if (category !== "all" && m.category !== category) return false;
      if (!q) return true;
      return (m.id + " " + m.name + " " + m.keywords).toLowerCase().includes(q);
    });
  }, [query, category]);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div className="section-title" style={{ marginBottom: 0 }}>模型库 · Blender 式积木</div>
      <p className="muted tiny" style={{ margin: 0 }}>
        点击卡片加入场景；AI 用 <code>stage3dModelScene</code> 一次摆完场景，先白模预演再决定是否生成视频。
      </p>
      <input
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="搜索：墙 / 桌 / cube / 树…"
        style={{ width: "100%", boxSizing: "border-box" }}
        aria-label="搜索模型库"
      />
      <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
        <button type="button" className={`chip${category === "all" ? " on" : ""}`} onClick={() => setCategory("all")}>全部</button>
        {MODEL_CATEGORIES.map((c) => (
          <button key={c.id} type="button" className={`chip${category === c.id ? " on" : ""}`} onClick={() => setCategory(c.id)}>
            {c.label}
          </button>
        ))}
      </div>
      {selectedModel && onSwap ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <button type="button" className={`chip${swapMode ? " on" : ""}`} onClick={() => setSwapMode((v) => !v)}>
            {swapMode ? "退出换资产" : `换资产：当前选中「${selectedModel.name}」`}
          </button>
          {swapMode ? <span className="muted tiny">点下方模型卡片替换选中实体的外观；保留位置/旋转/缩放</span> : null}
        </div>
      ) : null}
      <div className="muted tiny">{filtered.length} / {MODEL_CATALOG.length} 个内置模型</div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 6 }}>
        {filtered.map((m) => (
          <button
            key={m.id}
            type="button"
            title={`${m.name}（${m.id}）· ${m.size.join("×")} m`}
            onClick={() => { if (swapMode && selectedModel && onSwap) onSwap(m.id); else onAdd(m.id); }}
            style={{
              display: "flex", flexDirection: "column", alignItems: "flex-start", gap: 2,
              padding: "6px 7px", borderRadius: 8, cursor: "pointer", textAlign: "left",
              border: "1px solid rgba(148,163,184,.35)", background: "rgba(30,41,59,.55)", color: "inherit",
            }}
          >
            <span style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12 }}>
              <span style={{ color: m.color, fontSize: 15 }}>{m.icon}</span>
              <strong>{m.name}</strong>
            </span>
            <span className="muted tiny" style={{ fontFamily: "monospace" }}>{m.id} · {m.size.join("×")}m</span>
          </button>
        ))}
      </div>
      {filtered.length === 0 ? <p className="muted tiny" style={{ margin: 0 }}>没有匹配的模型，换个关键词试试。</p> : null}
    </div>
  );
}

