import { describe, it, expect, beforeEach } from "vitest";
import * as THREE from "three";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  MODEL_CATALOG,
  MODEL_BY_ID,
  MODEL_CATEGORIES,
  buildModelGeometry,
  makeLibraryModel,
  normalizeModelPlacements,
  applyModelPlacements,
  buildModelActor,
  convertActorToLibraryModel,
  requestStage3dModelScene,
  setStage3dModelHandler,
  _resetStage3dModelChannelForTest,
  _pendingStage3dModelCountForTest,
  Stage3dModelLibraryPanel,
  getModelAssetManifest,
  MODEL_ASSET_VERSION,
} from "./stage3dModelLibrary";
import type { StageActor } from "./Stage3D";
import rawStage3d from "./Stage3D.tsx?raw";
import rawPropFactory from "./stage3dPropFactory.ts?raw";

describe("3D 模型库 · 目录", () => {
  it("id 唯一且分类都存在", () => {
    const ids = MODEL_CATALOG.map((m) => m.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const c of MODEL_CATEGORIES) {
      expect(MODEL_CATALOG.some((m) => m.category === c.id)).toBe(true);
    }
  });

  it("包含基础矩形模型：立方体/长方体/平面/薄板/横梁/方柱", () => {
    for (const id of ["cube", "cuboid", "plane", "panel", "beam", "column_square"]) {
      expect(MODEL_BY_ID.has(id)).toBe(true);
    }
  });

  it("每个模型都能生成非空 Three 组，且实际包围盒与目录尺寸一致", () => {
    const bad: string[] = [];
    for (const spec of MODEL_CATALOG) {
      const g = buildModelGeometry(spec.id, spec.color);
      g.updateMatrixWorld(true);
      let meshes = 0;
      g.traverse((o) => { if (o instanceof THREE.Mesh) meshes++; });
      expect(meshes, spec.id).toBeGreaterThan(0);
      const box = new THREE.Box3();
      const v = new THREE.Vector3();
      g.traverse((o) => {
        if (!(o instanceof THREE.Mesh)) return;
        const pos = o.geometry.getAttribute("position");
        for (let k = 0; k < pos.count; k++) {
          v.fromBufferAttribute(pos, k).applyMatrix4(o.matrixWorld);
          box.expandByPoint(v);
        }
      });
      const size = new THREE.Vector3();
      box.getSize(size);
      for (let i = 0; i < 3; i++) {
        const diff = Math.abs(size.getComponent(i) - spec.size[i]);
        if (!Number.isFinite(size.getComponent(i)) || diff > Math.max(0.03, spec.size[i] * 0.03)) {
          bad.push(`${spec.id} axis${i}: actual=${size.getComponent(i).toFixed(3)} catalog=${spec.size[i]}`);
        }
      }
      expect(box.min.y, spec.id).toBeGreaterThanOrEqual(-0.02);
      expect(box.min.y, spec.id).toBeLessThanOrEqual(0.02);
    }
    expect(bad).toEqual([]);
  });

  it("未知 modelId 的实例回退为立方体并记录实际 modelId", () => {
    const g = makeLibraryModel("no_such_model", "#ff0000");
    expect(g.userData.modelId).toBe("cube");
    expect(g.userData.propBody).toBe(true);
  });
});

describe("3D 模型库 · 资产清单", () => {
  it("资产清单元数据：assetId/版本/槽位/锚点/许可/参数化标记稳定", () => {
    const m = getModelAssetManifest("panel");
    expect(m).not.toBeNull();
    expect(m!.assetId).toBe("model:panel");
    expect(m!.version).toBe(MODEL_ASSET_VERSION);
    expect(m!.slots).toEqual(["color"]);
    expect(m!.anchor).toBe("ground");
    expect(m!.license).toBe("builtin-procedural");
    expect(m!.parametric).toBe(true);
    expect(m!.size).toEqual([2, 1.2, 0.06]);
    expect(getModelAssetManifest("tree")!.parametric).toBe(false);
    expect(getModelAssetManifest("no_such")).toBeNull();
  });
});

