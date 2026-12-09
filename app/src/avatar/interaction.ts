import { Euler, MathUtils, Vector3, Quaternion, type Object3D } from "three";
import type { VRMHumanoid } from "@pixiv/three-vrm";

type Limb = { upper: Object3D; lower: Object3D; tip: Object3D; kind: "arm" | "leg" };
const neutral = new Quaternion();

/** Two-link reach adapted from the arm alignment in OpenANI-1 rig.py.
 * Preserve the elbow or knee plane and both segment lengths. */
export class BodyInteraction {
  private readonly limbs: Limb[] = [];
  private readonly head;
  private readonly neck;
  private readonly headTilt = new Euler();
  private readonly target = new Vector3();
  private readonly pointerOrigin = new Vector3();
  private readonly initialWrist = new Vector3();
  private readonly shoulder = new Vector3();
  private readonly elbow = new Vector3();
  private readonly wrist = new Vector3();
  private readonly direction = new Vector3();
  private readonly pole = new Vector3();
  private readonly nextElbow = new Vector3();
  private readonly before = new Vector3();
  private readonly after = new Vector3();
  private readonly rotation = new Quaternion();
  private readonly parent = new Quaternion();
  private readonly local = new Quaternion();
  private limb: Limb | undefined;
  private part: "head" | "limb" | null = null;
  private height = 1;
  private headSteer = 1;
  private held = false;
  private blend = 0;

  private readonly forward: number;

  constructor(humanoid: VRMHumanoid, forward = 1) {
    this.forward = forward;
    this.head = humanoid.getNormalizedBoneNode("head");
    this.neck = humanoid.getNormalizedBoneNode("neck") ?? this.head;
    for (const side of ["left", "right"] as const) {
      for (const [first, second, end, kind] of [["UpperArm", "LowerArm", "Hand", "arm"],
        ["UpperLeg", "LowerLeg", "Foot", "leg"]] as const) {
        const upper = humanoid.getNormalizedBoneNode(`${side}${first}`);
        const lower = humanoid.getNormalizedBoneNode(`${side}${second}`);
        const tip = humanoid.getNormalizedBoneNode(`${side}${end}`);
        if (upper && lower && tip) this.limbs.push({ upper, lower, tip, kind });
      }
    }
  }

  get active() { return this.held || this.blend > .005; }
  get petting() { return this.part === "head" ? this.blend : 0; }

  grab(x: number, y: number, height: number, facing = 0) {
    this.head?.getWorldPosition(this.before);
    if (this.head && Math.hypot(this.before.x - x, this.before.y + height * .047 - y) < Math.max(12, height * .102)) {
      this.part = "head";
      // The scene already turns VRM 0 models forwards. Screen direction is the same for both VRM versions.
      this.headSteer = Math.cos(facing) < -1e-6 ? -1 : 1;
    } else {
      let best = Math.max(8, height * .047);
      let selected: Limb | undefined;
      for (const limb of this.limbs) {
        limb.lower.getWorldPosition(this.elbow);
        limb.tip.getWorldPosition(this.wrist);
        const dx = this.wrist.x - this.elbow.x, dy = this.wrist.y - this.elbow.y;
        const t = MathUtils.clamp(((x - this.elbow.x) * dx + (y - this.elbow.y) * dy) / Math.max(1, dx * dx + dy * dy), 0, 1.13);
        const distance = Math.hypot(x - this.elbow.x - t * dx, y - this.elbow.y - t * dy);
        if (distance >= best) continue;
        selected = limb;
        best = distance;
      }
      if (!selected) return null;
      this.part = "limb";
      this.limb = selected;
      this.limb.tip.getWorldPosition(this.initialWrist);
    }
    this.height = height;
    this.pointerOrigin.set(x, y, 0);
    this.held = true;
    this.move(x, y);
    return this.part === "head" ? "head" : this.limb!.kind;
  }

