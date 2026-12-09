import { Color, Mesh, type Material } from "three";
import type { VRM } from "@pixiv/three-vrm";

export type AvatarLook = {
  outfit?: string;
  hairstyle?: string;
  hair?: string;
  clothing?: string;
  stockings?: string;
  shapes?: Record<string, number>;
  light?: "model" | "soft" | "contrast";
  scene?: "transparent" | "studio" | "night" | "sunset";
  pose?: "natural" | "attentive" | "relaxed";
};

type SurfaceMaterial = Material & { color?: Color; shadeColorFactor?: Color };
type Tags = { role?: string; outfits?: string[]; hairstyles?: string[] };
type Shape = { mesh: Mesh; name: string; index: number; initial: number };
const ids = (value: unknown) => Array.isArray(value) ? value.filter(
  (id): id is string => typeof id === "string" && /^[\p{L}\p{N}_. -]{1,48}$/u.test(id)).slice(0, 64) : undefined;

/** GLTFLoader attaches material, mesh and node extras to userData. */
export class AvatarAppearance {
  private readonly surfaces: { mesh: Mesh; material: SurfaceMaterial; visible: boolean;
    color?: Color; shade?: Color; tags: Tags }[] = [];
  private readonly shapes: Shape[] = [];
  private readonly tint = new Color();

  constructor(vrm: VRM) {
    const ryuko = vrm.meta.metaVersion === "0" && vrm.meta.title === "Ryuko Mataoi";
    const mita = vrm.meta.metaVersion === "0" && vrm.meta.title === "Mita";
    const miyabi = vrm.meta.metaVersion === "0" && vrm.meta.title === "1" &&
      !!vrm.scene.getObjectByName("201joint_skirt_0_0");
    vrm.scene.traverse(mesh => {
      if (!(mesh instanceof Mesh) || Array.isArray(mesh.material)) return;
      const material: SurfaceMaterial = mesh.material;
      const layers = [material.userData.openanimates, mesh.parent?.userData.openanimates, mesh.userData.openanimates];
      const declared = Object.assign({}, ...layers.filter(value => value && typeof value === "object")) as Tags;
      const hair = /^(hair|hairback)_|^hair[. ]|(?:^|\.)kami(?:\d|_|$)/i.test(material.name) ||
        miyabi && material.name === "10._";
      const clothing = mita && material.name === "Cloth.001" ||
        miyabi && /^(?:26\.gaitou|27\.kisakisodeko|14\.sodeko|25\.__)$/.test(material.name);
      const stockings = miyabi && material.name === "23.momo";
      const tags = { role: declared.role ?? (hair ? "hair" : clothing ? "garment" : stockings ? "stockings" : undefined),
        outfits: ids(declared.outfits), hairstyles: ids(declared.hairstyles) };
      if (ryuko && material.shadeColorFactor) {
        material.shadeColorFactor.multiply(new Color(.66, .64, .72));
      }
      this.surfaces.push({ mesh, material, tags, visible: mesh.visible,
        color: material.color?.clone(), shade: material.shadeColorFactor?.clone() });
      const requested = ids(mesh.userData.openanimates?.bodyShapes ?? mesh.parent?.userData.openanimates?.bodyShapes);
      for (const [name, index] of Object.entries(mesh.morphTargetDictionary ?? {})) {
        if (requested?.includes(name) || /^[\p{L}\p{N}_. -]{1,48}$/u.test(name) &&
            /^(body|shape|waist|shoulder|proportion|height)\b/i.test(name)) {
          this.shapes.push({ mesh, name, index, initial: mesh.morphTargetInfluences?.[index] ?? 0 });
        }
      }
    });
  }

  get controls() {
    return {
      outfits: [...new Set(this.surfaces.flatMap(x => x.tags.outfits ?? []))],
      hairstyles: [...new Set(this.surfaces.flatMap(x => x.tags.hairstyles ?? []))],
      hair: this.surfaces.some(x => x.tags.role === "hair"),
      clothing: this.surfaces.some(x => x.tags.role === "skirt" || x.tags.role === "garment"),
      stockings: this.surfaces.some(x => x.tags.role === "stockings"),
      shapes: [...new Set(this.shapes.map(x => x.name))].slice(0, 32),
    };
  }

  apply(look?: AvatarLook) {
    const controls = this.controls;
    const outfit = controls.outfits.includes(look?.outfit ?? "") ? look!.outfit : controls.outfits[0];
    const hairstyle = controls.hairstyles.includes(look?.hairstyle ?? "") ? look!.hairstyle : controls.hairstyles[0];
    for (const {mesh, material, visible, tags, color, shade} of this.surfaces) {
      mesh.visible = visible && (!tags.outfits || outfit !== undefined && tags.outfits.includes(outfit)) &&
        (!tags.hairstyles || hairstyle !== undefined && tags.hairstyles.includes(hairstyle));
      const choice = tags.role === "hair" ? look?.hair : tags.role === "stockings" ? look?.stockings :
        tags.role === "garment" || tags.role === "skirt" ? look?.clothing : undefined;
      if (color) material.color?.copy(color);
      if (shade) material.shadeColorFactor?.copy(shade);
      if (choice && /^#[\da-f]{6}$/i.test(choice)) {
        this.tint.set(choice);
        material.color?.multiply(this.tint);
        material.shadeColorFactor?.multiply(this.tint);
      }
    }
    for (const { mesh, index, name, initial } of this.shapes) {
      if (mesh.morphTargetInfluences) mesh.morphTargetInfluences[index] = look?.shapes?.[name] ?? initial;
    }
  }
}
