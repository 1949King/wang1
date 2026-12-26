import { describe, it, expect, beforeEach } from "vitest";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  requestStage3dSceneExport,
  requestStage3dScenePatch,
  requestStage3dSceneApply,
  requestStage3dScenePreview,
  setStage3dSceneIOHandler,
  Stage3dSceneIOSection,
  _resetStage3dSceneIOForTest,
  _pendingStage3dSceneIOCountForTest,
} from "./stage3dSceneIO";
import rawStage3d from "./Stage3D.tsx?raw";
import rawAgentPanel from "./AgentPanel.tsx?raw";
import rawPropFactory from "./stage3dPropFactory.ts?raw";
import rawSceneIO from "./stage3dSceneIO.tsx?raw";

describe("Scene IO 通道", () => {
  beforeEach(() => _resetStage3dSceneIOForTest());

  it("导演台未挂载：导出明确失败，不伪造成功", () => {
    const ex = requestStage3dSceneExport();
    expect(ex.ok).toBe(false);
    expect(ex.errors[0].code).toBe("STAGE_NOT_MOUNTED");
    const patch = requestStage3dScenePatch();
    expect(patch.ok).toBe(false);
    expect(patch.errors[0].code).toBe("STAGE_NOT_MOUNTED");
  });

  it("apply 在导演台未挂载时排队，注册 handler 自动 flush，不丢请求", () => {
    const res = requestStage3dSceneApply({ scene: { schemaVersion: "0.1", entities: [] } });
    expect(res.ok).toBe(true);
    expect(res.queued).toBe(true);
    expect(res.applied).toBe(false);
    expect(_pendingStage3dSceneIOCountForTest()).toBe(1);
    const got: unknown[] = [];
    const release = setStage3dSceneIOHandler({
      exportScene: () => ({ ok: true, scene: { schemaVersion: "0.1", units: "m", upAxis: "Y", meta: { revision: 0, source: "x", adapter: "y" }, entities: [], cameras: [], stage: { fov: 45, aspect: "9:16", activeCameraId: null } }, errors: [], message: "ok" }),
      exportPatch: () => ({ ok: true, patch: { schemaVersion: "0.1", baseRevision: 0, ops: [] }, errors: [], message: "ok" }),
      applyScene: (input) => {
        got.push(input.scene);
        return { ok: true, applied: true, queued: false, dryRun: false, errors: [], warnings: [], message: "applied" };
      },
    });
    expect(_pendingStage3dSceneIOCountForTest()).toBe(0);
    expect(got.length).toBe(1);
    release();
    expect(_pendingStage3dSceneIOCountForTest()).toBe(0);
  });

  it("挂载后：export / patch / apply 同步转发 handler；mode 与严格开关不丢失", () => {
    let got: unknown = null;
    const release = setStage3dSceneIOHandler({
      exportScene: () => ({ ok: true, scene: { schemaVersion: "0.1", units: "m", upAxis: "Y", meta: { revision: 4, source: "stage3d", adapter: "sceneSpec-0.1" }, entities: [], cameras: [], stage: { fov: 45, aspect: "9:16", activeCameraId: null } }, errors: [], message: "已导出当前场景" }),
      exportPatch: () => ({ ok: true, patch: { schemaVersion: "0.1", baseRevision: 4, ops: [] }, errors: [], message: "无变化" }),
      applyScene: (input) => {
        got = input as unknown as Record<string, unknown>;
        return { ok: true, applied: !input.dry_run, queued: false, dryRun: Boolean(input.dry_run), errors: [], warnings: [], revision: 5, message: "ok" };
      },
    });
    expect(requestStage3dSceneExport().scene?.meta.revision).toBe(4);
    expect(requestStage3dScenePatch().patch?.baseRevision).toBe(4);
    const dry = requestStage3dSceneApply({ scene: {}, dry_run: true });
    expect(dry.ok).toBe(true);
    expect(dry.applied).toBe(false);
    expect(dry.dryRun).toBe(true);
    const live = requestStage3dSceneApply({ scene: {}, mode: "merge", requireKnownCharacters: true });
    expect(live.applied).toBe(true);
    const captured = got as Record<string, unknown> | null;
    expect(captured?.mode).toBe("merge");
    expect(captured?.requireKnownCharacters).toBe(true);
    release();
  });
  it("预览帧：未挂载明确失败；挂载后宽度夹在 64–640 并透传 dataUrl", () => {
    const off = requestStage3dScenePreview();
    expect(off.ok).toBe(false);
    expect(off.errors[0].code).toBe("STAGE_NOT_MOUNTED");
    const widths: number[] = [];
    const release = setStage3dSceneIOHandler({
      exportScene: () => ({ ok: true, scene: { schemaVersion: "0.1", units: "m", upAxis: "Y", meta: { revision: 0, source: "x", adapter: "y" }, entities: [], cameras: [], stage: { fov: 45, aspect: "9:16", activeCameraId: null } }, errors: [], message: "ok" }),
      exportPatch: () => ({ ok: true, patch: { schemaVersion: "0.1", baseRevision: 0, ops: [] }, errors: [], message: "ok" }),
      applyScene: () => ({ ok: true, applied: true, queued: false, dryRun: false, errors: [], warnings: [], message: "ok" }),
      previewScene: (maxWidth) => {
        widths.push(maxWidth);
        return { ok: true, dataUrl: "data:image/png;base64,AAAA", errors: [], message: "ok" };
      },
    });
    const res = requestStage3dScenePreview(320);
    expect(res.ok).toBe(true);
    expect(res.dataUrl).toBe("data:image/png;base64,AAAA");
    requestStage3dScenePreview(9999);
    requestStage3dScenePreview(1);
    expect(widths).toEqual([320, 640, 64]);
    release();
  });
});

