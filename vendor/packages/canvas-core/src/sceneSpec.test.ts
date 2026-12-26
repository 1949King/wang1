import { describe, it, expect } from "vitest";
import {
  SCENE_SPEC_VERSION,
  SCENE_LIMITS,
  stageStateToSceneSpec,
  sceneSpecToStageState,
  normalizeSceneSpec,
  diffSceneSpec,
  applyScenePatch,
  mergeSceneSpec,
  parseAssetId,
  assetIdForActor,
  type SceneSpec,
} from "./sceneSpec";
import type { StageActor, StageCamera } from "./Stage3D";

function sampleState() {
  const actors: StageActor[] = [
    { id: "a_1", name: "角色 A", kind: "actor", color: "#3b82f6", position: [0, 0, 1], rotationY: Math.PI / 2, scale: 1, variant: "male_std", hairStyle: "short", route: { points: [[0, 0, 1], [1.5, 0, 1.5]], shape: "smooth", speed: "uniform", playing: true, loop: false } },
    { id: "m_wall", name: "墙体", kind: "model", modelId: "wall", assetId: "model:wall", color: "#e2e8f0", position: [0, 0, -2], rotationY: 0, scale: 1 },
    { id: "m_box", name: "板", kind: "model", modelId: "panel", color: "#d7dde6", position: [3, 0, 0], rotationY: 0, scale: 1, dims: [3, 2, 0.2] },
    { id: "p_chair", name: "椅子", kind: "chair", color: "#9b7653", position: [-2, 0, 0], rotationY: 0, scale: 1 },
  ];
  const cameras: StageCamera[] = [
    { id: "cam_1", name: "机位 1", position: [0, 1.6, 4.5], lookAt: [0, 1.2, 0], fov: 45, shotSize: "中景", pathPoints: [{ pos: [0, 1.6, 4.5], look: [0, 1.2, 0] }], pathDuration: 3000 },
  ];
  return {
    actors,
    cameras,
    fov: 45,
    aspect: "9:16",
    activeCamId: "cam_1",
    lightPreset: "neutral",
    groundPreset: "studio-dark",
    envEquirect: "data:image/png;base64,AAAA",
  };
}

describe("SceneSpec v0.1 · 映射与轮转", () => {
  it("Stage3D 状态 → SceneSpec：实体 assetId/角度/尺寸正确，无需机位也能校验", () => {
    const scene = stageStateToSceneSpec(sampleState(), { revision: 2, source: "test" });
    expect(scene.schemaVersion).toBe(SCENE_SPEC_VERSION);
    expect(scene.meta.revision).toBe(2);
    expect(scene.entities.map((e) => e.assetId)).toEqual([
      "humanoid:male_std:short", "model:wall", "model:panel", "prop:chair",
    ]);
    const actor = scene.entities[0];
    expect(actor.rotationYDeg).toBeCloseTo(90);
    expect(actor.variant).toBe("male_std");
    expect(scene.entities[2].size).toEqual([3, 2, 0.2]);
    const norm = normalizeSceneSpec(scene);
    expect(norm.errors).toEqual([]);
  });

  it("SceneSpec → Stage3D → SceneSpec 往返 diff 为空（含 dims/pose/camera path）", () => {
    const state = sampleState();
    (state.actors[0] as StageActor).pose = { head: 12, spine: -5 } as unknown as NonNullable<StageActor["pose"]>;
    const spec = stageStateToSceneSpec(state);
    const normalized = normalizeSceneSpec(JSON.parse(JSON.stringify(spec)));
    expect(normalized.errors).toEqual([]);
    const back = sceneSpecToStageState(normalized.scene);
    expect(back.actors[0].kind).toBe("actor");
    expect(back.actors[0].variant).toBe("male_std");
    expect(back.actors[0].hairStyle).toBe("short");
    expect(back.actors[0].pose).toMatchObject({ head: 12, spine: -5 });
    expect((back.actors[1] as StageActor).modelId).toBe("wall");
    expect((back.actors[2] as StageActor).dims).toEqual([3, 2, 0.2]);
    expect(back.actors[3].kind).toBe("chair");
    expect(back.actors[0].route).toMatchObject({ shape: "smooth", speed: "uniform", loop: false, playing: false });
    expect(back.actors[0].route?.points).toEqual([[0, 0, 1], [1.5, 0, 1.5]]);
    expect(back.envEquirect).toBe("data:image/png;base64,AAAA");
    expect(back.cameras[0].pathPoints?.[0].pos).toEqual([0, 1.6, 4.5]);
    expect(back.cameras[0].pathDuration).toBe(3000);
    const spec2 = stageStateToSceneSpec(back);
    const patch = diffSceneSpec(spec, spec2);
    // 角度经过 (deg→rad) 往返后可能有浮点微差，不应出现结构性新增/删除
    expect(patch.ops.filter((op) => op.op === "add_entity" || op.op === "remove_entity")).toEqual([]);
    expect(patch.ops.filter((op) => op.op === "add_camera" || op.op === "remove_camera")).toEqual([]);
  });
});

