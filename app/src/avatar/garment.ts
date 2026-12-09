import * as THREE from "three";
import {
  VRMSpringBoneCollider, VRMSpringBoneColliderShapeCapsule, VRMSpringBoneJoint,
  VRMSpringBoneManager, type VRM,
} from "@pixiv/three-vrm";
import { SpringScale } from "./physics";

/** Some catalog VRMs include skirt skinning but export no skirt spring groups.
 * Simulate one joint per panel and collide against the two animated thighs. */
export class GarmentMotion {
  private readonly manager = new VRMSpringBoneManager();
  private readonly capsules: {
    collider: VRMSpringBoneCollider; shape: VRMSpringBoneColliderShapeCapsule;
    radius: number; top: THREE.Vector3; bottom: THREE.Vector3;
  }[] = [];
  private readonly panels: { root: THREE.Object3D; rest: THREE.Vector3; axis: THREE.Vector3 }[] = [];
  private readonly hips: THREE.Object3D | null;
  private readonly waist = new THREE.Vector3();
  private readonly outward = new THREE.Vector3();
  private readonly sample = new THREE.Vector3();
  private readonly target = new THREE.Vector3();
  private readonly delta = new THREE.Vector3();
  private readonly correction = new THREE.Quaternion();
  private readonly scales: SpringScale;
  private scale = 0;
  private enabled = false;

  constructor(vrm: VRM) {
    this.hips = vrm.humanoid.getRawBoneNode("hips");
    // The exported skirt is a single blended patch across both thighs and
    // pelvis. Mixing fallback and authored transforms opens the seams.
    if (vrm.meta.metaVersion === "0" && vrm.meta.title === "Mita" && vrm.scene.getObjectByName("Skirt_F_2")) {
      this.scales = new SpringScale([]);
      return;
    }
    const thighs = [vrm.humanoid.getRawBoneNode("leftUpperLeg"), vrm.humanoid.getRawBoneNode("rightUpperLeg")];
    const authored = new Set(Array.from(vrm.springBoneManager?.joints ?? [], joint => joint.bone));
    const panels: { root: THREE.Object3D; rest: THREE.Vector3 }[] = [];
    const skirt = (bone: THREE.Object3D | null) => !!bone && /skirt_/i.test(bone.name);
    vrm.scene.traverse(root => {
      if (!skirt(root) || skirt(root.parent) || authored.has(root)) return;
      // Some rigs (including Mita) already skin sections directly to the
      // moving thighs. A spring on those sections fights the thigh transform.
      for (let parent = root.parent; parent; parent = parent.parent) {
        if (thighs.includes(parent)) return;
      }
      let end = root;
      while (true) {
        const next = end.children.find(node => skirt(node));
        if (!next) break;
        if (authored.has(next)) return;
        end = next;
      }
      if (end === root) return;
      const rest = root.worldToLocal(end.getWorldPosition(new THREE.Vector3()));
      if (rest.length() >= .045 && rest.length() <= .85) panels.push({ root, rest });
    });
    const colliders: VRMSpringBoneCollider[] = [];
    for (const side of ["left", "right"] as const) {
      if (!panels.length) break;
      const thigh = vrm.humanoid.getRawBoneNode(`${side}UpperLeg`);
      const knee = vrm.humanoid.getRawBoneNode(`${side}LowerLeg`);
      if (!thigh || !knee) continue;
      const axis = thigh.worldToLocal(knee.getWorldPosition(new THREE.Vector3()));
      const radius = axis.length() * .2;
      if (radius < .015 || radius > .2) continue;
      const shape = new VRMSpringBoneColliderShapeCapsule({
        offset: axis.clone().multiplyScalar(.12), tail: axis.multiplyScalar(.94), radius,
      });
      const collider = new VRMSpringBoneCollider(shape);
      this.capsules.push({ collider, shape, radius, top: new THREE.Vector3(), bottom: new THREE.Vector3() });
      colliders.push(collider);
      thigh.add(collider);
    }

    for (const {root, rest} of panels) {
      const tail = new THREE.Object3D();
      // Sample inside the hem, where a bent thigh can pass through the panel
      // even when the far end of the cloth clears the knee.
      tail.position.copy(rest).multiplyScalar(.7);
      root.add(tail);
      const joint = new VRMSpringBoneJoint(root, tail,
        { stiffness: 2.4, gravityPower: 3.8, dragForce: .66, hitRadius: .009 }, [{ colliders }]);
      joint.center = vrm.scene;
      this.manager.addJoint(joint);
      this.panels.push({ root, rest: tail.position, axis: tail.position.clone().normalize() });
    }
    this.scales = new SpringScale(this.manager.joints);
    this.manager.setInitState();
  }

  get supported() { return this.manager.joints.size > 0; }

  update(dt: number, scale: number, gravity: number, stiffness: number, enabled: boolean, resumed: boolean, carry = 0) {
    if (!this.supported) return;
    if (enabled !== this.enabled || resumed && enabled) this.manager.reset();
    this.enabled = enabled;
    if (!enabled) return;
    if (scale !== this.scale) {
      this.scale = scale;
      for (const {shape, radius} of this.capsules) shape.radius = radius * scale;
    }
    this.scales.apply(scale, gravity * THREE.MathUtils.lerp(.15 / 3.8, 1, carry), stiffness * (1 - carry * .45));
    for (const joint of this.manager.joints) joint.child?.updateWorldMatrix(true, false);
    this.manager.update(Math.min(dt, .05));
    this.keepPanelsOutsideThighs(scale);
  }

  /** Nearest-surface collision alone can push a panel inside when a knee
   *  crosses it in one step. Also enforce clearance towards the outside. */
  private keepPanelsOutsideThighs(scale: number) {
    if (!this.hips) return;
    this.waist.setFromMatrixPosition(this.hips.matrixWorld);
    for (const {collider, shape, top, bottom} of this.capsules) {
      top.setFromMatrixPosition(collider.colliderMatrix);
      bottom.copy(shape.tail).sub(shape.offset).applyMatrix4(collider.colliderMatrix);
    }
    for (const {root, rest, axis} of this.panels) {
      this.outward.setFromMatrixPosition(root.matrixWorld).sub(this.waist).setY(0).normalize();
      let bend = 0;
      for (const fraction of [.85, 1.35]) {
        this.sample.copy(rest).multiplyScalar(fraction).applyMatrix4(root.matrixWorld);
        for (const {shape, top, bottom} of this.capsules) {
          const height = bottom.y - top.y;
          if (Math.abs(height) < 1e-3) continue;
          const alongLeg = THREE.MathUtils.clamp((this.sample.y - top.y) / height, 0, 1);
          this.delta.copy(top).lerp(bottom, alongLeg).negate().add(this.sample);
          const radial = this.delta.dot(this.outward);
          const radius = shape.radius + .02 * scale;
          const clearanceSq = radius * radius - (this.delta.lengthSq() - radial * radial);
          if (clearanceSq > 0) bend = Math.max(bend, (Math.sqrt(clearanceSq) - radial) / fraction);
        }
      }
      if (bend <= 0) continue;
      this.target.copy(rest).applyMatrix4(root.matrixWorld)
        .addScaledVector(this.outward, Math.min(bend, rest.length() * scale * .8));
      root.worldToLocal(this.target).normalize();
      root.quaternion.multiply(this.correction.setFromUnitVectors(axis, this.target)).normalize();
      root.updateMatrix();
    }
  }
}
