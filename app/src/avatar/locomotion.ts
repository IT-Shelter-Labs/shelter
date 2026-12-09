import * as THREE from "three";
import { VRMHumanBoneList, type VRM, type VRMHumanBoneName } from "@pixiv/three-vrm";
import { createVRMAnimationHumanoidTracks, type VRMAnimation } from "@pixiv/three-vrm-animation";
import type { Point } from "./desktop";

/** Shortest angular path, including a turn across the -PI / PI boundary. */
export function turnTowards(current: number, target: number, dt: number) {
  const delta = Math.atan2(Math.sin(target - current), Math.cos(target - current));
  return current + delta * (1 - Math.exp(-Math.max(0, dt) * 8));
}

export function heading(direction: Point) {
  return Math.atan2(direction.x, -direction.y * 1.6);
}

const TURN_YAW = new Map([
  ["turn-front", 0], ["turn-back", Math.PI],
  ["turn-left", -Math.PI / 2], ["turn-right", Math.PI / 2],
]);

export function turnYaw(action: string) { return TURN_YAW.get(action); }

/** Select the models with a dedicated stance independently of cloth simulation. */
export function tailoredIdle(vrm: Pick<VRM, "meta" | "scene">) {
  if (vrm.meta.metaVersion !== "0") return false;
  switch (vrm.meta.title) {
    case "Mita": return !!vrm.scene.getObjectByName("Skirt_F_2");
    case "Ryuko Mataoi": return true;
    case "1": return !!vrm.scene.getObjectByName("119joint_HairB_1") && !!vrm.scene.getObjectByName("201joint_skirt_0_0");
    case "Hoshimi": return !!vrm.scene.getObjectByName("34joint_HairS1_01");
    default: return false;
  }
}

/** Sample the retargeted tracks directly, away from the live rig. */
export class PoseClip {
  readonly bones = new Map<VRMHumanBoneName, { position: THREE.Vector3; quaternion: THREE.Quaternion }>();
  readonly duration: number;
  private readonly rotations: { target: THREE.Quaternion; track: THREE.Interpolant }[] = [];
  private readonly translation?: { target: THREE.Vector3; track: THREE.Interpolant };
  private lastTime = NaN;
  constructor(animation: VRMAnimation, vrm: VRM) {
    for (const name of VRMHumanBoneList) {
      const source = vrm.humanoid.getNormalizedBoneNode(name);
      if (!source) continue;
      this.bones.set(name, { position: source.position.clone(), quaternion: source.quaternion.clone() });
    }
    this.duration = animation.duration;
    const tracks = createVRMAnimationHumanoidTracks(animation, vrm.humanoid, vrm.meta.metaVersion);
    for (const [name, track] of tracks.rotation) {
      const bone = this.bones.get(name);
      if (bone) this.rotations.push({ target: bone.quaternion, track: track.InterpolantFactoryMethodLinear() });
    }
    // A VRM may have its pelvis slightly in front of its model origin. Keep
    // that reference offset; transfer the sway, not the source rig's origin.
    const hips = this.bones.get("hips");
    const rest = vrm.humanoid.normalizedRestPose.hips?.position;
    const position = tracks.translation.get("hips");
    if (position && rest) {
      const ratio = rest[1] / animation.restHipsPosition.y;
      const sign = vrm.meta.metaVersion === "0" ? -1 : 1;
      for (let i = 0; i < position.values.length; i += 3) {
        position.values[i] += rest[0] - animation.restHipsPosition.x * ratio * sign;
        position.values[i + 2] += rest[2] - animation.restHipsPosition.z * ratio * sign;
      }
    }
    if (position && hips) this.translation = { target: hips.position, track: position.InterpolantFactoryMethodLinear() };
  }
  sample(time: number, loop = true) {
    const at = loop && this.duration > 0 ? ((time % this.duration) + this.duration) % this.duration
      : Math.max(0, Math.min(this.duration, time));
    if (at === this.lastTime) return;
    this.lastTime = at;
    for (const { target, track } of this.rotations) target.fromArray(track.evaluate(at)).normalize();
    if (this.translation) this.translation.target.fromArray(this.translation.track.evaluate(at));
  }
  dispose() { this.rotations.length = 0; this.bones.clear(); }
}

