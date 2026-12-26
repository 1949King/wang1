//
// 3D 导演台 · 场景 IO 通道 + UTF 面板（2026-12-18，P0）
// 采用模块内队列/订阅（与 stage3dModelLibrary 同风格），不修改冻结 store.ts。
//
import { useEffect, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import type { AspectId, GroundPreset, LightPreset, StageActor, StageCamera } from "./Stage3D";
import type { PoseKeyframe } from "./riggedHumanoid";
import { useCanvasStore } from "./store";
import {
  SCENE_SPEC_VERSION,
  stageStateToSceneSpec,
  normalizeSceneSpec,
  mergeSceneSpec,
  sceneSpecToStageState,
  diffSceneSpec,
  applyScenePatch,
  type SceneSpec,
  type ScenePatch,
  type ValidationIssue,
} from "./sceneSpec";

export type Stage3dSceneIODeps = {
  actors: StageActor[];
  cameras: StageCamera[];
  fov: number;
  aspect: AspectId;
  activeCamId: string | null;
  lightPreset: LightPreset;
  groundPreset: GroundPreset;
  envEquirect: string | null;
  poseTracks: Record<string, PoseKeyframe[]>;
  setActors: Dispatch<SetStateAction<StageActor[]>>;
  setCameras: Dispatch<SetStateAction<StageCamera[]>>;
  setFov: Dispatch<SetStateAction<number>>;
  setAspect: Dispatch<SetStateAction<AspectId>>;
  setActiveCamId: Dispatch<SetStateAction<string | null>>;
  setLightPreset: Dispatch<SetStateAction<LightPreset>>;
  setGroundPreset: Dispatch<SetStateAction<GroundPreset>>;
  setEnvEquirect: Dispatch<SetStateAction<string | null>>;
  setPoseTracks: Dispatch<SetStateAction<Record<string, PoseKeyframe[]>>>;
  setSelectedId: Dispatch<SetStateAction<string | null>>;
  onStatus: (message: string) => void;
  pushUndo: () => void;
  /** 抓取一帧当前 3D 画面（D1 节点内预览）；未就绪返回 null，不伪造图片 */
  capturePreview?: (maxWidth: number) => string | null;
};

export type SceneApplyInput = {
  scene?: unknown;
  patch?: unknown;
  expectedRevision?: number | null;
  dry_run?: boolean;
  source?: string;
  /** replace（默认）整份替换；merge 只加/改，保留当前场景独有实体 */
  mode?: "replace" | "merge";
  /** 严格模式：角色库为空时，含 character:<id> 的场景直接拒绝 */
  requireKnownCharacters?: boolean;
};

export type SceneExportResult = {
  ok: boolean;
  scene?: SceneSpec;
  errors: ValidationIssue[];
  message: string;
};

export type ScenePatchExportResult = {
  ok: boolean;
  patch?: ScenePatch;
  errors: ValidationIssue[];
  message: string;
};

export type SceneApplyResult = {
  ok: boolean;
  applied: boolean;
  queued: boolean;
  dryRun: boolean;
  scene?: SceneSpec;
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
  revision?: number;
  message: string;
};

export type ScenePreviewResult = {
  ok: boolean;
  dataUrl?: string;
  errors: ValidationIssue[];
  message: string;
};

type SceneIOHandler = {
  exportScene: () => SceneExportResult;
  exportPatch: () => ScenePatchExportResult;
  applyScene: (input: SceneApplyInput) => SceneApplyResult;
  previewScene?: (maxWidth: number) => ScenePreviewResult;
};

let sceneIOHandler: SceneIOHandler | null = null;
const pendingSceneApplies: SceneApplyInput[] = [];

export function setStage3dSceneIOHandler(handler: SceneIOHandler | null): () => void {
  sceneIOHandler = handler;
  if (handler) {
    while (pendingSceneApplies.length) {
      const next = pendingSceneApplies.shift()!;
      try { handler.applyScene(next); } catch { /* consumer 通过 onStatus 报错 */ }
    }
  }
  return () => { if (sceneIOHandler === handler) sceneIOHandler = null; };
}

export function requestStage3dSceneExport(): SceneExportResult {
  if (!sceneIOHandler) {
    return { ok: false, errors: [{ code: "STAGE_NOT_MOUNTED", path: "$", message: "3D 导演台尚未打开" }], message: "3D 导演台尚未打开，无法导出场景" };
  }
  return sceneIOHandler.exportScene();
}

export function requestStage3dScenePatch(): ScenePatchExportResult {
  if (!sceneIOHandler) {
    return { ok: false, errors: [{ code: "STAGE_NOT_MOUNTED", path: "$", message: "3D 导演台尚未打开" }], message: "3D 导演台尚未打开，无法导出 patch" };
  }
  return sceneIOHandler.exportPatch();
}

export function requestStage3dSceneApply(input: SceneApplyInput): SceneApplyResult {
  if (!input || typeof input !== "object") {
    return { ok: false, applied: false, queued: false, dryRun: false, errors: [{ code: "INVALID_INPUT", path: "$", message: "缺少 scene 或 patch" }], warnings: [], message: "缺少 scene 或 patch" };
  }
  if (!sceneIOHandler) {
    pendingSceneApplies.push(input);
    return { ok: true, applied: false, queued: true, dryRun: Boolean(input.dry_run), errors: [], warnings: [], message: "已缓存，打开 3D 导演台后自动应用" };
  }
  return sceneIOHandler.applyScene(input);
}

/** 抓取一帧当前 3D 画面，供节点内预览（D1）。未挂载/未就绪一律失败，不缓存、不伪造。 */
export function requestStage3dScenePreview(maxWidth = 320): ScenePreviewResult {
  if (!sceneIOHandler || !sceneIOHandler.previewScene) {
    return { ok: false, errors: [{ code: "STAGE_NOT_MOUNTED", path: "$", message: "3D 导演台尚未打开" }], message: "3D 导演台尚未打开，无法生成预览" };
  }
  const width = Math.max(64, Math.min(640, Math.round(Number(maxWidth) || 320)));
  return sceneIOHandler.previewScene(width);
}

export function _resetStage3dSceneIOForTest(): void {
  sceneIOHandler = null;
  pendingSceneApplies.length = 0;
}
export function _pendingStage3dSceneIOCountForTest(): number { return pendingSceneApplies.length; }

const VALID_LIGHTS: readonly string[] = ["studio-soft", "hard", "golden-hour", "neutral"];
const VALID_GROUNDS: readonly string[] = ["studio-dark", "concrete", "wood", "grass"];

//
// 挂在 Stage3D 的 hook：
// - 保存 lastAppliedBase（最近一次导入/应用后的规范快照，用作 patch 基线）
// - export：把当前 actors/cameras/... 映射成 SceneSpec（revision 来自 hook）
// - apply：scene 全量替换 / patch 增量原子应用 / dry_run 只校验不写入
// - 手动编辑无需逐操作打点：exportPatch 时用 diffSceneSpec(base, current) 计算
//
export function useStage3dSceneIO(deps: Stage3dSceneIODeps): void {
  const depsRef = useRef(deps);
  depsRef.current = deps;
  const revisionRef = useRef(0);
  const baseRef = useRef<SceneSpec | null>(null);
  const storeCharacters = useCanvasStore((s) => s.characters);
  const knownCharRef = useRef(storeCharacters);
  knownCharRef.current = storeCharacters;

  const snapshotOf = (d: Stage3dSceneIODeps, revision: number): SceneSpec =>
    stageStateToSceneSpec(
      {
        actors: d.actors,
        cameras: d.cameras,
        fov: d.fov,
        aspect: d.aspect,
        activeCamId: d.activeCamId,
        ...(d.lightPreset ? { lightPreset: d.lightPreset } : {}),
        ...(d.groundPreset ? { groundPreset: d.groundPreset } : {}),
        ...(d.envEquirect ? { envEquirect: d.envEquirect } : {}),
        poseTracks: d.poseTracks as unknown as Record<string, unknown>,
      },
      { revision, source: "stage3d", adapter: "stageSpec-0.1" },
    );

  useEffect(() => {
    const d0 = depsRef.current;
    revisionRef.current = 0;
    baseRef.current = snapshotOf(d0, 0);

    const applySpecToStage = (scene: SceneSpec, revision: number, source: string) => {
      const d = depsRef.current;
      const mapped = sceneSpecToStageState(scene);
      const cameras = mapped.cameras.length ? mapped.cameras : d.cameras;
      const activeCamId = mapped.cameras.length ? mapped.activeCamId : d.activeCamId;
      d.pushUndo();
      d.setActors(mapped.actors);
      d.setCameras(cameras);
      d.setFov(mapped.fov);
      d.setAspect((mapped.aspect as AspectId) || d.aspect);
      d.setActiveCamId(activeCamId);
      if (mapped.lightPreset && VALID_LIGHTS.includes(mapped.lightPreset)) d.setLightPreset(mapped.lightPreset as LightPreset);
      if (mapped.groundPreset && VALID_GROUNDS.includes(mapped.groundPreset)) d.setGroundPreset(mapped.groundPreset as GroundPreset);
      if (mapped.envEquirect !== undefined) d.setEnvEquirect(mapped.envEquirect);
      d.setPoseTracks((mapped.poseTracks as Record<string, PoseKeyframe[]> | undefined) ?? {});
      d.setSelectedId(mapped.actors.find((a) => a.kind === "actor")?.id ?? mapped.actors[0]?.id ?? null);
      revisionRef.current = revision;
      const canonical = snapshotOf(
        {
          ...d,
          actors: mapped.actors,
          cameras,
          fov: mapped.fov,
          aspect: (mapped.aspect as AspectId) || d.aspect,
          activeCamId,
          lightPreset: mapped.lightPreset && VALID_LIGHTS.includes(mapped.lightPreset) ? (mapped.lightPreset as LightPreset) : d.lightPreset,
          groundPreset: mapped.groundPreset && VALID_GROUNDS.includes(mapped.groundPreset) ? (mapped.groundPreset as GroundPreset) : d.groundPreset,
          envEquirect: mapped.envEquirect !== undefined ? mapped.envEquirect : d.envEquirect,
          poseTracks: (mapped.poseTracks as Record<string, PoseKeyframe[]> | undefined) ?? {},
        },
        revision,
      );
      canonical.meta.source = source;
      baseRef.current = canonical;
      return canonical;
    };

    const release = setStage3dSceneIOHandler({
      exportScene: () => {
        const d = depsRef.current;
        const scene = snapshotOf(d, revisionRef.current);
        return { ok: true, scene, errors: [], message: "已导出当前场景" };
      },
      exportPatch: () => {
        const base = baseRef.current;
        if (!base) return { ok: false, errors: [{ code: "NO_BASE", path: "$", message: "缺少基线快照" }], message: "无法导出 patch" };
        const current = snapshotOf(depsRef.current, revisionRef.current);
        const patch = diffSceneSpec(base, current);
        return { ok: true, patch, errors: [], message: patch.ops.length ? `已生成 ${patch.ops.length} 项增量` : "无变化" };
      },
      applyScene: (input) => {
        const dryRun = Boolean(input.dry_run);
        if (input.scene != null) {
          const knownCharacterIds = new Set(
            knownCharRef.current.map((c) => String(c.id || "")).filter(Boolean),
          );
          const mode = input.mode === "merge" ? "merge" : "replace";
          const d = depsRef.current;
          const normalizeOpts = {
            source: input.source || "agent",
            adapter: "sceneSpec-0.1",
            knownCharacterIds,
            requireKnownCharacters: Boolean(input.requireKnownCharacters),
          };
          const normalized = mode === "merge"
            ? mergeSceneSpec(snapshotOf(d, revisionRef.current), input.scene, normalizeOpts)
            : normalizeSceneSpec(input.scene, normalizeOpts);
          if (normalized.errors.length) {
            return {
              ok: false, applied: false, queued: false, dryRun,
              errors: normalized.errors, warnings: normalized.warnings,
              message: mode === "merge" ? "场景合并校验失败，未修改" : "场景校验失败，未修改",
            };
          }
          const revision = revisionRef.current + 1;
          normalized.scene.meta.revision = revision;
          if (dryRun) {
            return { ok: true, applied: false, queued: false, dryRun: true, scene: normalized.scene, errors: [], warnings: normalized.warnings, revision: revisionRef.current, message: `${mode === "merge" ? "merge " : ""}dry_run 通过：${normalized.scene.entities.length} 个实体，${normalized.scene.cameras.length} 个机位` };
          }
          // 无 camera 的场景保留当前机位（AI 常只给模型不想动镜头）
          const appliedScene = applySpecToStage(normalized.scene, revision, input.source || "agent");
          const dAfter = depsRef.current;
          dAfter.onStatus(`已${mode === "merge" ? "合并" : "应用"}场景 v${revision}：${appliedScene.entities.length} 个实体 · ${appliedScene.cameras.length} 个机位`);
          return { ok: true, applied: true, queued: false, dryRun: false, scene: appliedScene, errors: [], warnings: normalized.warnings, revision, message: mode === "merge" ? "场景已合并" : "场景已应用" };
        }
        if (input.patch != null) {
          const d = depsRef.current;
          const current = snapshotOf(d, revisionRef.current);
          const res = applyScenePatch(current, input.patch, input.expectedRevision ?? null);
          if (!res.ok) {
            return { ok: false, applied: false, queued: false, dryRun, errors: res.errors, warnings: res.warnings, revision: revisionRef.current, message: "patch 校验失败，场景未修改" };
          }
          if (dryRun) {
            return { ok: true, applied: false, queued: false, dryRun: true, scene: res.scene, errors: [], warnings: res.warnings, revision: revisionRef.current, message: `dry_run 通过：${res.scene.entities.length} 个实体` };
          }
          const revision = res.scene.meta.revision;
          const appliedScene = applySpecToStage(res.scene, revision, input.source || "agent");
          d.onStatus(`已应用场景 patch → v${revision}`);
          return { ok: true, applied: true, queued: false, dryRun: false, scene: appliedScene, errors: [], warnings: res.warnings, revision, message: "patch 已应用" };
        }
        return { ok: false, applied: false, queued: false, dryRun, errors: [{ code: "MISSING_SCENE_OR_PATCH", path: "$", message: "需要 scene 或 patch" }], warnings: [], message: "需要 scene 或 patch" };
      },
      previewScene: (maxWidth) => {
        const capture = depsRef.current.capturePreview;
        if (!capture) {
          return { ok: false, errors: [{ code: "PREVIEW_UNAVAILABLE", path: "$", message: "当前 3D 导演台不支持预览帧" }], message: "当前 3D 导演台不支持预览帧" };
        }
        const dataUrl = capture(maxWidth);
        if (!dataUrl) {
          return { ok: false, errors: [{ code: "PREVIEW_NOT_READY", path: "$", message: "3D 画面尚未就绪（未上传或首帧未渲染）" }], message: "3D 画面尚未就绪，无法生成预览" };
        }
        return { ok: true, dataUrl, errors: [], message: `已抓取预览帧（宽 ${maxWidth}px）` };
      },
    });
    return release;
  }, []);
}

/** 侧栏面板：导出/导入场景 JSON 与增量 patch（不需要修改 Stage3D 顶格行数） */
export function Stage3dSceneIOSection() {
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  const [issues, setIssues] = useState<ValidationIssue[]>([]);
  const characterCount = useCanvasStore((s) => s.characters.length);

  const toText = (v: unknown) => JSON.stringify(v, null, 2);
  const doExport = () => {
    const res = requestStage3dSceneExport();
    if (!res.ok || !res.scene) { setMsg(res.message); setIssues(res.errors); return; }
    setText(toText(res.scene));
    setMsg(`已导出当前场景（revision ${res.scene.meta.revision}，${res.scene.entities.length} 个实体）`);
    setIssues([]);
  };
  const doPatch = () => {
    const res = requestStage3dScenePatch();
    if (!res.ok || !res.patch) { setMsg(res.message); setIssues(res.errors); return; }
    setText(toText(res.patch));
    setMsg(res.patch.ops.length ? `已导出增量 patch（${res.patch.ops.length} 项变更）` : "相对导入基线无变化");
    setIssues([]);
  };
  const doImport = () => {
    let parsed: unknown;
    try { parsed = JSON.parse(text); } catch (e) {
      setMsg("JSON 解析失败：" + (e instanceof Error ? e.message : String(e)));
      setIssues([]);
      return;
    }
    const isPatch = Boolean(parsed && typeof parsed === "object" && Array.isArray((parsed as { ops?: unknown }).ops));
    const res = isPatch
      ? requestStage3dSceneApply({ patch: parsed })
      : requestStage3dSceneApply({ scene: parsed });
    setIssues(res.errors);
    setMsg(res.message + (res.queued ? "（3D 导演台尚未挂载）" : ""));
  };
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setMsg("已复制到剪贴板"); }
    catch { setMsg("剪贴板不可用，请手动复制文本框内容"); }
  };

  return (
    <div style={{ marginTop: 10, paddingTop: 8, borderTop: "1px solid rgba(148,163,184,.25)", display: "flex", flexDirection: "column", gap: 6 }}>
      <div className="section-title" style={{ marginBottom: 0 }}>场景 JSON · 双向同步 <span className="muted tiny">v{SCENE_SPEC_VERSION}</span></div>
      <p className="muted tiny" style={{ margin: 0 }}>导出后交给支持 Code2Video 的模型修改；或把 AI 返回的场景/patch JSON 粘贴回来应用。</p>
      {characterCount === 0 ? (
        <p className="muted tiny" style={{ margin: 0 }}>角色库未加载：本次只做结构校验，character:&lt;id&gt; 资产无法验证。</p>
      ) : null}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
        <button type="button" className="chip" onClick={doExport}>导出场景</button>
        <button type="button" className="chip" onClick={doPatch}>导出增量 patch</button>
        <button type="button" className="chip" onClick={doImport} disabled={!text.trim()}>应用到场景</button>
        <button type="button" className="chip" onClick={copy} disabled={!text.trim()}>复制</button>
      </div>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="点「导出场景」生成；或粘贴 AI 返回的 SceneSpec / patch JSON"
        spellCheck={false}
        style={{ width: "100%", boxSizing: "border-box", minHeight: 96, resize: "vertical", fontSize: 11, fontFamily: "monospace", borderRadius: 6 }}
        aria-label="场景 JSON"
      />
      {msg ? <div className="muted tiny" style={{ margin: 0 }}>{msg}</div> : null}
      {issues.length ? (
        <ul className="muted tiny" style={{ margin: 0, paddingLeft: 16 }}>
          {issues.slice(0, 8).map((it, i) => <li key={i}>{it.code} · {it.path}：{it.message}</li>)}
          {issues.length > 8 ? <li>… 共 {issues.length} 条</li> : null}
        </ul>
      ) : null}
    </div>
  );
}
