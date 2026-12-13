import { Mesh, Vector3, type Object3D } from "three";
import type { VRM, VRMHumanBoneName } from "@pixiv/three-vrm";

/** Avoid drawing dense meshes a second time just for their outlines. Preserve
 * facial outlines and material settings on the surface pass. */
export function useDenseMeshBudget(vrm: VRM) {
  const meshes: { mesh: Mesh; triangles: number }[] = [];
  let total = 0;
  vrm.scene.traverse(node => {
    if (!(node instanceof Mesh)) return;
    const triangles = (node.geometry.index?.count ?? node.geometry.getAttribute("position")?.count ?? 0) / 3;
    total += triangles;
    meshes.push({ mesh: node, triangles });
  });
  if (total < 140_000) return false;
  for (const { mesh, triangles } of meshes) {
    if (triangles < 6_500 || mesh.morphTargetInfluences?.length || !Array.isArray(mesh.material)) continue;
    for (const material of mesh.material) {
      if ("isOutline" in material && material.isOutline === true) material.visible = false;
    }
  }
  return true;
}

/** Pointer picking only needs the body, hands and feet. Dense VRMs can have
 * hundreds of thousands of skinned triangles and multiple outline passes. */
export class BodyHitArea {
  private readonly segments: { a: Object3D; b: Object3D; radius: number; extension: number }[] = [];
  private readonly head: Object3D | null;
  private readonly a = new Vector3();
  private readonly b = new Vector3();

  constructor(vrm: VRM) {
    this.head = vrm.humanoid.getNormalizedBoneNode("head");
    const add = (from: VRMHumanBoneName, to: VRMHumanBoneName, radius: number, extension = 1) => {
      const a = vrm.humanoid.getNormalizedBoneNode(from);
      const b = vrm.humanoid.getNormalizedBoneNode(to);
      if (a && b) this.segments.push({ a, b, radius, extension });
    };
    add("hips", vrm.humanoid.getNormalizedBoneNode("neck") ? "neck" : "head", .12);
    for (const side of ["left", "right"] as const) {
      add("chest", `${side}UpperArm`, .07);
      add(`${side}UpperArm`, `${side}LowerArm`, .053);
      add(`${side}LowerArm`, `${side}Hand`, .048, 1.13);
      add("hips", `${side}UpperLeg`, .072);
      add(`${side}UpperLeg`, `${side}LowerLeg`, .063);
      add(`${side}LowerLeg`, `${side}Foot`, .05, 1.13);
      add(`${side}Foot`, `${side}Toes`, .043);
    }
  }

  hit(x: number, y: number, height: number) {
    // Pick against the last rendered pose. Updating each ancestor chain
    // here would repeat the render traversal while handling pointer input.
    if (this.head) {
      this.a.setFromMatrixPosition(this.head.matrixWorld);
      if (Math.hypot(this.a.x - x, this.a.y + height * .047 - y) <= Math.max(12, height * .102)) return true;
    }
    for (const segment of this.segments) {
      this.a.setFromMatrixPosition(segment.a.matrixWorld);
      this.b.setFromMatrixPosition(segment.b.matrixWorld);
      const dx = this.b.x - this.a.x, dy = this.b.y - this.a.y;
      const length2 = dx * dx + dy * dy;
      const t = length2 ? Math.min(segment.extension, Math.max(0, ((x - this.a.x) * dx + (y - this.a.y) * dy) / length2)) : 0;
      const radius = Math.max(8, segment.radius * height);
      if ((x - this.a.x - dx * t) ** 2 + (y - this.a.y - dy * t) ** 2 <= radius ** 2) return true;
    }
    return false;
  }
}
