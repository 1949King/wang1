/**
 * 模型能力面板接线锁（E1/E2）：面板必须挂在算力胶囊里，且只读。
 */
import { describe, expect, it } from "vitest";

import rawChip from "./ExecutionBiasChip.tsx?raw";
import rawPanel from "./ModelCapabilityPanel.tsx?raw";

describe("ModelCapabilityPanel · 接线与只读", () => {
  it("算力胶囊挂载面板，并传入当前 bias", () => {
    expect(rawChip).toContain('import ModelCapabilityPanel from "./ModelCapabilityPanel"');
    expect(rawChip).toContain("<ModelCapabilityPanel bias={bias} />");
  });

  it("面板只调用只读客户端，不在组件里直接 fetch", () => {
    expect(rawPanel).toContain("fetchModelCapabilities");
    expect(rawPanel).toContain("routeModelCandidates");
    expect(rawPanel).not.toContain("fetch(");
    expect(rawPanel).not.toContain("localStorage");
  });

  it("本地优先时才要求已下载；文案不承诺最终路由", () => {
    expect(rawPanel).toContain("bias <= 24");
    expect(rawPanel).toContain("最终选谁仍由执行规划器决定");
    expect(rawPanel).toContain("不触发生成");
    expect(rawPanel).toContain("刷新");
  });

  it("能力表显示「已接线 / 未接线」，未接线渠道明说会被跳过", () => {
    expect(rawPanel).toContain("wiredLabel(rec)");
    expect(rawPanel).toContain("未接线");
    expect(rawPanel).toContain("没有客户端模块，执行时会跳过");
  });
});
