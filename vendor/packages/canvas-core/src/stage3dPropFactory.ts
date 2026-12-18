import * as THREE from "three";
import { defaultPose, makeRiggedHumanoid } from "./riggedHumanoid";
import { makeLibraryModel } from "./stage3dModelLibrary";

//
// 导演台几何体工厂（从 Stage3D.tsx 抽出，2026-12-18）。
// 仅保留旧几何/模型的 Three.js 构建；无 React、无组件状态。
// 抽出动机：Stage3D.tsx 已顶到单文件规模守卫（4653/4653），后续场景导入导出/接线需先腾行数。
//
export function makeProp(
  kind: string,
  color: string,
  modelId?: string,
  dims?: [number, number, number],
): THREE.Object3D {
  if (kind === "actor") {
    return makeRiggedHumanoid(color, defaultPose());
  }
  if (kind === "model") return makeLibraryModel(modelId, color, dims);
  const mat = new THREE.MeshStandardMaterial({ color, roughness: 0.6 });
  if (kind === "box") {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.6, 0.6), mat);
    mesh.position.y = 0.3;
    mesh.castShadow = true;
    return mesh;
  }
  if (kind === "cylinder") {
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.28, 0.8, 16), mat);
    mesh.position.y = 0.4;
    mesh.castShadow = true;
    return mesh;
  }
  if (kind === "sphere") {
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(0.35, 24, 16), mat);
    mesh.position.y = 0.35;
    mesh.castShadow = true;
    return mesh;
  }
  if (kind === "half-dome") {
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(0.5, 24, 16, 0, Math.PI * 2, 0, Math.PI / 2), mat);
    mesh.position.y = 0;
    mesh.castShadow = true;
    return mesh;
  }
  if (kind === "chair") {
    const group = new THREE.Group();
    const seatMat = new THREE.MeshStandardMaterial({ color, roughness: 0.7 });
    const legMat = new THREE.MeshStandardMaterial({ color: "#3a3a3a", roughness: 0.5 });
    const seat = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.05, 0.5), seatMat);
    seat.position.y = 0.45;
    seat.castShadow = true;
    seat.userData.propBody = true;
    group.add(seat);
    const back = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.5, 0.04), seatMat);
    back.position.set(0, 0.72, -0.22);
    back.castShadow = true;
    back.userData.propBody = true;
    group.add(back);
    for (const [x, z] of [[-0.2, -0.2], [0.2, -0.2], [-0.2, 0.2], [0.2, 0.2]]) {
      const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.02, 0.45, 8), legMat);
      leg.position.set(x, 0.225, z);
      leg.castShadow = true;
      group.add(leg);
    }
    return group;
  }
  if (kind === "table") {
    const group = new THREE.Group();
    const topMat = new THREE.MeshStandardMaterial({ color, roughness: 0.5 });
    const legMat = new THREE.MeshStandardMaterial({ color: "#3a3a3a", roughness: 0.4 });
    const top = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.06, 0.7), topMat);
    top.position.y = 0.75;
    top.castShadow = true;
    top.userData.propBody = true;
    group.add(top);
    for (const [x, z] of [[-0.5, -0.28], [0.5, -0.28], [-0.5, 0.28], [0.5, 0.28]]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.75, 0.05), legMat);
      leg.position.set(x, 0.375, z);
      leg.castShadow = true;
      group.add(leg);
    }
    return group;
  }
  const fallback = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.5, 0.5), mat);
  fallback.position.y = 0.25;
  fallback.castShadow = true;
  return fallback;
}