describe("Scene IO UI / 接线", () => {
  it("面板 SSR 渲染导出/导入/patch 入口", () => {
    const html = renderToStaticMarkup(React.createElement(Stage3dSceneIOSection));
    expect(html).toContain("场景 JSON");
    expect(html).toContain("导出场景");
    expect(html).toContain("导出增量 patch");
    expect(html).toContain("应用到场景");
    expect(html).toContain("角色库未加载");
  });

  it("merge 分支真的接线到 mergeSceneSpec；Agent 严格模式与 merge 参数已传", () => {
    expect(rawSceneIO).toContain("mergeSceneSpec(snapshotOf(d, revisionRef.current), input.scene");
    expect(rawSceneIO).toContain('input.mode === "merge"');
    expect(rawSceneIO).toContain("requireKnownCharacters: Boolean(input.requireKnownCharacters)");
    expect(rawAgentPanel).toContain('mode: params.mode === "merge" ? "merge" : undefined');
    expect(rawAgentPanel).toContain("requireKnownCharacters: true");
  });

  it("Stage3D 真的接线且仍在规模守卫内；AgentPanel 有 3 个新 case", () => {
    expect(rawStage3d).toContain("useStage3dSceneIO({ actors, cameras, fov, aspect, activeCamId, lightPreset, groundPreset, envEquirect, poseTracks");
    expect(rawStage3d).toContain("<Stage3dSceneIOSection />");
    expect(rawStage3d).toContain("makeProp(a.kind, a.color, a.modelId, a.dims)");
    expect(rawStage3d.split("\n").length).toBeLessThanOrEqual(4653);
    expect(rawSceneIO).toContain("d.setEnvEquirect(mapped.envEquirect)");
    expect(rawSceneIO).toContain("previewScene: (maxWidth)");
    expect(rawStage3d).toContain("capturePreview: (maxWidth) =>");
    expect(rawStage3d).toContain("const renderFrame =");
    expect(rawStage3d).toContain("selectedModel={selected ?? null}");
    expect(rawPropFactory).not.toContain("useState");
    expect(rawAgentPanel).toContain('case "stage3dSceneExport":');
    expect(rawAgentPanel).toContain('case "stage3dSceneExportPatch":');
    expect(rawAgentPanel).toContain('case "stage3dSceneApply":');
    expect(rawAgentPanel).toContain("requestStage3dSceneApply({");
  });
});
