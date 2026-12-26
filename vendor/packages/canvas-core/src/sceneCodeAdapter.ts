// Scene2Video / Code2Video 场景代码适配器（P1 · 2026-12-18）
// 第一版只支持声明式 SceneSpec JSON（从模型回复中提取 JSON 代码块或裸 JSON），不执行任何 JS。
// 受限 Three.js/JS 沙箱属于后续 T1.2，必须先过威胁模型。
import { normalizeSceneSpec, SCENE_SPEC_VERSION, type ScenePatch, type SceneSpec, type ValidationIssue } from "./sceneSpec";

export type SceneCodeParseResult = {
  ok: boolean;
  spec?: SceneSpec;
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
  notes: string[];
};

export type ScenePatchParseResult = {
  ok: boolean;
  patch?: ScenePatch;
  errors: ValidationIssue[];
  notes: string[];
};

/** 去掉模型回复中的 Markdown 代码围栏，依次拿出所有 JSON 候选（json 围栏 / 裸对象） */
export function extractJsonCandidates(raw: string): { candidates: string[]; notes: string[] } {
  const notes: string[] = [];
  const text = (raw || "").trim();
  if (!text) return { candidates: [], notes: ["输入为空"] };
  const candidates: string[] = [];
  const fenceRe = /```(?:json|JSON|jsonc)?\s*([\s\S]*?)```/g;
  let m: RegExpExecArray | null;
  while ((m = fenceRe.exec(text)) !== null) {
    const inner = (m[1] || "").trim();
    if (inner) candidates.push(inner);
  }
  if (/```(?:js|javascript|ts|typescript)\b/i.test(text)) {
    notes.push("检测到 JS/TS 代码块：当前仅支持 SceneSpec JSON，不会执行任意脚本（P1.2 沙箱尚未开放）");
  }
  if (!candidates.length) {
    const f = text.indexOf("{");
    const l = text.lastIndexOf("}");
    if (f >= 0 && l > f) {
      candidates.push(text.slice(f, l + 1).trim());
      notes.push("从说明文字中提取了 JSON 对象");
    }
  }
  if (!candidates.length && text.startsWith("{")) candidates.push(text);
  return { candidates, notes };
}

export function looksLikeSceneSpec(raw: string): boolean {
  const { candidates } = extractJsonCandidates(raw);
  for (const c of candidates) {
    try {
      const obj = JSON.parse(c);
      if (obj && typeof obj === "object" && !Array.isArray(obj)) {
        // patch 也带 schemaVersion；必须先排除 ops，否则会被当成空场景应用
        if (Array.isArray(obj.ops)) continue;
        if (obj.schemaVersion === SCENE_SPEC_VERSION || Array.isArray(obj.entities)) return true;
      }
    } catch { /* 非 JSON，继续 */ }
  }
  return false;
}

/** 是否看起来像增量 patch（对象且 ops 是数组） */
export function looksLikeScenePatch(raw: string): boolean {
  const { candidates } = extractJsonCandidates(raw);
  for (const c of candidates) {
    try {
      const obj = JSON.parse(c);
      if (obj && typeof obj === "object" && !Array.isArray(obj) && Array.isArray(obj.ops)) return true;
    } catch { /* 非 JSON，继续 */ }
  }
  return false;
}

/** 解析模型输出 → 增量 patch 外壳；ops 的逐项校验与应用由 applyScenePatch 原子完成 */
export function parseScenePatchInput(raw: string): ScenePatchParseResult {
  const { candidates, notes } = extractJsonCandidates(raw);
  if (!candidates.length) {
    return { ok: false, errors: [{ code: "NO_JSON_FOUND", path: "$", message: "未找到 patch JSON（支持 json 代码块或裸 JSON）" }], notes };
  }
  let parsed: unknown = null;
  let parseError = "";
  for (const c of candidates) {
    try { parsed = JSON.parse(c); parseError = ""; break; } catch (e) {
      parseError = e instanceof Error ? e.message : String(e);
    }
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    return { ok: false, errors: [{ code: "INVALID_JSON", path: "$", message: "不是合法的 patch JSON 对象：" + (parseError || "需要对象") }], notes };
  }
  const obj = parsed as Record<string, unknown>;
  if (!Array.isArray(obj.ops)) {
    return { ok: false, errors: [{ code: "NOT_A_SCENE_PATCH", path: "$", message: "JSON 缺少 patch 的 ops 数组" }], notes };
  }
  if (obj.schemaVersion != null && obj.schemaVersion !== SCENE_SPEC_VERSION) {
    return { ok: false, errors: [{ code: "UNSUPPORTED_PATCH_VERSION", path: "schemaVersion", message: `仅支持 ${SCENE_SPEC_VERSION}` }], notes };
  }
  return { ok: true, patch: obj as unknown as ScenePatch, errors: [], notes };
}

/** 解析模型输出 → SceneSpec（严格校验，失败不返回可应用 spec） */
export function parseSceneCodeInput(raw: string, opts: { source?: string } = {}): SceneCodeParseResult {
  const { candidates, notes } = extractJsonCandidates(raw);
  if (!candidates.length) {
    return { ok: false, errors: [{ code: "NO_JSON_FOUND", path: "$", message: "未找到 SceneSpec JSON（支持 json 代码块或裸 JSON）" }], warnings: [], notes };
  }
  let parsed: unknown = null;
  let parseError = "";
  for (const c of candidates) {
    try { parsed = JSON.parse(c); parseError = ""; break; } catch (e) {
      parseError = e instanceof Error ? e.message : String(e);
    }
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    return { ok: false, errors: [{ code: "INVALID_JSON", path: "$", message: "不是合法的 SceneSpec JSON 对象：" + (parseError || "需要对象") }], warnings: [], notes };
  }
  const obj = parsed as Record<string, unknown>;
  if (Array.isArray(obj.ops)) {
    return { ok: false, errors: [{ code: "PATCH_NOT_SCENE", path: "$", message: "这是增量 patch JSON，请用 patch 通道应用（避免把场景替换为空）" }], warnings: [], notes };
  }
  if (obj.schemaVersion == null && !Array.isArray(obj.entities)) {
    return { ok: false, errors: [{ code: "NOT_A_SCENE_SPEC", path: "$", message: "JSON 缺少 SceneSpec 的 schemaVersion / entities 字段" }], warnings: [], notes };
  }
  const norm = normalizeSceneSpec(obj, { source: opts.source || "code2video", adapter: "sceneCodeAdapter-0.1" });
  if (norm.errors.length) return { ok: false, errors: norm.errors, warnings: norm.warnings, notes };
  return { ok: true, spec: norm.scene, errors: [], warnings: norm.warnings, notes };
}

/** 规范输出给模型的场景 JSON（2 空格、确定性） */
export function sceneSpecToCanonicalCode(spec: SceneSpec): string {
  return JSON.stringify(spec, null, 2);
}

export function summarizeSceneForHuman(spec: SceneSpec): string {
  const counts = new Map<string, number>();
  for (const e of spec.entities) counts.set(e.assetId, (counts.get(e.assetId) || 0) + 1);
  const parts = [...counts.entries()].sort((a, b) => a[0].localeCompare(b[0])).map(([k, n]) => k + "×" + n);
  return "revision " + spec.meta.revision + " · " + spec.entities.length + " 实体 · " + spec.cameras.length + " 机位" + (parts.length ? " · " + parts.slice(0, 4).join("、") : "");
}
