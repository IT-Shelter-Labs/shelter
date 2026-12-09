import * as THREE from "three";
import type { VRMHumanoid } from "@pixiv/three-vrm";

type Spring = { settings: { stiffness: number; gravityPower: number; hitRadius: number } };

/** three-vrm applies these forces/radii in world units. The desktop renderer
 * uses pixels as world units, so they must follow the actor's uniform scale.
 * Keep immutable originals: repeatedly multiplying would make springs explode.
 */
export class SpringScale {
  private entries: { spring: Spring; stiffness: number; gravityPower: number; hitRadius: number }[];
  private scale = NaN;
  private gravity = 1;
  private stiffness = 1;
  constructor(springs: Iterable<Spring>) {
    this.entries = [...springs].map(spring => ({ spring, stiffness: spring.settings.stiffness,
      gravityPower: spring.settings.gravityPower, hitRadius: spring.settings.hitRadius }));
  }
  apply(scale: number, gravity = 1, stiffness = 1) {
    if (!Number.isFinite(scale) || scale <= 0) return;
    gravity = Number.isFinite(gravity) ? THREE.MathUtils.clamp(gravity, 0, 2) : 1;
    stiffness = Number.isFinite(stiffness) ? THREE.MathUtils.clamp(stiffness, 0, 2) : 1;
    if (Math.abs(scale - this.scale) < this.scale * .001 && gravity === this.gravity && stiffness === this.stiffness) return;
    this.scale = scale;
    this.gravity = gravity;
    this.stiffness = stiffness;
    for (const entry of this.entries) {
      entry.spring.settings.stiffness = entry.stiffness * scale * stiffness;
      entry.spring.settings.gravityPower = entry.gravityPower * scale * gravity;
      entry.spring.settings.hitRadius = entry.hitRadius * scale;
    }
  }
}

class HeadImpact {
  angle = new THREE.Vector2();
  private speed = new THREE.Vector2();

  strike(side: number) {
    this.speed.x = Math.min(16, this.speed.x + 5);
    this.speed.y = THREE.MathUtils.clamp(this.speed.y + side * 5 * .55, -8, 8);
  }

  update(dt: number) {
    const sin = Math.sin(18 * dt), cos = Math.cos(18 * dt), decay = Math.exp(-8.5 * dt);
    for (const axis of ["x", "y"] as const) {
      const angle = this.angle[axis];
      const amplitude = (this.speed[axis] + 8.5 * angle) / 18;
      const next = decay * (angle * cos + amplitude * sin);
      this.speed[axis] = 18 * decay * (amplitude * cos - angle * sin) - 8.5 * next;
      this.angle[axis] = next;
      if (Math.abs(next) < .0006 && Math.abs(this.speed[axis]) < .01) {
        this.angle[axis] = 0;
        this.speed[axis] = 0;
      }
    }
  }

  get active() { return this.angle.lengthSq() + this.speed.lengthSq() > 0; }
  reset() { this.angle.set(0, 0); this.speed.set(0, 0); }
}

/** Carrier inertia in fractions of the avatar's height. Authored VRM spring bones
 * follow the displaced rig and keep their original constraints and colliders. */
export class AvatarPhysics {
  private head: THREE.Object3D | null;
  private neck: THREE.Object3D | null;
  private impact = new HeadImpact();
  private headOffset = new THREE.Quaternion();
  private angles = new THREE.Euler();
  private center = new THREE.Vector3();
  private radiusPoint = new THREE.Vector3();
  private offset = new THREE.Vector2();
  private velocity = new THREE.Vector2();
  private travel = new THREE.Vector2();
  private pending = new THREE.Vector2();
  private carrierSpeed = 0;

  constructor(humanoid: Pick<VRMHumanoid, "getNormalizedBoneNode">) {
    this.head = humanoid.getNormalizedBoneNode("head");
    this.neck = humanoid.getNormalizedBoneNode("neck") ?? this.head;
  }

  displace(x: number, y: number) {
    if ((x === 0 && y === 0) || !Number.isFinite(x) || !Number.isFinite(y)) return;
    if (Math.hypot(x, y) > .35) { this.resetTravel(); return; }
    this.pending.add({ x, y }).clampLength(0, .35);
  }

  tapHead(x: number, y: number, camera: THREE.Camera, width: number, height: number, worldHeight: number) {
    if (!this.head || !this.neck || width <= 0 || height <= 0 || worldHeight <= 0) return false;
    this.head.getWorldPosition(this.center);
    this.center.y += worldHeight * .045;
    this.radiusPoint.copy(this.center);
    this.radiusPoint.y += worldHeight * .105;
    this.radiusPoint.project(camera);
    this.center.project(camera);
    const radius = Math.max(12, Math.abs(this.radiusPoint.y - this.center.y) * height / 2);
    const dx = (x - (this.center.x + 1) / 2) * width;
    const dy = (y - (1 - this.center.y) / 2) * height;
    if (!(Math.hypot(dx, dy) <= radius)) return false;
    this.impact.strike(dx / radius);
    return true;
  }

  // Remove the previous additive rotation before the base pose/mixer is evaluated.
  restoreHead() {
    if (this.neck && this.headOffset.w !== 1) this.neck.quaternion.multiply(this.headOffset.invert()).normalize();
    this.headOffset.identity();
  }

  update(dt: number) {
    if (!Number.isFinite(dt) || dt < 0 || dt > .15) { this.reset(); return; }
    if (dt === 0) return;
    if (!this.impact.active && !this.moving) return;
    if (this.impact.active) this.impact.update(dt);
    if (this.neck && this.impact.active) {
      this.headOffset.setFromEuler(this.angles.set(this.impact.angle.x, 0, this.impact.angle.y));
      this.neck.quaternion.multiply(this.headOffset).normalize();
    }
    if (!this.moving) return;

    // Semi-implicit integration with bounded steps, including on the mobile frame cap.
    const steps = Math.ceil(dt * 90);
    const h = dt / steps;
    const period = .64, omega = 2 * Math.PI / period, coupling = .62;
    const drive = this.pending.divideScalar(steps);
    for (let i = 0; i < steps; i++) {
      this.travel.lerp(drive, -Math.expm1(-h / .055));
      this.offset.addScaledVector(this.travel, -coupling);
      this.carrierSpeed = Math.max(this.carrierSpeed * Math.exp(-2 * h / period), coupling * drive.length() / h);
      const speed = Math.hypot(this.velocity.length(), omega * this.offset.length());
      const free = speed / Math.max(1e-8, speed + this.carrierSpeed);
      this.velocity.multiplyScalar(1 - 2 * 6 * free * free * h).addScaledVector(this.offset, -omega * omega * h);
      this.offset.addScaledVector(this.velocity, h).clampLength(0, .18);
      this.velocity.clampLength(0, .18 * omega);
    }
    this.pending.set(0, 0);
    if (!this.moving) this.resetTravel();
  }

  get pitch() { return this.offset.y * .55; }
  get roll() { return -this.offset.x; }
  get active() { return this.impact.active || this.moving; }
  private get moving() {
    return this.pending.lengthSq() > 0 || this.travel.lengthSq() > 1e-8 ||
      this.offset.lengthSq() > 1e-6 || this.velocity.lengthSq() > 1e-5;
  }

  reset() {
    this.restoreHead();
    this.impact.reset();
    this.resetTravel();
  }

  private resetTravel() {
    this.offset.set(0, 0);
    this.velocity.set(0, 0);
    this.travel.set(0, 0);
    this.pending.set(0, 0);
    this.carrierSpeed = 0;
  }
}
