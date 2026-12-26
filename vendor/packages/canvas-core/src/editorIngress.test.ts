import { describe, expect, it } from "vitest";
import type { Node } from "@xyflow/react";
import { isInboxFileUrl, sortNodesForIngest } from "./editorIngress";

const node = (id: string, data: Record<string, unknown>) =>
  ({ id, data, position: { x: 0, y: 0 } }) as unknown as Node;

describe("入轨镜号排序", () => {
  it("分镜按有效 shotNumber 升序在前，同号稳定，其它节点保持原顺序在后", () => {
    const nodes = [
      node("v", { kind: "video" }),
      node("s3", { kind: "shot", shotNumber: 3 }),
      node("s1a", { kind: "shot", shotNumber: 1 }),
      node("img", { kind: "image" }),
      node("s1b", { kind: "shot", shotNumber: 1 }),
      node("s2", { kind: "shot", shotNumber: 2.9 }),
      node("bad", { kind: "shot", shotNumber: "x" }),
      node("zero", { kind: "shot", shotNumber: 0 }),
      node("non-shot-no", { kind: "video", shotNumber: 0.5 }),
    ];
    expect(sortNodesForIngest(nodes).map((n) => n.id)).toEqual([
      "s1a",
      "s1b",
      "s2",
      "s3",
      "v",
      "img",
      "bad",
      "zero",
      "non-shot-no",
    ]);
  });

  it("不修改调用方数组", () => {
    const nodes = [
      node("s2", { kind: "shot", shotNumber: 2 }),
      node("s1", { kind: "shot", shotNumber: 1 }),
    ];
    const snapshot = nodes.map((n) => n.id);
    expect(sortNodesForIngest(nodes).map((n) => n.id)).toEqual(["s1", "s2"]);
    expect(nodes.map((n) => n.id)).toEqual(snapshot);
  });
});

describe("isInboxFileUrl", () => {
  it.each([
    "/inbox_file/a.mp4",
    "/inbox_file/a.png?t=1",
    "http://127.0.0.1:18765/inbox_file/a.png?t=1",
    "https://127.0.0.1/inbox_file/a.mp4#frag",
  ])("命中本地媒体引用：%s", (url) => {
    expect(isInboxFileUrl(url)).toBe(true);
  });

  it.each([
    "",
    "/editor_file/a.mp4",
    "data:image/png;base64,AAAA",
    "blob:http://127.0.0.1:18765/123",
    "/inbox_file/sub/a.mp4",
    "/inbox_file/../a.mp4",
  ])("不误伤其它来源：%s", (url) => {
    expect(isInboxFileUrl(url)).toBe(false);
  });
});