/** Retargeted full-body clips; step phase is driven by distance, not a timer. */
export class Locomotion {
  private idle: PoseClip;
  private walk: PoseClip;
  private formal: PoseClip;
  private dance: PoseClip;
  private gestures: Record<string, PoseClip>;
  private weight = 0;
  private idleWeight = 1;
  private phase = 0;
  private lastDistance = 0;
  private ground = new Map<VRMHumanBoneName, number>();
  private point = new THREE.Vector3();
  private idleAngles = new THREE.Euler();
  private idleRotation = new THREE.Quaternion();
  yaw = 0;
  facing = 0;
  /** 1.3 m per full gait cycle. Fitted clothing uses a shorter stride. */
  stride: number;
  private readonly fittedClothes: boolean;
  private readonly tailoredStance: boolean;
  private readonly leftSide: number;
  private vrm: VRM;
  constructor(vrm: VRM, animations: VRMAnimation[], { fittedClothes = false, tailoredStance = tailoredIdle(vrm) } = {}) {
    this.vrm = vrm;
    this.fittedClothes = fittedClothes;
    this.tailoredStance = tailoredStance;
    const left = vrm.humanoid.getNormalizedBoneNode("leftUpperLeg");
    const right = vrm.humanoid.getNormalizedBoneNode("rightUpperLeg");
    this.leftSide = Math.sign((left?.position.x ?? 1) - (right?.position.x ?? 0)) || 1;
    if (animations.length !== 7) throw new Error("Неполный набор движений персонажа.");
    this.idle = new PoseClip(animations[0], vrm);
    this.walk = new PoseClip(animations[1], vrm);
    this.formal = new PoseClip(animations[2], vrm);
    this.dance = new PoseClip(animations[3], vrm);
    this.gestures = { wave: new PoseClip(animations[4], vrm), nod: new PoseClip(animations[5], vrm), bow: new PoseClip(animations[6], vrm) };
    const hipsHeight = vrm.humanoid.normalizedRestPose.hips?.position?.[1];
    if (!hipsHeight || hipsHeight <= 0) throw new Error("У модели некорректная высота таза.");
    this.stride = (fittedClothes ? .68 : 1.3) * hipsHeight / 0.9167;
    for (const name of ["leftFoot", "rightFoot", "leftToes", "rightToes"] as VRMHumanBoneName[]) {
      const bone = vrm.humanoid.getNormalizedBoneNode(name);
      if (bone) this.ground.set(name, vrm.scene.worldToLocal(bone.getWorldPosition(this.point)).y);
    }
  }
  get readyToRest() { return this.weight < 0.01; }
  get facingSettled() { return Math.abs(Math.atan2(Math.sin(this.facing - this.yaw), Math.cos(this.facing - this.yaw))) < .02; }
  get walkingWeight() { return this.weight; }
  begin() { this.lastDistance = 0; }
  update(dt: number, now: number, moving: boolean, speed: number, distance: number, direction: Point,
         scale: number, gesture: string, suppress = false, danceTime = 0, style = "natural", gestureTime = 0, animateIdle = true,
         idleIntensity = 1) {
    this.yaw = turnTowards(this.yaw, moving ? heading(direction) : this.facing, dt);
    if (!moving && this.facingSettled) this.yaw = this.facing;
    const pixelsPerCycle = this.stride * scale;
    const advance = Math.max(0, distance - this.lastDistance);
    this.lastDistance = distance;
    this.phase += advance / pixelsPerCycle * this.walk.duration;
    const blend = 1 - Math.exp(-dt * 12);
    this.weight += ((moving && speed > 0.5 ? 1 : 0) - this.weight) * blend;
    this.idleWeight += ((gesture === "stop" && !suppress ? 1 : 0) - this.idleWeight) * blend;
    const walkClip = style === "formal" ? this.formal : this.walk;
    const dancing = gesture === "dance" && !suppress;
    const action = !suppress ? this.gestures[gesture] : undefined;
    const actionWeight = action ? Math.max(0, Math.min(1, gestureTime / .25, (action.duration - gestureTime) / .35)) : 0;
    if (this.idleWeight > 0.001) this.idle.sample(animateIdle && !this.tailoredStance ? now : 0);
    if (this.weight > 0.001) walkClip.sample(this.phase);
    if (dancing) this.dance.sample(danceTime);
    action?.sample(gestureTime, false);
    for (const name of VRMHumanBoneList) {
      const bone = this.vrm.humanoid.getNormalizedBoneNode(name);
      if (!bone) continue;
      const idle = this.idle.bones.get(name);
      const walk = walkClip.bones.get(name), dance = this.dance.bones.get(name);
      if (idle && !this.tailoredStance) {
        bone.quaternion.slerp(idle.quaternion, this.idleWeight);
        if (name === "hips") bone.position.lerp(idle.position, this.idleWeight);
      } else if (idle && /Hand|Thumb|Index|Middle|Ring|Little/.test(name)) {
        // These rigs export straight fingers. Use part of the authored curl so
        // the fingers rest loosely instead of closing into fists.
        const curl = name.endsWith("Distal") ? .17 : name.endsWith("Intermediate") ? .24 : .36;
        bone.quaternion.slerp(idle.quaternion, this.idleWeight * curl);
      }
      if (dancing && dance) {
        bone.quaternion.copy(dance.quaternion);
        if (name === "hips") bone.position.copy(dance.position);
      }
      const pose = action?.bones.get(name);
      if (pose && actionWeight > 0) {
        bone.quaternion.slerp(pose.quaternion, actionWeight);
        if (name === "hips") bone.position.lerp(pose.position, actionWeight);
      }
      if (walk) {
        const upperGesture = actionWeight > 0 && name !== 'hips' && !/Leg|Foot|Toes/.test(name);
        const fit = this.fittedClothes ? (/Arm|Shoulder|Hand/.test(name) ? .22 : .52) : 1;
        const weight = this.weight * fit;
        bone.quaternion.slerp(walk.quaternion, weight * (upperGesture ? 1 - actionWeight : 1));
        if (name === "hips") bone.position.lerp(walk.position, weight);
      }
      bone.quaternion.normalize();
    }
    if (this.tailoredStance && !suppress && !dancing) {
      this.fittedIdle(now, (1 - this.weight) * this.idleWeight * (1 - actionWeight), animateIdle ? idleIntensity : 0);
    }
    // Match the character's own ankle/toe rest heights. This preserves contact
    // after retargeting to a different leg length; it doesn't flatten the knees.
    if ((this.weight > 0.01 || this.idleWeight > (this.tailoredStance ? 0.01 : 0.99)) && !suppress && !dancing) {
      let lowest = Infinity;
      this.vrm.humanoid.getNormalizedBoneNode("hips")?.updateWorldMatrix(true, true);
      for (const [name, height] of this.ground) {
        const bone = this.vrm.humanoid.getNormalizedBoneNode(name)!;
        lowest = Math.min(lowest, this.vrm.scene.worldToLocal(bone.getWorldPosition(this.point)).y - height);
      }
      const hips = this.vrm.humanoid.getNormalizedBoneNode("hips");
      if (hips && Number.isFinite(lowest)) hips.position.y -= lowest;
    }
  }

