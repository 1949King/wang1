/**
 * 入轨身份构造（2026-12-13）：镜号必须进 clip 身份线。
 * 只测纯函数 nodeLink —— 它是不碰网络、不碰 store 的唯一构造点。
 */
import { describe, expect, it } from "vitest";

import { nodeLink } from "./editorIngress";
import type { NodeData } from "./store";

const asNode = (d: Record<string, unknown>) => d as unknown as NodeData;

describe("nodeLink 镜号", () => {
  it("shot 节点带正整数镜号", () => {
    const link = nodeLink("n1", asNode({ kind: "shot", shotNumber: 3 }));
    expect(link.node_id).toBe("n1");
    expect(link.kind).toBe("shot");
    expect(link.shot_number).toBe(3);
  });

  it("非 shot 节点即使有 shotNumber 也不带", () => {
    const link = nodeLink("n2", asNode({ kind: "video", shotNumber: 5 }));
    expect(link.shot_number).toBeUndefined();
  });

  it("0 / 负数 / 非数字 / 缺失 一律不带（绝不冒充第 0 镜）", () => {
    for (const bad of [0, -2, Number.NaN, undefined, "abc"]) {
      const link = nodeLink("n3", asNode({ kind: "shot", shotNumber: bad }));
      expect(link.shot_number).toBeUndefined();
    }
  });

  it("小数镜号截断成整数（对账要能排序）", () => {
    const link = nodeLink("n4", asNode({ kind: "shot", shotNumber: 2.9 }));
    expect(link.shot_number).toBe(2);
  });

  it("既没有镜号也没有血缘时只返回身份两键", () => {
    expect(nodeLink("n5", asNode({ kind: "text" }))).toEqual({ node_id: "n5", kind: "text" });
  });
});