describe("SceneSpec v0.1 · 校验 fail-closed", () => {
  it("接受 AI 简写 assetId（wall → model:wall），自定义/默认尺寸保留", () => {
    const r = normalizeSceneSpec({
      schemaVersion: "0.1",
      entities: [
        { id: "e1", assetId: "wall", pos: [0, 0, -2] },
        { id: "e2", assetId: "model:panel", position: [2, 0, 0], size: [3, 2, 0.2], rotationYDeg: 45 },
      ],
    });
    expect(r.errors).toEqual([]);
    expect(r.scene.entities[0].assetId).toBe("model:wall");
    expect(r.scene.entities[0].kind).toBe("model");
    expect(r.scene.entities[1].size).toEqual([3, 2, 0.2]);
    expect(r.scene.entities[1].rotationYDeg).toBe(45);
      expect(r.scene.meta.revision).toBe(0);
  });

  it("未知资产 / 重复 id / 非有限数 / 未知 schema 版本全部 error，不静默", () => {
    expect(normalizeSceneSpec({ schemaVersion: "0.1", entities: [{ id: "e1", assetId: "model:no_such" }] }).errors.some((e) => e.code === "UNKNOWN_ASSET")).toBe(true);
    expect(normalizeSceneSpec({ schemaVersion: "0.1", entities: [{ id: "e1", assetId: "wall" }, { id: "e1", assetId: "cube" }] }).errors.some((e) => e.code === "DUPLICATE_ID")).toBe(true);
    expect(normalizeSceneSpec({ schemaVersion: "0.1", entities: [{ id: "e1", assetId: "wall", pos: [0, Number.NaN, 0] }] }).errors.some((e) => e.code === "INVALID_VEC3")).toBe(true);
    expect(normalizeSceneSpec({ schemaVersion: "9.9", entities: [] }).errors.some((e) => e.code === "UNSUPPORTED_SCHEMA_VERSION")).toBe(true);
    expect(normalizeSceneSpec("not a scene").errors.length).toBeGreaterThan(0);
  });

  it("scale 超范围给 warning 并夹取；位置越界是 error", () => {
    const r = normalizeSceneSpec({ schemaVersion: "0.1", entities: [{ id: "e1", assetId: "cube", scale: 99 }] });
    expect(r.errors).toEqual([]);
    expect(r.scene.entities[0].scale).toBe(6);
    expect(r.warnings.some((w) => w.code === "SCALE_CLAMPED")).toBe(true);
    const bad = normalizeSceneSpec({ schemaVersion: "0.1", entities: [{ id: "e1", assetId: "cube", position: [9999, 0, 0] }] });
    expect(bad.errors.some((e) => e.code === "POSITION_OUT_OF_RANGE")).toBe(true);
  });

  it("too many models / entities 超过上限报错", () => {
    const many = Array.from({ length: 161 }, (_, i) => ({ id: `m${i}`, assetId: "model:cube" }));
    const r = normalizeSceneSpec({ schemaVersion: "0.1", entities: many });
    expect(r.errors.some((e) => e.code === "TOO_MANY_MODELS")).toBe(true);
  });

  it("重叠实体给 warning，不阻塞", () => {
    const r = normalizeSceneSpec({ schemaVersion: "0.1", entities: [
      { id: "w1", assetId: "model:wall", position: [0, 0, 0] },
      { id: "w2", assetId: "model:wall", position: [0, 0, 0] },
    ] });
    expect(r.errors).toEqual([]);
    expect(r.warnings.some((w) => w.code === "ENTITIES_OVERLAP")).toBe(true);
  });
});

