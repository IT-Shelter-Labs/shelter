import { Euler, Quaternion, Vector3, type Object3D } from "three";
import type { VRMHumanoid } from "@pixiv/three-vrm";

/** Hang the body from the lower pelvis. Limb directions are in world space so that
 * arms can hang down even while the torso is pitched nearly horizontal. */
export class CarryPose {
  weight = 0;
  private readonly hips;
  private readonly spine;
  private readonly chest;
  private readonly neck;
  private readonly limbs: { bone: Object3D; child: Object3D; side: number; type: "arm" | "thigh" | "shin" | "foot" }[] = [];
  private readonly angles = new Euler();
  private readonly rotation = new Quaternion();
  private readonly parent = new Quaternion();
  private readonly identity = new Quaternion();
  private readonly direction = new Vector3();
  private readonly current = new Vector3();

  constructor(humanoid: VRMHumanoid, private readonly forward: number) {
    this.hips = humanoid.getNormalizedBoneNode("hips");
    this.spine = humanoid.getNormalizedBoneNode("spine");
    this.chest = humanoid.getNormalizedBoneNode("chest");
    this.neck = humanoid.getNormalizedBoneNode("neck");
    for (const [side, sign] of [["left", 1], ["right", -1]] as const) {
      for (const [joint, tip, type] of [["UpperArm", "LowerArm", "arm"], ["LowerArm", "Hand", "arm"],
        ["UpperLeg", "LowerLeg", "thigh"], ["LowerLeg", "Foot", "shin"], ["Foot", "Toes", "foot"]] as const) {
        const bone = humanoid.getNormalizedBoneNode(`${side}${joint}`);
        const child = humanoid.getNormalizedBoneNode(`${side}${tip}`);
        if (bone && child?.parent === bone && child.position.lengthSq() > 1e-8) this.limbs.push({ bone, child, side: sign, type });
      }
    }
  }

  blend(held: boolean, dt: number) {
    this.weight += ((held ? 1 : 0) - this.weight) * (1 - Math.exp(-dt * (held ? 14 : 8)));
    if (!held && this.weight < .005) this.weight = 0;
  }

  grip(height: number, point: Vector3) {
    return this.hips?.localToWorld(point.set(0, -height * .068, -this.forward * height * .032));
  }

  apply(roll: number, pitch: number) {
    if (this.weight === 0) return;
    const bend = (bone: Object3D | null, angle: number, twist: number) => {
      bone?.quaternion.premultiply(this.rotation.setFromEuler(this.angles.set(
        angle * this.forward * this.weight, 0, twist * this.weight)));
    };
    bend(this.hips, .67 + pitch * 1.35, roll * .75);
    bend(this.spine, (this.chest ? 1.10 : 1.48) + pitch * 1.6, roll * 1.3);
    bend(this.chest, .38, roll * .55);
    bend(this.neck, .25, -roll * .7);

    for (const { bone, child, side, type } of this.limbs) {
      // A little separation keeps sleeves and boots readable in profile.
      const x = (type === "arm" ? side * .09 : side * .035) + roll * (type === "arm" ? 1.8 : .65);
      const z = type === "arm" ? .07 + pitch * 2.2 : type === "shin" ? -.16 + pitch * 1.8 :
        type === "foot" ? .8 + pitch * 2 : .06 + pitch;
      this.direction.set(x, -1, z);
      if (bone.parent) this.direction.applyQuaternion(bone.parent.getWorldQuaternion(this.parent).invert());
      this.current.copy(child.position).normalize().applyQuaternion(bone.quaternion);
      this.rotation.setFromUnitVectors(this.current, this.direction.normalize());
      bone.quaternion.premultiply(this.rotation.slerp(this.identity, 1 - this.weight)).normalize();
    }
  }
}