describe("3D 模型库 · AI 场景规格", () => {
  it("接受字符串/别名/简写坐标，未知模型逐条报错", () => {
    const r = normalizeModelPlacements([
      "box",
      { id: "wall", pos: [1, 0, -2], rot: 90, scale: 2, color: "#112233" },
      { modelId: "table", x: 2, y: 0, z: 1, rotationY: 45 },
      { modelId: "unknown_thing" },
      "rock",
    ]);
    expect(r.items.map((i) => i.modelId)).toEqual(["cube", "wall", "table", "rock"]);
    expect(r.errors.length).toBe(1);
    expect(r.errors[0]).toContain("unknown_thing");
    expect(r.items[1].position).toEqual([1, 0, -2]);
    expect(r.items[1].rotationY).toBeCloseTo(Math.PI / 2);
    expect(r.items[1].scale).toBe(2);
    expect(r.items[1].color).toBe("#112233");
    expect(r.items[2].rotationY).toBeCloseTo(Math.PI / 4);
  });

  it("scale 夹在 0.1–6，非法颜色回退目录配色，超限截断", () => {
    const r = normalizeModelPlacements([
      { modelId: "cube", scale: 999, color: "red" },
      { modelId: "sphere", scale: 0.001 },
      ...Array.from({ length: 170 }, () => "cube"),
    ]);
    expect(r.items[0].scale).toBe(6);
    expect(r.items[0].color).toBe(MODEL_BY_ID.get("cube")!.color);
    expect(r.items[1].scale).toBe(0.1);
    expect(r.items.length).toBe(160);
    expect(r.errors.some((e) => e.includes("160"))).toBe(true);
  });


  it("基础矩形支持 size:[w,h,d] 参数化，实际包围盒跟随尺寸且旧默认不变", () => {
    const r = normalizeModelPlacements([{ modelId: "panel", size: [3, 2, 0.2] }, { modelId: "cube" }]);
    expect(r.errors).toEqual([]);
    expect(r.items[0].size).toEqual([3, 2, 0.2]);
    expect(r.items[1].size).toBeUndefined();
    const g = buildModelGeometry("panel", "#ffffff", r.items[0].size);
    g.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(g);
    const sz = new THREE.Vector3();
    box.getSize(sz);
    expect(sz.x).toBeCloseTo(3, 3);
    expect(sz.y).toBeCloseTo(2, 3);
    expect(sz.z).toBeCloseTo(0.2, 3);
    expect(box.min.y).toBeCloseTo(0, 3);
    // 非矩形族即使传 size 也走默认尺寸（不报错）
    const r2 = normalizeModelPlacements([{ modelId: "tree", size: [3, 2, 0.2] }]);
    expect(r2.errors).toEqual([]);
    expect(r2.items[0].size).toBeUndefined();
    // 合法矩形族但 size 无效 → 逐条报错跳过
    const r3 = normalizeModelPlacements([{ modelId: "cube", size: [1, "x", 1] }]);
    expect(r3.items.length).toBe(0);
    expect(r3.errors[0]).toContain("size");
  });

  it("applyModelPlacements：clear 只清 model，保留人模与机位；可指定 ids", () => {
    const actors: StageActor[] = [
      { id: "a1", name: "人", kind: "actor", color: "#000000", position: [0, 0, 0], rotationY: 0, scale: 1 },
      { id: "b1", name: "方块", kind: "box", color: "#000000", position: [1, 0, 0], rotationY: 0, scale: 1 },
      { id: "m1", name: "旧模型", kind: "model", modelId: "cube", color: "#000000", position: [2, 0, 0], rotationY: 0, scale: 1 },
    ];
    const items = normalizeModelPlacements([{ modelId: "wall", pos: [0, 0, -1] }, "table"]).items;
    const resent = applyModelPlacements(actors, items, { clear: true, ids: ["m_new_1", "m_new_2"] });
    expect(resent.actors.map((a) => a.id)).toEqual(["a1", "b1", "m_new_1", "m_new_2"]);
    expect(resent.addedIds).toEqual(["m_new_1", "m_new_2"]);
    expect(resent.actors[2].kind).toBe("model");
    expect(resent.actors[2].modelId).toBe("wall");
    expect(resent.actors[3].modelId).toBe("table");
  });

  it("buildModelActor 初始位置有限、modelId 落档", () => {
    const a = buildModelActor("wall", 3);
    expect(a.kind).toBe("model");
    expect(a.modelId).toBe("wall");
    expect(a.position.every((v) => Number.isFinite(v))).toBe(true);
    expect(a.rotationY).toBe(0);
    expect(a.scale).toBe(1);
  });
});

