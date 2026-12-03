import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { describe, expect, it } from "vitest";
import {
  MOTION_BREATHING,
  MOTION_LEAN_SIDE,
  MOTION_SQUAT_RISE,
  MOTION_WALK_GAIT,
  MOTION_WAVE_HELLO,
  defaultPose,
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
 *
 * 分两层验收：① 数值层 —— 关节值满足的几何关系；② 真模型层 —— 套到真实 bodykun.glb 上，
 * 量头部实际朝向与右手实际位置（用户看到的是模型，不是关节值）。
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

describe("动作轨迹 · 数值层：头部不随躯干倾斜", () => {
  it.each([
    ["走姿循环", MOTION_WALK_GAIT],
    ["呼吸微循环", MOTION_BREATHING],
  ])("%s：全程头部保持平视", (_label, motion) => {
    const worst = Math.max(...sampleCycle(motion).map((p) => Math.abs(worldHeadPitch(p))));
    expect(worst).toBeLessThanOrEqual(1);
  });

  it("下蹲起身：头只随躯干略低（蹲到底前倾 10~20°，不再是最初的 40°，也不是硬保持水平）", () => {
    const bottom = sampleCompositeMotion([MOTION_SQUAT_RISE], 1000).pose;
    expect(worldHeadPitch(bottom)).toBeGreaterThanOrEqual(10);
    expect(worldHeadPitch(bottom)).toBeLessThanOrEqual(20);
    // 整个过程头的倾斜不超过蹲到底时的幅度
    expect(Math.max(...sampleCycle(MOTION_SQUAT_RISE).map((p) => Math.abs(worldHeadPitch(p))))).toBeLessThanOrEqual(20);
  });

  it("下蹲起身：躯干仍然前倾（动作本身没有被改没），头部补偿在关节行程内", () => {
    const bottom = sampleCompositeMotion([MOTION_SQUAT_RISE], 1000).pose;
    expect(bottom.abdomenX + bottom.spineX).toBeGreaterThanOrEqual(30);
    expect(bottom.headX).toBeGreaterThanOrEqual(-45);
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
});

describe("挥手打招呼 · 数值层：手臂左右摆而不是拧臂或摇头", () => {
  it("手臂侧举来回摆动，肘部随之屈伸", () => {
    const poses = sampleCycle(MOTION_WAVE_HELLO);
    expect(swingOf(poses, "rShoulderZ")).toBeGreaterThanOrEqual(40);
    expect(swingOf(poses, "rElbowX")).toBeGreaterThanOrEqual(40);
  });

  it("不扭转上臂（内旋角恒为 0）", () => {
    expect(swingOf(sampleCycle(MOTION_WAVE_HELLO), "rShoulderY")).toBeLessThanOrEqual(0.5);
  });

  it("头不左右摇", () => {
    expect(swingOf(sampleCycle(MOTION_WAVE_HELLO), "headY")).toBeLessThanOrEqual(0.5);
  });
});

/* ─────────── 真模型层 ─────────── */

const deg = (n: number) => (n * Math.PI) / 180;

/** riggedHumanoid.applyBoneDelta 的数学副本（源改公式时必须同步，沿用 _verify/check_stage3d_pose_dof.mjs 的镜像约定） */
function applyBoneDelta(bone: THREE.Object3D | undefined, identity: Record<string, THREE.Quaternion>, key: string, x: number, y: number, z: number, order: "XYZ" | "YXZ" = "XYZ") {
  if (!bone) return;
  const rest = identity[key];
  if (rest) bone.quaternion.copy(rest);
  else bone.quaternion.identity();
  if (x === 0 && y === 0 && z === 0) return;
  bone.quaternion.multiply(new THREE.Quaternion().setFromEuler(new THREE.Euler(deg(x), deg(y), deg(z), order)));
}

/** riggedHumanoid.applyPoseToGLBResolved 的数学副本 */
function applyPoseToGlb(bones: Record<string, THREE.Object3D | undefined>, identity: Record<string, THREE.Quaternion>, p: JointPose) {
  const a = (b: THREE.Object3D | undefined, k: string, x: number, y: number, z: number, o?: "XYZ" | "YXZ") => applyBoneDelta(b, identity, k, x, y, z, o);
  const neg = (v: number) => -v;
  const abdomenBone = bones.abdomen && bones.abdomen !== bones.hips ? bones.abdomen : bones.spine && bones.spine !== bones.hips ? bones.spine : bones.spine2;
  a(abdomenBone, "abdomen", p.abdomenX, p.abdomenY, p.abdomenZ);
  a(bones.spine2 || bones.spine, bones.spine2 ? "spine2" : "spine", p.spineX, p.spineY, p.spineZ);
  a(bones.neck, "neck", p.headX * 0.5, p.headY * 0.5, p.headZ * 0.5);
  a(bones.head, "head", p.headX * 0.5, p.headY * 0.5, p.headZ * 0.5);
  a(bones.rShoulder, "rShoulder", 0, 0, p.rShoulderZ * 0.35);
  a(bones.rArm, "rArm", neg(p.rShoulderX), p.rShoulderY, p.rShoulderZ, "YXZ");
  a(bones.rForeArm, "rForeArm", p.rElbowX, p.rElbowY, 0, "YXZ");
  a(bones.rWrist, "rWrist", p.rWristX, 0, 0, "YXZ");
  a(bones.lShoulder, "lShoulder", 0, 0, p.lShoulderZ * 0.35);
  a(bones.lArm, "lArm", neg(p.lShoulderX), p.lShoulderY, p.lShoulderZ, "YXZ");
  a(bones.lForeArm, "lForeArm", p.lElbowX, p.lElbowY, 0, "YXZ");
  a(bones.lWrist, "lWrist", p.lWristX, 0, 0, "YXZ");
  a(bones.lHip, "lHip", neg(p.lHipX), p.lHipY, p.lHipZ, "YXZ");
  a(bones.lKnee, "lKnee", p.lKneeX, 0, 0, "YXZ");
  a(bones.lAnkle, "lAnkle", p.lAnkleX, 0, 0, "YXZ");
  a(bones.rHip, "rHip", neg(p.rHipX), p.rHipY, p.rHipZ, "YXZ");
  a(bones.rKnee, "rKnee", p.rKneeX, 0, 0, "YXZ");
  a(bones.rAnkle, "rAnkle", p.rAnkleX, 0, 0, "YXZ");
}

type Rig = {
  headPitch: (p: JointPose) => number;
  headRoll: (p: JointPose) => number;
  rightHand: (p: JointPose) => THREE.Vector3;
  headHeight: number;
};

/** 加载真实 bodykun.glb，返回按导演台同一套变换摆好姿势后的测量函数 */
async function loadRealRig(): Promise<Rig> {
  const glb = resolve(__dirname, "../../../shiguang-canvas/public/models/bodykun.glb");
  const buf = readFileSync(glb);
  const arrayBuffer = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
  const gltf = await new Promise<{ scene: THREE.Object3D }>((res, rej) =>
    new GLTFLoader().parse(arrayBuffer, "", res, (e: unknown) => rej(new Error(String(e)))),
  );
  const scene = gltf.scene;
  const byTail = new Map<string, THREE.Object3D>();
  scene.traverse((o) => {
    if ((o as THREE.Bone).isBone) byTail.set(o.name.split("|").pop() as string, o);
  });
  const pick = (...names: string[]) => {
    for (const n of names) if (byTail.has(n)) return byTail.get(n);
    return undefined;
  };
  const bones: Record<string, THREE.Object3D | undefined> = {
    hips: pick("Hips"), abdomen: pick("Spine"), spine2: pick("Spine2"), neck: pick("Neck"), head: pick("Head"),
    lShoulder: pick("LeftShoulder"), lArm: pick("LeftArm"), lForeArm: pick("LeftForeArm"), lWrist: pick("LeftHand"),
    rShoulder: pick("RightShoulder"), rArm: pick("RightArm"), rForeArm: pick("RightForeArm"), rWrist: pick("RightHand"),
    lHip: pick("LeftUpLeg"), lKnee: pick("LeftLeg"), lAnkle: pick("LeftFoot"),
    rHip: pick("RightUpLeg"), rKnee: pick("RightLeg"), rAnkle: pick("RightFoot"),
  };
  const identity: Record<string, THREE.Quaternion> = {};
  for (const [k, v] of Object.entries(bones)) if (v) identity[k] = v.quaternion.clone();
  scene.updateMatrixWorld(true);
  const worldPos = (b?: THREE.Object3D) => b?.getWorldPosition(new THREE.Vector3()) ?? new THREE.Vector3();
  const headHeight = worldPos(bones.head).y;
  // 头部朝向：头部骨骼世界旋转作用于静止态「最朝上」的本地轴，再看它相对世界竖直方向的偏角
  const restUp = bones.head?.getWorldQuaternion(new THREE.Quaternion()) ?? new THREE.Quaternion();
  const upAxis = [new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1)]
    .map((v) => ({ v, y: v.clone().applyQuaternion(restUp).y }))
    .sort((m, n) => n.y - m.y)[0].v;
  const measure = (p: JointPose) => {
    for (const [k, v] of Object.entries(bones)) if (v && identity[k]) v.quaternion.copy(identity[k]);
    scene.updateMatrixWorld(true);
    applyPoseToGlb(bones, identity, p);
    scene.updateMatrixWorld(true);
    const up = upAxis.clone().applyQuaternion(bones.head?.getWorldQuaternion(new THREE.Quaternion()) ?? new THREE.Quaternion());
    return {
      pitch: THREE.MathUtils.radToDeg(Math.atan2(up.z, up.y)),
      roll: THREE.MathUtils.radToDeg(Math.atan2(up.x, up.y)),
      hand: worldPos(bones.rWrist),
    };
  };
  const rest = measure({ ...defaultPose() });
  return {
    headHeight,
    headPitch: (p) => measure(p).pitch - rest.pitch,
    headRoll: (p) => measure(p).roll - rest.roll,
    rightHand: (p) => measure(p).hand,
  };
}

describe("动作轨迹 · 真模型层（真实 bodykun.glb）", () => {
  it("挥手：右手在头部高度左右摆动 ≥15cm，不扭转上臂", async () => {
    const rig = await loadRealRig();
    const hands = sampleCycle(MOTION_WAVE_HELLO, 96).map((p) => rig.rightHand(p));
    const xs = hands.map((h) => h.x);
    const ys = hands.map((h) => h.y);
    expect(Math.max(...xs) - Math.min(...xs)).toBeGreaterThanOrEqual(0.15);
    // 手始终在头部高度上下 20cm 以内：举得够高、也不会戳到脸
    for (const y of ys) expect(Math.abs(y - rig.headHeight)).toBeLessThanOrEqual(0.2);
  });

  it("挥手：头不摇晃", async () => {
    const rig = await loadRealRig();
    let worst = 0;
    for (const p of sampleCycle(MOTION_WAVE_HELLO, 96)) worst = Math.max(worst, Math.abs(rig.headPitch(p)), Math.abs(rig.headRoll(p)));
    expect(worst).toBeLessThanOrEqual(4);
  });

  it("下蹲：蹲到底时头只略低（前倾 8~22°）", async () => {
    const rig = await loadRealRig();
    const pitch = rig.headPitch(sampleCompositeMotion([MOTION_SQUAT_RISE], 1000).pose);
    expect(pitch).toBeGreaterThanOrEqual(8);
    expect(pitch).toBeLessThanOrEqual(22);
  });

  it("走姿 / 呼吸：头在真模型上保持平视", async () => {
    const rig = await loadRealRig();
    for (const motion of [MOTION_WALK_GAIT, MOTION_BREATHING]) {
      let worst = 0;
      for (const p of sampleCycle(motion, 96)) worst = Math.max(worst, Math.abs(rig.headPitch(p)));
      expect(worst).toBeLessThanOrEqual(2);
    }
  });
});
