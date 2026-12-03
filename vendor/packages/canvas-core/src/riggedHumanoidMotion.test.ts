import { describe, expect, it } from "vitest";
import {
  MOTION_BREATHING,
  MOTION_LEAN_SIDE,
  MOTION_SQUAT_RISE,
  MOTION_WALK_GAIT,
  MOTION_WAVE_HELLO,
  sampleCompositeMotion,
  type JointPose,
  type MotionPreset,
} from "./riggedHumanoid";

/**
 * 动作轨迹（MotionPreset）的头部稳定性与挥手摆动回归。
 *
 * 背景（2026-12-03 用户反馈）：走姿 / 呼吸 / 下蹲 / 深侧倚里，脖子带着头一起前后或左右晃；
 * 挥手打招呼手不动、只有头在左右摇。根因是关键帧里 headX / headZ 顺着躯干倾斜方向再叠加，
 * 而头是 spine 的子节点，世界俯仰 ≈ abdomenX + spineX + headX（侧倾同理看 Z 轴）。
 */

/** 在一个完整循环内均匀采样，走与导演台相同的解析路径（chain + clamp） */
function sampleCycle(motion: MotionPreset, steps = 240): JointPose[] {
  const poses: JointPose[] = [];
  for (let i = 0; i < steps; i++) {
    poses.push(sampleCompositeMotion([motion], (motion.duration * i) / steps).pose);
  }
  return poses;
}

/** 某个关节值在整段采样中的摆幅（最大值 − 最小值） */
function swingOf(poses: JointPose[], key: keyof JointPose): number {
  const values = poses.map((p) => p[key]);
  return Math.max(...values) - Math.min(...values);
}

/** 头部在世界坐标下的前后倾斜量（度） */
function worldHeadPitch(p: JointPose): number {
  return p.abdomenX + p.spineX + p.headX;
}

/** 头部在世界坐标下的左右倾斜量（度） */
function worldHeadRoll(p: JointPose): number {
  return p.abdomenZ + p.spineZ + p.headZ;
}

describe("动作轨迹：头部不随躯干倾斜", () => {
  it.each([
    ["走姿循环", MOTION_WALK_GAIT],
    ["呼吸微循环", MOTION_BREATHING],
    ["下蹲起身", MOTION_SQUAT_RISE],
  ])("%s：全程头部保持平视", (_label, motion) => {
    const worst = Math.max(...sampleCycle(motion).map((p) => Math.abs(worldHeadPitch(p))));
    expect(worst).toBeLessThanOrEqual(1);
  });

  it("深侧倚靠：躯干侧倾时头保持竖直", () => {
    const worst = Math.max(...sampleCycle(MOTION_LEAN_SIDE).map((p) => Math.abs(worldHeadRoll(p))));
    expect(worst).toBeLessThanOrEqual(1);
  });

  it("深侧倚靠：躯干后仰时头不下垂", () => {
    // 容差 2.5°：抬腿时 resolveChainPose 规则 8 会给躯干加 ≤1.5° 的配平前倾，关键帧数据无法预知
    const worst = Math.max(...sampleCycle(MOTION_LEAN_SIDE).map((p) => Math.abs(worldHeadPitch(p))));
    expect(worst).toBeLessThanOrEqual(2.5);
  });

  it("下蹲起身：修头之后躯干仍然前倾（动作本身没有被改没）", () => {
    const bottom = sampleCompositeMotion([MOTION_SQUAT_RISE], 1000).pose;
    expect(bottom.abdomenX + bottom.spineX).toBeGreaterThanOrEqual(30);
    // 头部反向补偿必须落在关节行程内，否则会被硬钳制、实际仍然低头
    expect(bottom.headX).toBeGreaterThanOrEqual(-45);
  });
});

describe("挥手打招呼：手臂摆动而不是摇头", () => {
  it("上臂内旋来回往复，带动前臂左右摆", () => {
    expect(swingOf(sampleCycle(MOTION_WAVE_HELLO), "rShoulderY")).toBeGreaterThanOrEqual(70);
  });

  it("头不再左右摇", () => {
    expect(swingOf(sampleCycle(MOTION_WAVE_HELLO), "headY")).toBeLessThanOrEqual(0.5);
  });

  it("手臂保持举起", () => {
    const heights = sampleCycle(MOTION_WAVE_HELLO).map((p) => p.rShoulderX);
    expect(Math.max(...heights)).toBeLessThanOrEqual(-50);
  });
});