  private fittedIdle(now: number, weight: number, intensity: number) {
    // Plant both feet and animate the breath around the standing pose.
    const breath = Math.sin(now * 1.85) * intensity;
    const forward = this.vrm.meta.metaVersion === "0" ? -1 : 1;
    const tilt = (name: VRMHumanBoneName, x: number, y: number, z: number) => {
      const bone = this.vrm.humanoid.getNormalizedBoneNode(name);
      bone?.quaternion.multiply(this.idleRotation.setFromEuler(this.idleAngles.set(x * weight, y * weight, z * weight)));
    };
    tilt("spine", forward * breath * .025, 0, 0);
    tilt("chest", forward * breath * .036, 0, 0);
    tilt("neck", -forward * breath * .019, 0, 0);
    for (const [side, sign] of [["left", this.leftSide], ["right", -this.leftSide]] as const) {
      const relaxed = side === "left";
      const spread = .105;
      const knee = .085;
      tilt(`${side}UpperLeg`, -forward * knee * .55, sign * forward * .075, sign * spread);
      tilt(`${side}LowerLeg`, forward * knee, 0, 0);
      tilt(`${side}Foot`, -forward * knee * .45, sign * forward * .07, -sign * spread);
      tilt(`${side}UpperArm`, forward * ((relaxed ? -.07 : -.035) + breath * .027), 0, -sign * .04);
      tilt(`${side}LowerArm`, forward * ((relaxed ? -.13 : -.07) + breath * .02), 0, sign * -.03);
    }
  }
  dispose() { this.idle.dispose(); this.walk.dispose(); this.formal.dispose(); this.dance.dispose(); Object.values(this.gestures).forEach(g => g.dispose()); }
}
