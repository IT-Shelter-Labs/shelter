import { Vector3, type Object3D } from "three";
import { VRMSpringBoneCollider, VRMSpringBoneColliderShapeSphere, VRMSpringBoneJoint, VRMSpringBoneManager, type VRM } from "@pixiv/three-vrm";
import { SpringScale } from "./physics";

const hairBone = (bone: Object3D) => /hair|bang|braid|ponytail|^tail_\d+_[lr]$/i.test(bone.name) && !/hairpin/i.test(bone.name);

/** Some exported VRMs have weighted hair chains but no physics on those bones. */
export class HairMotion {
  private readonly manager = new VRMSpringBoneManager();
  private readonly scale: SpringScale;
  private readonly collider: VRMSpringBoneColliderShapeSphere | undefined;
  private readonly velocity = new Vector3();
  private readonly position = new Vector3();
  private readonly previous = new Vector3();
  private enabled = false;

  constructor(vrm: VRM) {
    const head = vrm.humanoid.getRawBoneNode("head");
    const authored = new Set(Array.from(vrm.springBoneManager?.joints ?? [], joint => joint.bone));
    if (head) for (const root of head.children) {
      if (!hairBone(root)) continue;
      const chain = [root];
      while (chain.length < 9) {
        const next = chain.at(-1)!.children.find(hairBone);
        if (!next || next.position.lengthSq() < .00003) break;
        chain.push(next);
      }
      if (chain.length < 2 || chain.some(bone => authored.has(bone))) continue;
      const length = chain.slice(1).reduce((sum, bone) => sum + bone.position.length(), 0);
      const long = length > .19;
      const colliders = [];
      if (long) {
        if (!this.collider) {
          const center = head.getWorldPosition(new Vector3()).add(new Vector3(0, .085, 0));
          this.collider = new VRMSpringBoneColliderShapeSphere({ offset: head.worldToLocal(center), radius: .072 });
          head.add(new VRMSpringBoneCollider(this.collider));
        }
        colliders.push({ colliders: head.children.filter((node): node is VRMSpringBoneCollider =>
          node instanceof VRMSpringBoneCollider && node.shape === this.collider) });
      }
      for (let i = 0; i + 1 < chain.length; ++i) {
        const joint = new VRMSpringBoneJoint(chain[i], chain[i + 1], {
          stiffness: long ? 1.7 : 5.5, gravityPower: long ? 4.8 : .7, dragForce: .54, hitRadius: .008,
        }, colliders);
        joint.center = vrm.scene;
        this.manager.addJoint(joint);
      }
    }
    this.scale = new SpringScale(this.manager.joints);
    if (this.manager.joints.size) this.manager.setInitState();
  }

  get count() { return this.manager.joints.size; }

  update(dt: number, actor: Object3D, gravity: number, stiffness: number, enabled: boolean, resumed: boolean) {
    if (!this.count) return;
    if (enabled !== this.enabled || resumed && enabled) {
      this.manager.reset();
      this.previous.copy(actor.position);
      this.velocity.set(0, 0, 0);
    }
    this.enabled = enabled;
    if (!enabled) return;
    const scale = actor.scale.x;
    this.scale.apply(scale, gravity, stiffness);
    if (this.collider) this.collider.radius = .072 * scale;
    this.position.copy(actor.position).sub(this.previous).multiplyScalar(1 / Math.max(1, scale)).clampLength(0, .23);
    this.velocity.lerp(this.position, 1 - Math.exp(-dt * 13));
    this.previous.copy(actor.position);
    for (const { settings } of this.manager.joints) {
      settings.gravityDir.set(-this.velocity.x * 4, -.99 - this.velocity.y * 4, 0).normalize();
    }
    this.manager.update(Math.min(dt, .05));
  }
}