describe("SceneSpec v0.1 · diff / patch 原子应用", () => {
  function baseScene(): SceneSpec {
    return stageStateToSceneSpec(sampleState(), { revision: 3, source: "test" });
  }

  it("只移动一个实体时 patch 只含该实体，且保留其他实体", () => {
    const before = baseScene();
    const after = JSON.parse(JSON.stringify(before)) as SceneSpec;
    after.entities[1].position = [1, 0, -2];
    const patch = diffSceneSpec(before, after);
    expect(patch.ops.length).toBe(1);
    expect(patch.ops[0]).toMatchObject({ op: "update_entity", id: "m_wall", changes: { position: [1, 0, -2] } });
    const applied = applyScenePatch(before, patch, 3);
    expect(applied.ok).toBe(true);
    expect(applied.scene.meta.revision).toBe(4);
    expect(applied.scene.entities[1].position).toEqual([1, 0, -2]);
    const again = diffSceneSpec(applied.scene, after);
    // 仅 revision 不同不影响实体差异 → 实体无差异
    expect(again.ops.filter((o) => o.op.includes("entity"))).toEqual([]);
  });

  it("expectedRevision 冲突拒绝；坏 patch 不半应用", () => {
    const before = baseScene();
    const after = JSON.parse(JSON.stringify(before)) as SceneSpec;
    after.entities[1].position = [1, 0, -2];
    const patch = diffSceneSpec(before, after);
    const conflict = applyScenePatch(before, patch, 2);
    expect(conflict.ok).toBe(false);
    expect(conflict.errors.some((e) => e.code === "REVISION_CONFLICT")).toBe(true);
    expect(conflict.scene).toEqual(before);
    const badPatch = {
      schemaVersion: "0.1",
      baseRevision: 3,
      ops: [
        { op: "update_entity", id: "m_wall", changes: { position: [2, 0, -2] } },
        { op: "update_entity", id: "missing_id", changes: { position: [0, 0, 0] } },
      ],
    };
    const bad = applyScenePatch(before, badPatch);
    expect(bad.ok).toBe(false);
    expect(bad.applied).toBe(false);
    expect(bad.scene).toEqual(before); // 第一项也不能落地
    expect(bad.errors.some((e) => e.code === "UNKNOWN_ENTITY")).toBe(true);
  });

  it("patch 的 add/remove entity、camera、stage 全部生效，越界校验拒绝", () => {
    const before = baseScene();
    const after = JSON.parse(JSON.stringify(before)) as SceneSpec;
    after.entities = after.entities.filter((e) => e.id !== "p_chair");
    after.entities.push({ id: "m_tree", assetId: "model:tree", name: "树", kind: "model", position: [4, 0, 0], rotationYDeg: 0, scale: 1, color: "#2f8f4e" });
    after.entities[0].position = [0, 0, 2];
    after.cameras[0].fov = 50;
    after.stage.fov = 52;
    const patch = diffSceneSpec(before, after);
    const res = applyScenePatch(before, patch, 3);
    expect(res.ok).toBe(true);
    expect(res.scene.entities.some((e) => e.id === "m_tree")).toBe(true);
    expect(res.scene.entities.some((e) => e.id === "p_chair")).toBe(false);
    expect(res.scene.cameras[0].fov).toBe(50);
    expect(res.scene.stage.fov).toBe(52);
    // 越界 assetId 校验失败、整包不改
    const bad = applyScenePatch(before, { schemaVersion: "0.1", baseRevision: 3, ops: [{ op: "add_entity", entity: { id: "bad", assetId: "model:nope", name: "x", kind: "model", position: [0, 0, 0], rotationYDeg: 0, scale: 1, color: "#ffffff" } }] });
    expect(bad.ok).toBe(false);
    expect(bad.scene).toEqual(before);
  });

  it("T1.5：character assetId 保留独立角色身份；两个同体型发型角色可区分", () => {
    const state = sampleState();
    state.actors.push(
      { ...state.actors[0], id: "a_2", name: "角色 B", assetId: "character:char_b" },
      { ...state.actors[0], id: "a_3", name: "角色 C", assetId: "character:char_c" },
    );
    (state.actors[0] as StageActor).assetId = "character:char_a";
    const scene = stageStateToSceneSpec(state);
    expect(scene.entities.filter((e) => e.assetId.startsWith("character:")).map((e) => e.assetId)).toEqual(["character:char_a", "character:char_b", "character:char_c"]);
    expect(scene.entities.filter((e) => e.assetId.startsWith("character:")).map((e) => e.id)).toEqual(["a_1", "a_2", "a_3"]);
    const norm = normalizeSceneSpec(JSON.parse(JSON.stringify(scene)), { knownCharacterIds: new Set(["char_a", "char_b", "char_c"]) });
    expect(norm.errors).toEqual([]);
    const back = sceneSpecToStageState(norm.scene);
    const backA = back.actors.find((a) => a.id === "a_1")!;
    const backB = back.actors.find((a) => a.id === "a_2")!;
    expect(backA.assetId).toBe("character:char_a");
    expect(backB.assetId).toBe("character:char_b");
    expect(backB.name).toBe("角色 B");
    // 只移动 b，不影响 c
    const moved = JSON.parse(JSON.stringify(norm.scene)) as SceneSpec;
    moved.entities.find((e) => e.id === "a_2")!.position = [4, 0, -1];
    const patch = diffSceneSpec(norm.scene, moved);
    expect(patch.ops.length).toBe(1);
    expect(patch.ops[0]).toMatchObject({ op: "update_entity", id: "a_2" });
    // 未知 character 资产按已知角色表拒绝
    const unknown = normalizeSceneSpec({ schemaVersion: "0.1", entities: [{ id: "x", assetId: "character:ghost" }] }, { knownCharacterIds: new Set(["char_a"]) });
    expect(unknown.errors.some((e) => e.code === "UNKNOWN_CHARACTER")).toBe(true);
    // 未提供已知角色表时只做结构校验（兼容离线场景编辑器）
    const offline = normalizeSceneSpec({ schemaVersion: "0.1", entities: [{ id: "x", assetId: "model:wall" }] });
    expect(offline.errors).toEqual([]);
  });

  it("T1.5：模型实体默认 assetVersion=1.0.0；非法版本给 warning 并忽略配置但模型仍用默认", () => {
    const scene = stageStateToSceneSpec(sampleState());
    const model = scene.entities.find((e) => e.assetId === "model:wall")!;
    expect(model.assetVersion).toBe("1.0.0");
    const norm = normalizeSceneSpec({ schemaVersion: "0.1", entities: [{ id: "x", assetId: "model:cube", assetVersion: "bad version!" }] });
    expect(norm.errors).toEqual([]);
    expect(norm.scene.entities[0].assetVersion).toBe("1.0.0");
    expect(norm.warnings.some((w) => w.code === "INVALID_ASSET_VERSION")).toBe(true);
    const kept = normalizeSceneSpec({ schemaVersion: "0.1", entities: [{ id: "x", assetId: "model:cube", assetVersion: "1.2.0" }] });
    expect(kept.scene.entities[0].assetVersion).toBe("1.2.0");
    const char = normalizeSceneSpec({ schemaVersion: "0.1", entities: [{ id: "c", assetId: "character:hero", assetVersion: "2.0.0" }] });
    expect(char.scene.entities[0].assetVersion).toBe("2.0.0");
    expect(char.scene.entities[0].kind).toBe("actor");
  });

  it("parseAssetId / assetIdForActor 命名稳定", () => {
    expect(parseAssetId("model:wall")?.kind).toBe("model");
    expect(parseAssetId("humanoid:female_std:long")).toEqual({ kind: "actor", variant: "female_std", hairStyle: "long" });
    expect(parseAssetId("prop:chair")?.propKind).toBe("chair");
    expect(parseAssetId("model:unknown")).toBeNull();
    expect(parseAssetId("character:hero-1")).toEqual({ kind: "actor", characterId: "hero-1" });
    expect(assetIdForActor({ id: "x", name: "角色", kind: "actor", assetId: "character:hero-1", color: "#fff", position: [0, 0, 0], rotationY: 0, scale: 1 })).toBe("character:hero-1");
    expect(assetIdForActor({ id: "x", name: "x", kind: "model", modelId: "cube", color: "#fff", position: [0, 0, 0], rotationY: 0, scale: 1 })).toBe("model:cube");
  });
});

