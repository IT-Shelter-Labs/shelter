import { Float32BufferAttribute, Mesh, MathUtils, Euler, Quaternion } from "three";
import { VRMExpression, VRMExpressionManager, VRMExpressionMorphTargetBind, type VRM } from "@pixiv/three-vrm";
import { vowels } from "./lips";

const named = [
  /(?:^|\.)(?:あ|Mouth_AaTalk_Unagi|Fcl_MTH_A)$/i, /(?:^|\.)(?:い|Fcl_MTH_I)$/i,
  /(?:^|\.)(?:う|Fcl_MTH_U)$/i, /(?:^|\.)(?:え|Fcl_MTH_E)$/i, /(?:^|\.)(?:お|Fcl_MTH_O)$/i,
  /(?:^|\.)(?:まばたき|Fcl_EYE_Close)$/i,
];

/** Source VRMs may contain mouth shapes without mapping them to VRM expressions.
 * Bind those targets in memory, retaining the author's original file. */
export class Articulation {
  readonly manager: VRMExpressionManager;
  private readonly independent: boolean;
  private readonly targets;
  private readonly jaw;
  private readonly rest = new Quaternion();
  private readonly rotation = new Quaternion();
  private readonly euler = new Euler();
  private opening = 0;

  constructor(vrm: VRM) {
    this.independent = !vrm.expressionManager;
    this.manager = vrm.expressionManager ?? new VRMExpressionManager();
    const names = [...vowels, "blink"];
    const missing = names.map(name => !this.manager.getExpression(name)?.binds.length);
    vrm.scene.traverse(mesh => {
      if (!(mesh instanceof Mesh)) return;
      if (vrm.meta.metaVersion === "0" && vrm.meta.title === "Mita" && mesh.name === "Bodybaked_3" && missing[0]) {
        this.mitaLipShape(mesh);
      }
      const entries = Object.entries(mesh.morphTargetDictionary ?? {});
      names.forEach((name, i) => {
        if (!missing[i]) return;
        const found = entries.find(([morph]) => named[i].test(morph) || morph === name);
        if (!found) return;
        let expression = this.manager.getExpression(name);
        if (!expression) { expression = new VRMExpression(name); this.manager.registerExpression(expression); }
        expression.addBind(new VRMExpressionMorphTargetBind({ primitives: [mesh], index: found[1], weight: 1 }));
      });
    });
    this.targets = vowels.map(name => this.manager.getExpression(name)?.binds.length ? name : undefined);
    this.jaw = !this.targets.some(Boolean) && vrm.meta.metaVersion === "0" && vrm.meta.title === "Ryuko Mataoi"
      ? vrm.scene.getObjectByName("Head_jaw") : undefined;
    if (this.jaw) this.rest.copy(this.jaw.quaternion);
  }

  get forms() { return this.targets.filter(Boolean).length; }
  get supported() { return this.forms > 0 || !!this.jaw; }
  get amount() { return this.opening; }
  sync() { if (this.independent) this.manager.update(); }

  apply(weights: readonly number[], dt: number) {
    const fallback = this.targets.find(Boolean);
    const energy = Math.min(1, weights.reduce((sum, weight) => sum + weight, 0));
    const unbound = Math.min(1, weights.reduce((sum, weight, i) => sum + (this.targets[i] ? 0 : weight), 0));
    const blend = 1 - Math.exp(-dt * 26);
    this.opening += (energy - this.opening) * blend;
    for (const [i, name] of this.targets.entries()) {
      if (!name) continue;
      const value = this.manager.getValue(name) ?? 0;
      const want = Math.min(1, weights[i] + (name === fallback ? unbound : 0));
      this.manager.setValue(name, value + (want - value) * blend);
    }
    if (this.jaw) this.jaw.quaternion.copy(this.rest).multiply(this.rotation.setFromEuler(
      this.euler.set(-this.opening * .125, 0, (weights[3] - weights[1]) * .012)));
  }

  private mitaLipShape(mesh: Mesh) {
    if (mesh.morphTargetInfluences?.length) return;
    const points = mesh.geometry.attributes.position;
    if (!points) return;
    const offsets = new Float32Array(points.count * 3);
    for (let i = 0; i < points.count; i++) {
      const x = points.getX(i) - .00047;
      const y = points.getY(i) - 1.534;
      const z = points.getZ(i);
      if (z > -.106 || Math.abs(x) > .023 || Math.abs(y) > .023) continue;
      const falloff = (1 - MathUtils.smoothstep(Math.abs(x), .006, .023)) *
        (1 - MathUtils.smoothstep(Math.abs(y), .005, .023));
      const lower = 1 - MathUtils.smoothstep(y, -.0015, .0001);
      offsets[i * 3 + 1] = (.0015 - .015 * lower) * falloff;
    }
    mesh.geometry.morphTargetsRelative = true;
    const target = new Float32BufferAttribute(offsets, 3);
    target.name = "aa";
    mesh.geometry.morphAttributes.position = [target];
    mesh.updateMorphTargets();
  }
}