describe("3D 模型库 · 换资产（A4）", () => {
  it("角色 → 模型：保留摆放，清掉 pose/variant/hairStyle/route，dims 只在基础矩形保留", () => {
    const actor: StageActor = {
      id: "a1",
      name: "主角",
      kind: "actor",
      assetId: "character:hero",
      color: "#ffffff",
      position: [1.5, 0, -2],
      rotationY: 0.75,
      scale: 1.2,
      variant: "female_std",
      hairStyle: "long",
      pose: { head: 10 } as unknown as NonNullable<StageActor["pose"]>,
      route: { points: [[0, 0, 0]], shape: "polyline", speed: "soft", playing: true },
      dims: [3, 2, 0.2],
    };
    const next = convertActorToLibraryModel(actor, "wall")!;
    expect(next).toMatchObject({
      id: "a1", name: "主角", kind: "model", modelId: "wall", assetId: "model:wall",
      position: [1.5, 0, -2], rotationY: 0.75, scale: 1.2,
    });
    expect(next.pose).toBeUndefined();
    expect(next.variant).toBeUndefined();
    expect(next.hairStyle).toBeUndefined();
    expect(next.route).toBeUndefined();
    expect(next.dims).toBeUndefined(); // wall 不是基础矩形
    expect(convertActorToLibraryModel(actor, "panel")!.dims).toEqual([3, 2, 0.2]);
  });

  it("旧几何（chair）→ 模型：同样保留摆放；未知 modelId 返回 null 不改原实体", () => {
    const prop: StageActor = {
      id: "p1", name: "椅子", kind: "chair", color: "#9b7653",
      position: [-2, 0, 0], rotationY: 1, scale: 0.8,
    };
    const next = convertActorToLibraryModel(prop, "table")!;
    expect(next.kind).toBe("model");
    expect(next.modelId).toBe("table");
    expect(next.position).toEqual([-2, 0, 0]);
    expect(next.rotationY).toBe(1);
    expect(next.scale).toBe(0.8);
    expect(convertActorToLibraryModel(prop, "not_a_model")).toBeNull();
  });

  it("模型 ↔ 模型：基础矩形之间保留自定义尺寸，换到非矩形则清除", () => {
    const model: StageActor = {
      id: "m1", name: "大板", kind: "model", modelId: "panel", color: "#d7dde6",
      position: [3, 0, 0], rotationY: 0, scale: 1, dims: [3, 2, 0.2],
    };
    expect(convertActorToLibraryModel(model, "cube")!.dims).toEqual([3, 2, 0.2]);
    expect(convertActorToLibraryModel(model, "tree")!.dims).toBeUndefined();
  });
});

describe("3D 模型库 · AI 通道", () => {
  beforeEach(() => _resetStage3dModelChannelForTest());

  it("导演台未挂载时排队，挂载注册 handler 时自动清空队列", () => {
    const res = requestStage3dModelScene([{ modelId: "wall" }, { modelId: "nope" }], { clear: true });
    expect(res.ok).toBe(true);
    expect(res.queued).toBe(true);
    expect(res.count).toBe(1);
    expect(_pendingStage3dModelCountForTest()).toBe(1);
    let gotClear = false;
    let gotCount = 0;
    const release = setStage3dModelHandler((req) => {
      gotClear = req.clear;
      gotCount = req.items.length;
      return { ok: true, count: req.items.length, errors: req.errors, applied: true, queued: false, message: "ok" };
    });
    expect(gotClear).toBe(true);
    expect(gotCount).toBe(1);
    expect(_pendingStage3dModelCountForTest()).toBe(0);
    release();
  });

  it("已挂载时立即消费并回传 applied", () => {
    let handled = 0;
    const unregister = setStage3dModelHandler((req) => {
      handled += req.items.length;
      return { ok: true, count: req.items.length, errors: req.errors, applied: true, queued: false, message: "ok" };
    });
    const res = requestStage3dModelScene([{ modelId: "table", pos: [1, 0, 1] }]);
    expect(res.ok).toBe(true);
    expect(res.applied).toBe(true);
    expect(res.queued).toBe(false);
    expect(handled).toBe(1);
    unregister();
  });

  it("空规格/未知模型不排队且返回 ok:false", () => {
    const res = requestStage3dModelScene([{ modelId: "not_a_model" }]);
    expect(res.ok).toBe(false);
    expect(res.queued).toBe(false);
    expect(res.count).toBe(0);
    expect(_pendingStage3dModelCountForTest()).toBe(0);
  });

  it("Stage3D 真的接入了模型库渲染/面板/消费 hook", () => {
    expect(rawStage3d).toContain('kind: "actor" | "box" | "cylinder" | "sphere" | "half-dome" | "chair" | "table" | "model"');
    expect(rawPropFactory).toContain('if (kind === "model") return makeLibraryModel(modelId, color, dims);');
    expect(rawStage3d).toContain("makeProp(a.kind, a.color, a.modelId, a.dims)");
    expect(rawStage3d).toContain("Stage3dModelLibraryPanel onAdd={addLibraryModel}");
    expect(rawStage3d).toContain("onSwap={swapLibraryModel}");
    expect(rawStage3d).toContain("selectedModel={selected ?? null}");
    expect(rawStage3d).toContain("convertActorToLibraryModel(a, modelId)");
    expect(rawStage3d).not.toContain('a.kind !== "model" || !spec');
    expect(rawStage3d).toContain("useStage3dModelLibrary({ setActors, setSelectedId, onStatus, pushUndo })");
    // 冻结文件行数守卫：改动后仍在基线 +30 以内
    expect(rawStage3d.split("\n").length).toBeLessThanOrEqual(4654);
  });
});

describe("3D 模型库 · 面板", () => {
  it("服务端渲染出目录卡片与 AI 调用提示", () => {
    const html = renderToStaticMarkup(React.createElement(Stage3dModelLibraryPanel, { onAdd: () => {} }));
    expect(html).toContain("模型库");
    expect(html).toContain("立方体");
    expect(html).toContain("长方体");
    expect(html).toContain("stage3dModelScene");
    expect(html).toContain("墙体");
  });
});