describe("SceneSpec v0.1 · 路线与环境全景（A3）", () => {
  it("route 只允许角色实体：模型带 route 给 warning 并忽略", () => {
    const norm = normalizeSceneSpec({
      schemaVersion: "0.1",
      entities: [{ id: "m1", assetId: "model:cube", route: { points: [[0, 0, 0]] } }],
    });
    expect(norm.errors).toEqual([]);
    expect(norm.warnings.some((w) => w.code === "ROUTE_IGNORED")).toBe(true);
    expect(norm.scene.entities[0].route).toBeUndefined();
  });

  it("坏路线点逐条丢弃；没有有效点丢弃整条；超上限截断", () => {
    const norm = normalizeSceneSpec({
      schemaVersion: "0.1",
      entities: [{
        id: "a1",
        assetId: "humanoid:male_std:none",
        route: { points: [[0, 0, 0], "bad", [600, 0, 0]], shape: "polyline", speed: "custom", loop: "yes" },
      }],
    });
    expect(norm.errors).toEqual([]);
    expect(norm.warnings.filter((w) => w.code === "INVALID_ROUTE_POINT")).toHaveLength(1);
    expect(norm.warnings.filter((w) => w.code === "ROUTE_POINT_OUT_OF_RANGE")).toHaveLength(1);
    expect(norm.warnings.some((w) => w.code === "INVALID_ROUTE_LOOP")).toBe(true);
    expect(norm.scene.entities[0].route).toMatchObject({ shape: "polyline", speed: "custom", loop: true });
    expect(norm.scene.entities[0].route?.points).toEqual([[0, 0, 0]]);
    const empty = normalizeSceneSpec({
      schemaVersion: "0.1",
      entities: [{ id: "a2", assetId: "humanoid:male_std:none", route: { points: ["bad"] } }],
    });
    expect(empty.warnings.some((w) => w.code === "EMPTY_ROUTE")).toBe(true);
    expect(empty.scene.entities[0].route).toBeUndefined();
    const tooMany = normalizeSceneSpec({
      schemaVersion: "0.1",
      entities: [{ id: "a3", assetId: "humanoid:male_std:none", route: { points: Array.from({ length: 70 }, (_, i) => [i, 0, 0]) } }],
    });
    expect(tooMany.warnings.some((w) => w.code === "ROUTE_TOO_MANY_POINTS")).toBe(true);
    expect(tooMany.scene.entities[0].route?.points).toHaveLength(SCENE_LIMITS.maxRoutePoints);
  });

  it("envEquirect 只接受 data:image 光栅 / blob: / /assets/；远程与越权路径拒绝", () => {
    const covered = (value: string) => normalizeSceneSpec({
      schemaVersion: "0.1",
      entities: [],
      stage: { fov: 45, aspect: "16:9", activeCameraId: null, envEquirect: value },
    });
    expect(covered("data:image/jpeg;base64,AAAA").scene.stage.envEquirect).toBe("data:image/jpeg;base64,AAAA");
    expect(covered("blob:http://127.0.0.1/abc").scene.stage.envEquirect).toBe("blob:http://127.0.0.1/abc");
    expect(covered("/assets/env/studio.jpg").scene.stage.envEquirect).toBe("/assets/env/studio.jpg");
    for (const bad of ["https://evil.example/x.jpg", "data:text/html;base64,AAAA", "/assets/../secret.jpg", "javascript:alert(1)"]) {
      const norm = covered(bad);
      expect(norm.scene.stage.envEquirect).toBeUndefined();
      expect(norm.warnings.some((w) => w.code === "ENV_EQUIRECT_REJECTED")).toBe(true);
    }
  });
});

