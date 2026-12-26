import { describe, expect, it } from "vitest";

import { artifactLabel } from "./types";

describe("artifactLabel（生成产物落盘状态）", () => {
  it("本地已保存：verified 为 true 时显示已保存", () => {
    expect(artifactLabel({ kind: "local", verified: true })).toBe("已保存到本地");
  });

  it("本地但未校验：不得谎称已保存", () => {
    expect(artifactLabel({ kind: "local", verified: false })).toBe("产物未校验");
  });

  it("内联与远程链接都必须明说未落盘", () => {
    expect(artifactLabel({ kind: "inline" })).toContain("未落盘");
    expect(artifactLabel({ kind: "remote" })).toContain("未落盘");
  });

  it("无产物时明确告知", () => {
    expect(artifactLabel({ kind: "none" })).toBe("无落盘产物");
  });

  it("旧任务没有 artifact 字段时返回空串（不占位、不误报）", () => {
    expect(artifactLabel(null)).toBe("");
    expect(artifactLabel(undefined)).toBe("");
  });
});
