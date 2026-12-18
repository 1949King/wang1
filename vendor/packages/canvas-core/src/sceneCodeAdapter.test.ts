import { describe, it, expect } from "vitest";
import { extractJsonCandidates, looksLikeSceneSpec, parseSceneCodeInput, sceneSpecToCanonicalCode, summarizeSceneForHuman } from "./sceneCodeAdapter";
import { normalizeSceneSpec } from "./sceneSpec";
import rawNode from "./codeVideoNode.tsx?raw";

const SAMPLE = {
  schemaVersion: "0.1",
  entities: [
    { id: "wall_1", assetId: "model:wall", position: [0, 1.4, -2], rotationYDeg: 0 },
    { id: "table_1", assetId: "model:table", position: [0, 0, 0] },
  ],
  cameras: [{ id: "cam_1", name: "正面", position: [0, 1.6, 4.5], lookAt: [0, 1.2, 0], fov: 45 }],
  stage: { fov: 45, aspect: "16:9", activeCameraId: "cam_1" },
};

describe("Scene code adapter · JSON-first", () => {
  it("从模型回复的 json 代码围栏中提取并严格校验成 SceneSpec", () => {
    const reply = "好的，这是场景：\n\n```json\n" + JSON.stringify(SAMPLE, null, 2) + "\n```\n\n需要我调整吗？";
    const r = parseSceneCodeInput(reply);
    expect(r.ok).toBe(true);
    expect(r.errors).toEqual([]);
    expect(r.spec?.entities.length).toBe(2);
    expect(r.spec?.entities[0].assetId).toBe("model:wall");
    expect(r.spec?.cameras[0].id).toBe("cam_1");
    expect(r.spec?.meta.source).toBe("code2video");
    expect(looksLikeSceneSpec(reply)).toBe(true);
    expect(sceneSpecToCanonicalCode(r.spec!)).toContain('"schemaVersion": "0.1"');
    expect(summarizeSceneForHuman(r.spec!)).toContain("2 实体");
  });

  it("支持裸 JSON 与说明文字中夹带的 JSON；不要求额外字段", () => {
    const bare = parseSceneCodeInput(JSON.stringify(SAMPLE));
    expect(bare.ok).toBe(true);
    const prose = parseSceneCodeInput("场景如下：" + JSON.stringify(SAMPLE) + " 可以继续调整");
    expect(prose.ok).toBe(true);
    expect(prose.notes.some((n) => n.includes("提取"))).toBe(true);
  });

  it("未知资产/重复 id/非法 JSON 不返回可应用 spec", () => {
    const badAsset = parseSceneCodeInput(JSON.stringify({ ...SAMPLE, entities: [{ id: "x", assetId: "model:nope" }] }));
    expect(badAsset.ok).toBe(false);
    expect(badAsset.errors.some((e) => e.code === "UNKNOWN_ASSET")).toBe(true);
    expect(badAsset.spec).toBeUndefined();
    const badJson = parseSceneCodeInput("not json at all");
    expect(badJson.ok).toBe(false);
    expect(badJson.errors[0].code).toBe("NO_JSON_FOUND");
    const otherJson = parseSceneCodeInput('{"foo":"bar"}');
    expect(otherJson.ok).toBe(false);
    expect(otherJson.errors[0].code).toBe("NOT_A_SCENE_SPEC");
  });

  it("遇到 JS/TS 代码块明确拒绝/不执行，只给提示", () => {
    const r = parseSceneCodeInput("```js\nconst scene = { entities: [] };\n```");
    expect(r.ok).toBe(false);
    expect(r.notes.some((n) => n.includes("不会执行任意脚本"))).toBe(true);
    expect(extractJsonCandidates("```json\n{}\n```").candidates.length).toBe(1);
  });

  it("多个代码块时取第一个可解析的 JSON 候选；非对象报错", () => {
    const r = parseSceneCodeInput("```\nnot json\n```\n```json\n" + JSON.stringify(SAMPLE) + "\n```");
    expect(r.ok).toBe(true);
    const arr = parseSceneCodeInput("[1,2,3]");
    expect(arr.ok).toBe(false);
  });

  it("归一化后的 spec 可再次往返规范化（幂等）", () => {
    const r = normalizeSceneSpec(SAMPLE);
    expect(r.errors).toEqual([]);
    const code = sceneSpecToCanonicalCode(r.scene);
    const again = parseSceneCodeInput(code);
    expect(again.ok).toBe(true);
    expect(sceneSpecToCanonicalCode(again.spec!)).toBe(code);
  });
});

describe("代码成片节点接入场景 JSON 模式", () => {
  it("节点包含 SceneSpec 解析/应用/读取入口，不调用 eval", () => {
    expect(rawNode).toContain("parseSceneCodeInput(d.storyboardText");
    expect(rawNode).toContain("requestStage3dSceneApply({ scene: parsed.spec, source: \"code2video\" })");
    expect(rawNode).toContain("requestStage3dSceneExport()");
    expect(rawNode).toContain("应用到 3D 场景");
    expect(rawNode).toContain("读取 3D 场景");
    expect(rawNode).not.toContain("eval(");
    expect(rawNode).not.toContain("new Function");
  });
});