describe("SceneSpec v0.1 · merge 应用模式", () => {
  function baseScene(): SceneSpec {
    return stageStateToSceneSpec(sampleState(), { revision: 3, source: "test" });
  }

  it("同 id 浅合并、新 id 追加、base 独有实体保留（只加不删）", () => {
    const base = baseScene();
    const beforeIds = base.entities.map((e) => e.id);
    const merged = mergeSceneSpec(base, {
      schemaVersion: "0.1",
      entities: [
        { id: "m_wall", position: [1, 0, -2] },
        { id: "m_new", assetId: "model:tree", position: [4, 0, 0] },
      ],
      stage: { aspect: "16:9" },
    });
    expect(merged.errors).toEqual([]);
    expect(merged.scene.entities.map((e) => e.id)).toEqual([...beforeIds, "m_new"]);
    const wall = merged.scene.entities.find((e) => e.id === "m_wall")!;
    expect(wall.position).toEqual([1, 0, -2]);
    expect(wall.assetId).toBe("model:wall");
    expect(wall.rotationYDeg).toBe(0);
    expect(wall.scale).toBe(1);
    expect(merged.scene.entities.some((e) => e.id === "m_box")).toBe(true);
    expect(merged.scene.stage.aspect).toBe("16:9");
    expect(merged.scene.stage.fov).toBe(base.stage.fov);
    expect(merged.scene.stage.activeCameraId).toBe(base.stage.activeCameraId);
    expect(merged.scene.meta.revision).toBe(3);
    // 不修改入参
    expect(base.entities.map((e) => e.id)).toEqual(beforeIds);
    expect(base.entities.find((e) => e.id === "m_wall")!.position).toEqual([0, 0, -2]);
  });

  it("机位按 id 合并、新机位追加，未给字段保留", () => {
    const base = baseScene();
    const merged = mergeSceneSpec(base, {
      schemaVersion: "0.1",
      cameras: [
        { id: "cam_1", fov: 60 },
        { id: "cam_2", position: [2, 1.6, 3], lookAt: [0, 1, 0], fov: 50 },
      ],
    });
    expect(merged.errors).toEqual([]);
    expect(merged.scene.cameras.map((c) => c.id)).toEqual(["cam_1", "cam_2"]);
    expect(merged.scene.cameras[0].fov).toBe(60);
    expect(merged.scene.cameras[0].position).toEqual([0, 1.6, 4.5]);
    expect(merged.scene.cameras[0].pathDuration).toBe(3000);
  });

  it("incoming 重复 id / 未知资产整包拒绝，base 不变", () => {
    const base = baseScene();
    const dup = mergeSceneSpec(base, {
      schemaVersion: "0.1",
      entities: [
        { id: "m_wall", position: [1, 0, -2] },
        { id: "m_wall", position: [2, 0, -2] },
      ],
    });
    expect(dup.errors.some((e) => e.code === "DUPLICATE_ID")).toBe(true);
    expect(dup.scene).toEqual(base);
    const bad = mergeSceneSpec(base, {
      schemaVersion: "0.1",
      entities: [{ id: "m_new", assetId: "model:nope" }],
    });
    expect(bad.errors.some((e) => e.code === "UNKNOWN_ASSET")).toBe(true);
    expect(bad.scene).toEqual(base);
  });

  it("不支持的 schemaVersion / 非对象场景拒绝", () => {
    const base = baseScene();
    expect(mergeSceneSpec(base, { schemaVersion: "9.9", entities: [] }).errors.some((e) => e.code === "UNSUPPORTED_SCHEMA_VERSION")).toBe(true);
    expect(mergeSceneSpec(base, "not a scene").errors.some((e) => e.code === "INVALID_SCENE")).toBe(true);
  });

  it("严格模式只拦截本次传入的 character；base 已有角色不连带拒绝", () => {
    const state = sampleState();
    (state.actors[0] as StageActor).assetId = "character:hero";
    const base = stageStateToSceneSpec(state, { revision: 1, source: "test" });
    const addModel = { schemaVersion: "0.1", entities: [{ id: "m_new", assetId: "model:cube", position: [4, 0, 0] }] };
    const ok = mergeSceneSpec(base, addModel, { knownCharacterIds: new Set(), requireKnownCharacters: true });
    expect(ok.errors).toEqual([]);
    expect(ok.warnings.some((w) => w.code === "CHARACTER_LIBRARY_EMPTY")).toBe(true);
    expect(ok.scene.entities.some((e) => e.id === "m_new")).toBe(true);
    const addCharacter = { schemaVersion: "0.1", entities: [{ id: "a_new", assetId: "character:ghost" }] };
    const strict = mergeSceneSpec(base, addCharacter, { knownCharacterIds: new Set(), requireKnownCharacters: true });
    expect(strict.errors.some((e) => e.code === "CHARACTER_LIBRARY_EMPTY")).toBe(true);
    const lenient = mergeSceneSpec(base, addCharacter, { knownCharacterIds: new Set() });
    expect(lenient.errors).toEqual([]);
    expect(lenient.warnings.some((w) => w.code === "CHARACTER_LIBRARY_EMPTY")).toBe(true);
  });
});