  move(x: number, y: number) {
    if (!this.held) return;
    this.target.set(x - this.pointerOrigin.x, y - this.pointerOrigin.y, 0);
    if (this.part === "limb") this.target.add(this.initialWrist);
  }

  release() { this.held = false; }

  apply(dt: number) {
    this.blend += ((this.held ? 1 : 0) - this.blend) * (1 - Math.exp(-dt * 16));
    if (this.blend <= .005) return;
    if (this.part === "head") {
      const steer = 5 / Math.max(30, this.height);
      const yaw = MathUtils.clamp(this.target.x * steer, -.48, .48);
      const pitch = MathUtils.clamp(-this.target.y * steer + .07, -.35, .39);
      this.headTilt.set(pitch * this.forward * this.blend, yaw * this.headSteer * this.blend, -.24 * yaw * this.blend);
      this.neck?.quaternion.premultiply(this.rotation.setFromEuler(this.headTilt));
      return;
    }
    if (!this.limb) return;
    const { upper, lower, tip, kind } = this.limb;
    upper.getWorldPosition(this.shoulder);
    lower.getWorldPosition(this.elbow);
    tip.getWorldPosition(this.wrist);
    const a = this.shoulder.distanceTo(this.elbow), b = this.elbow.distanceTo(this.wrist);
    if (Math.min(a, b) < 1e-5) return;
    const distance = this.direction.subVectors(this.target, this.shoulder).length();
    if (distance < 1e-5) return;
    this.direction.divideScalar(distance);
    const reach = MathUtils.clamp(distance, Math.abs(a - b) + .01, a + b - .01);
    const along = (a * a + reach * reach - b * b) / (2 * reach);
    this.pole.subVectors(this.elbow, this.shoulder);
    this.pole.addScaledVector(this.direction, -this.pole.dot(this.direction));
    if (this.pole.lengthSq() < 1e-4) {
      this.pole.set(0, kind === "leg" ? 0 : -1, kind === "leg" ? 1 : -.25);
      this.pole.addScaledVector(this.direction, -this.pole.dot(this.direction));
    }
    this.pole.normalize();
    this.nextElbow.copy(this.shoulder).addScaledVector(this.direction, along)
      .addScaledVector(this.pole, Math.sqrt(Math.max(0, a * a - along * along)));
    this.swing(upper, this.before.subVectors(this.elbow, this.shoulder), this.after.subVectors(this.nextElbow, this.shoulder));
    tip.getWorldPosition(this.wrist);
    lower.getWorldPosition(this.elbow);
    this.after.copy(this.shoulder).addScaledVector(this.direction, reach).sub(this.elbow);
    this.swing(lower, this.before.subVectors(this.wrist, this.elbow), this.after);

    if (kind === "arm" && this.head) {
      this.head.getWorldPosition(this.before);
      if (this.head.parent) this.head.parent.getWorldQuaternion(this.parent); else this.parent.identity();
      this.after.subVectors(this.target, this.before).applyQuaternion(this.parent.invert());
      const yaw = MathUtils.clamp(Math.atan2(this.after.x, Math.abs(this.after.z) + a), -.5, .5);
      const pitch = MathUtils.clamp(-Math.atan2(this.after.y, Math.hypot(this.after.x, this.after.z) + a), -.35, .45);
      this.rotation.setFromAxisAngle(this.direction.set(0, 1, 0), yaw * this.blend * this.forward);
      this.head.quaternion.premultiply(this.rotation).premultiply(
        this.rotation.setFromAxisAngle(this.direction.set(1, 0, 0), pitch * this.blend * this.forward)).normalize();
    }
  }

  private swing(bone: Object3D, before: Vector3, after: Vector3) {
    this.rotation.copy(neutral).slerp(this.local.setFromUnitVectors(before.normalize(), after.normalize()), this.blend);
    if (bone.parent) bone.parent.getWorldQuaternion(this.parent); else this.parent.identity();
    this.local.copy(this.parent).invert().multiply(this.rotation).multiply(this.parent);
    bone.quaternion.premultiply(this.local).normalize();
  }
}
