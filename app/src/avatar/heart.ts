import * as THREE from "three";
import type { VRMHumanoid } from "@pixiv/three-vrm";

const IDENTITY = new THREE.Quaternion();
const UP = new THREE.Vector3(0, 1, 0);

/** Adapted from the OpenANI-1 two-bone wrist alignment in rig.py (Apache-2.0).
 * The clip supplies orientation and finger shapes, the live VRM supplies arm lengths. */
export class HeartPose {
  private arms;
  private across = new THREE.Vector3();
  private midpoint = new THREE.Vector3();
  private target = new THREE.Vector3();
  private direction = new THREE.Vector3();
  private pole = new THREE.Vector3();
  private elbow = new THREE.Vector3();
  private before = new THREE.Vector3();
  private after = new THREE.Vector3();
  private rotation = new THREE.Quaternion();
  private parentRotation = new THREE.Quaternion();
  private localDelta = new THREE.Quaternion();
  private palmRotation = new THREE.Quaternion();
  private fingerPoint = new THREE.Vector3();

  constructor(humanoid: VRMHumanoid) {
    this.arms = (["left", "right"] as const).map(side => ({
      upper: humanoid.getNormalizedBoneNode(`${side}UpperArm`),
      lower: humanoid.getNormalizedBoneNode(`${side}LowerArm`),
      hand: humanoid.getNormalizedBoneNode(`${side}Hand`),
      index: humanoid.getNormalizedBoneNode(`${side}IndexDistal`),
      thumb: humanoid.getNormalizedBoneNode(`${side}ThumbDistal`),
      shoulderPosition: new THREE.Vector3(),
      elbowPosition: new THREE.Vector3(),
      wristPosition: new THREE.Vector3(),
      contact: new THREE.Vector3(),
    }));
  }

  update(time: number, duration: number) {
    const weight = THREE.MathUtils.smoothstep(time, .9, 1.8) *
      (1 - THREE.MathUtils.smoothstep(time, duration - 1.3, duration - .6));
    if (weight <= .001) return;
    for (const arm of this.arms) {
      if (!arm.upper || !arm.lower || !arm.hand) return;
      arm.upper.getWorldPosition(arm.shoulderPosition);
      arm.lower.getWorldPosition(arm.elbowPosition);
      arm.hand.getWorldPosition(arm.wristPosition);
      if (arm.index && arm.thumb) {
        arm.index.getWorldPosition(arm.contact);
        arm.contact.lerp(arm.thumb.getWorldPosition(this.fingerPoint), .5);
      } else {
        arm.contact.copy(arm.wristPosition);
      }
    }
    const [left, right] = this.arms;
    this.across.subVectors(left.shoulderPosition, right.shoulderPosition);
    const width = this.across.length();
    if (width < 1e-5) return;
    this.across.divideScalar(width);
    this.midpoint.copy(left.contact).lerp(right.contact, .5);
    const center = this.before.copy(left.shoulderPosition).lerp(right.shoulderPosition, .5);
    this.midpoint.addScaledVector(this.across, -this.after.subVectors(this.midpoint, center).dot(this.across));

    this.arms.forEach((arm, index) => {
      const { upper, lower, hand, shoulderPosition: shoulder, elbowPosition, wristPosition } = arm;
      if (!upper || !lower || !hand) return;
      const upperLength = shoulder.distanceTo(elbowPosition);
      const lowerLength = elbowPosition.distanceTo(wristPosition);
      if (Math.min(upperLength, lowerLength) < 1e-5) return;
      const sign = index === 0 ? 1 : -1;
      const fingerRig = arm.index && arm.thumb;
      this.target.copy(this.midpoint).addScaledVector(this.across, sign * width * (fingerRig ? .025 : .18));
      this.target.add(this.before.subVectors(wristPosition, arm.contact));
      this.direction.subVectors(this.target, shoulder);
      const distance = this.direction.length();
      if (distance < 1e-5) return;
      this.direction.divideScalar(distance);
      const reach = THREE.MathUtils.clamp(distance, Math.abs(upperLength - lowerLength) + 1e-5, upperLength + lowerLength - 1e-5);
      const along = (upperLength ** 2 + reach ** 2 - lowerLength ** 2) / (2 * reach);
      this.pole.copy(this.across).multiplyScalar(sign).addScaledVector(UP, -.62);
      this.pole.addScaledVector(this.direction, -this.pole.dot(this.direction)).normalize();
      this.elbow.copy(shoulder).addScaledVector(this.direction, along)
        .addScaledVector(this.pole, Math.sqrt(Math.max(0, upperLength ** 2 - along ** 2)));
      this.target.copy(shoulder).addScaledVector(this.direction, reach);
      hand.getWorldQuaternion(this.palmRotation);
      this.swing(upper, this.before.subVectors(elbowPosition, shoulder), this.after.subVectors(this.elbow, shoulder), weight);
      lower.getWorldPosition(elbowPosition);
      hand.getWorldPosition(wristPosition);
      this.swing(lower, this.before.subVectors(wristPosition, elbowPosition), this.after.subVectors(this.target, elbowPosition), weight);
      hand.parent?.getWorldQuaternion(this.parentRotation);
      hand.quaternion.copy(this.parentRotation.invert().multiply(this.palmRotation)).normalize();
    });
  }

  private swing(bone: THREE.Object3D, before: THREE.Vector3, after: THREE.Vector3, weight: number) {
    this.rotation.setFromUnitVectors(before.normalize(), after.normalize());
    this.rotation.slerp(IDENTITY, 1 - weight);
    const parent = bone.parent?.getWorldQuaternion(this.parentRotation) ?? this.parentRotation.identity();
    this.localDelta.copy(parent).invert().multiply(this.rotation).multiply(parent);
    bone.quaternion.premultiply(this.localDelta).normalize();
  }
}