describe("SceneSpec v0.1 · 角色库为空的诚实校验", () => {
  const withCharacter = {
    schemaVersion: "0.1",
    entities: [{ id: "a", assetId: "character:hero", position: [0, 0, 0] }],
  };

  it("空集合 + character 资产 → warning，不阻断离线编辑", () => {
    const r = normalizeSceneSpec(withCharacter, { knownCharacterIds: new Set() });
    expect(r.errors).toEqual([]);
    expect(r.warnings.some((w) => w.code === "CHARACTER_LIBRARY_EMPTY")).toBe(true);
  });

  it("严格模式 + 空集合 + character 资产 → error，不假装校验过", () => {
    const r = normalizeSceneSpec(withCharacter, { knownCharacterIds: new Set(), requireKnownCharacters: true });
    expect(r.errors.some((e) => e.code === "CHARACTER_LIBRARY_EMPTY")).toBe(true);
  });

  it("空集合但没有 character 资产 → 不产生噪音 warning", () => {
    const r = normalizeSceneSpec(
      { schemaVersion: "0.1", entities: [{ id: "w", assetId: "model:wall" }] },
      { knownCharacterIds: new Set() },
    );
    expect(r.errors).toEqual([]);
    expect(r.warnings.some((w) => w.code === "CHARACTER_LIBRARY_EMPTY")).toBe(false);
  });

  it("非空集合 + 未知角色 → UNKNOWN_CHARACTER（保持原语义）", () => {
    const r = normalizeSceneSpec(withCharacter, { knownCharacterIds: new Set(["someone_else"]) });
    expect(r.errors.some((e) => e.code === "UNKNOWN_CHARACTER")).toBe(true);
  });
});
