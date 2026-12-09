import { SkinnedMesh } from "three";
import type { VRM } from "@pixiv/three-vrm";

/** The VRM0 Ryuko export binds the iris and eyelash geometry to the hips.
 *  Repair those facial vertices in memory and retain the original bind pose. */
export function repairFacialSkinning(vrm: VRM) {
  if (vrm.meta.metaVersion !== "0" || vrm.meta.title !== "Ryuko Mataoi") return;
  const mesh = vrm.scene.getObjectByName("7_bodya_01_0_0");
  if (!(mesh instanceof SkinnedMesh)) return;
  const { position, skinIndex, skinWeight } = mesh.geometry.attributes;
  if (!position || !skinIndex || !skinWeight) return;
  const hipsBone = vrm.humanoid.getRawBoneNode("hips");
  const headBone = vrm.humanoid.getRawBoneNode("head");
  const hips = mesh.skeleton.bones.findIndex(bone => bone === hipsBone);
  const head = mesh.skeleton.bones.findIndex(bone => bone === headBone);
  if (hips < 0 || head < 0) return;
  const indices = skinIndex.clone();
  for (let i = 0; i < skinIndex.count; i++) {
    // Face bounds in the mesh's model-space coordinates, in metres.
    if (skinIndex.getX(i) === hips && skinWeight.getX(i) > .999 &&
        position.getY(i) > 1.55 && Math.abs(position.getX(i)) < .14) {
      indices.setX(i, head);
    }
  }
  mesh.geometry.setAttribute("skinIndex", indices);
}
