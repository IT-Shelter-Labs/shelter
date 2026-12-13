import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils, type VRM } from "@pixiv/three-vrm";
import { VRMAnimationLoaderPlugin, VRMLookAtQuaternionProxy, createVRMAnimationClip } from "@pixiv/three-vrm-animation";
import { RigMotion } from "../src/avatar/motion";
import { AvatarPhysics } from "../src/avatar/physics";
import { Articulation } from "../src/avatar/articulation";
import { HairMotion } from "../src/avatar/hairMotion";
import { GarmentMotion } from "../src/avatar/garment";
import { tailoredIdle } from "../src/avatar/locomotion";
import { repairFacialSkinning } from "../src/avatar/rigCompatibility";
import { OpenAniPlayback } from "../src/avatar/openaniPlayback";
import { openAniClip } from "../src/avatar/openani";
import yuki from "../../personas/anime/appearance.vrm?url";
import manju from "../../personas/manju/appearance.vrm?url";
import gestures from "../public/animations/gestures.vrma?url";
import locomotion from "../public/animations/locomotion.vrma?url";
const openAniAssets = import.meta.glob<string>("../public/animations/openani-*.vrma", {
  eager: true, import: "default", query: "?url",
});

type Phase = "idle" | "listening" | "thinking" | "speaking" | "walking";
const links: Record<string, string> = { yuki, manju, imported: "/personal/avatar.vrm" };
const params = new URLSearchParams(location.search);
const choice = params.get("model") ?? "yuki";
const portrait = params.get("frame") === "portrait" && choice !== "manju";
const movable = params.get("move") === "true";
const overlay = params.get("overlay") === "true";
const fps = params.get("fps") === "20" ? 20 : 30;
const physicsEnabled = params.get("physics") !== "false";
const canvas = document.querySelector("canvas")!;
const host = window as Window & {
  shelterReady?: boolean;
  shelterFailed?: boolean;
  shelterPhase?: (phase: Phase, facing?: number) => void;
  shelterVisible?: (visible: boolean, motion: boolean, economy?: boolean) => void;
  shelterWave?: (x?: number, y?: number) => void;
  shelterDisplace?: (x: number, y: number) => void;
  shelterHeart?: () => void;
  shelterMotion?: (id: string) => void;
};

async function createViewer() {
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "low-power" });
  renderer.setClearColor(0, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xfffaff, 0x879bb2, 2.1));
  const light = new THREE.DirectionalLight(0xfff4dd, 1.65);
  light.position.set(1, 2.4, 3);
  scene.add(light);
  const loader = new GLTFLoader();
  loader.register((parser) => new VRMLoaderPlugin(parser));
  const vrm = (await loader.loadAsync(links[choice] ?? yuki)).userData.vrm as VRM | undefined;
  if (!vrm) throw new Error("Missing VRM humanoid");
  VRMUtils.removeUnnecessaryVertices(vrm.scene);
  VRMUtils.combineSkeletons(vrm.scene);
  repairFacialSkinning(vrm);
  VRMUtils.rotateVRM0(vrm);
  const actor = new THREE.Group();
  actor.add(vrm.scene);
  scene.add(actor);
  const rig = new RigMotion(vrm.humanoid, undefined, tailoredIdle(vrm));
  const physics = new AvatarPhysics(vrm.humanoid);
  const mouth = new Articulation(vrm);
  const hair = new HairMotion(vrm);
  const garment = new GarmentMotion(vrm);
  rig.apply(0);
  vrm.update(0);
  const box = new THREE.Box3().setFromObject(vrm.scene);
  const size = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  if (!Number.isFinite(size.length()) || size.y <= 0.001) throw new Error("Invalid avatar size");
  vrm.scene.position.sub(center);
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 50);
  const focus = portrait ? size.y * .24 : 0;
  camera.position.set(0, focus + size.y * 0.03, Math.max(3, size.length() * 2));
  camera.lookAt(0, focus, 0);

  if (vrm.lookAt) {
    const proxy = new VRMLookAtQuaternionProxy(vrm.lookAt);
    proxy.name = "VRMLookAtQuaternionProxy";
    vrm.scene.add(proxy);
  }
  const mixer = new THREE.AnimationMixer(vrm.scene);
  const clips = new Map<string, THREE.AnimationClip>();
  const animationLoader = new GLTFLoader();
  animationLoader.register((parser) => new VRMAnimationLoaderPlugin(parser));
  void Promise.allSettled([gestures, locomotion].map(async (url) => {
    const gltf = await animationLoader.loadAsync(url);
    for (const [index, motion] of (gltf.userData.vrmAnimations ?? []).entries()) {
      const name = String(gltf.animations[index]?.name ?? "").toLowerCase();
      if (name) clips.set(name, createVRMAnimationClip(motion, vrm));
    }
  }));
  const generatedClips = new Map<string, Promise<import("@pixiv/three-vrm-animation").VRMAnimation>>();
  let action: THREE.AnimationAction | null = null;
  let generated: OpenAniPlayback | null = null;
  let motionVersion = 0;
  function stopGenerated() {
    motionVersion++;
    generated?.dispose();
    generated = null;
  }
  let phase: Phase = "idle";
  let yaw = 0;
  let facing = 0;
  let drag: { id: number; x: number; y: number; travel: number } | null = null;
  let shiftX = 0;
  let shiftY = 0;
  const placeActor = (interactive = false) => {
    const horizontalRadius = Math.max(size.x, size.z) * .54;
    const x = shiftX * Math.max(0, camera.right - horizontalRadius);
    const y = shiftY * Math.max(0, camera.top - size.y * .54);
    if (interactive && animate && physicsEnabled) physics.displace((x - actor.position.x) / size.y, (y - actor.position.y) / size.y);
    actor.position.x = x;
    actor.position.y = y;
  };
  let visible = true;
  let animate = true;
  let economy = false;
  let deadline = 0;
  let last = 0;
  let request = 0;
  const face = mouth.manager;
  const vowels = [0, 0, 0, 0, 0];

  const draw = (timestamp: number) => {
    const resumed = !last || timestamp - last > 500;
    const dt = resumed ? 1 / fps : Math.min((timestamp - last) / 1000, .1);
    last = timestamp;
    const now = timestamp / 1000;
    const moving = movable && (drag?.travel ?? 0) >= 5;
    const activeMotion = animate && (!(overlay || economy) || phase !== "idle" || action?.isRunning() || generated);
    physics.restoreHead();
    if (!action?.isRunning()) rig.apply(activeMotion ? now : 0, activeMotion ? 0.7 : 0, moving ? "walking" : phase, dt);
    else mixer.update(dt);
    if (generated && !generated.update(dt)) stopGenerated();
    physics.update(dt);
    actor.rotation.set(physics.pitch, yaw + (phase === "walking" && animate ? (overlay ? facing * .9 : .35) : 0),
      physics.roll, "YXZ");
    face?.setValue("blink", activeMotion ? Math.max(0, 1 - Math.abs((now % 4.1) - 0.14) * 9) : 0);
    vowels[0] = phase === "speaking" && animate ? .12 + Math.abs(Math.sin(now * 14)) * .32 : 0;
    vowels[2] = phase === "speaking" && animate ? Math.max(0, Math.sin(now * 8)) * .18 : 0;
    mouth.apply(vowels, dt);
    if (resumed) { actor.updateMatrixWorld(true); vrm.springBoneManager?.reset(); }
    vrm.update(dt);
    hair.update(dt, actor, 1, 1, physicsEnabled && animate, resumed);
    garment.update(dt, 1, 1, 1, physicsEnabled && animate, resumed);
    mouth.sync();
    renderer.render(scene, camera);
  };
  const tick = (timestamp: number) => {
    request = 0;
    if (!visible || document.hidden) { last = 0; return; }
    if (timestamp + 1 < deadline) { schedule(); return; }
    draw(timestamp);
    const idle = phase === "idle" && !action?.isRunning() && !generated && !physics.active && !drag;
    if (animate && (!(overlay || economy) || !idle || mouth.amount > .001)) {
      const interval = 1000 / fps;
      deadline = timestamp - deadline >= interval ? timestamp + interval : deadline + interval;
      schedule();
    } else { last = deadline = 0; }
  };
  function schedule() {
    if (!request && visible && !document.hidden) request = requestAnimationFrame(tick);
  }
  const pause = () => {
    cancelAnimationFrame(request);
    request = 0;
    last = deadline = 0;
  };
  const selectClip = (matcher: RegExp, loop: boolean) => {
    const clip = [...clips.entries()].find(([name]) => matcher.test(name))?.[1];
    if (!clip || !animate) return;
    stopGenerated();
    action?.stop();
    action = mixer.clipAction(clip).reset().setLoop(loop ? THREE.LoopRepeat : THREE.LoopOnce, loop ? Infinity : 1);
    action.play();
  };
  host.shelterPhase = (value, direction = 0) => {
    if (phase === value && facing === direction) return;
    facing = direction;
    if (phase === value) { schedule(); return; }
    phase = value;
    stopGenerated();
    action?.stop();
    action = null;
    if (value === "walking") selectClip(/walk/, true);
    else if (value === "listening") selectClip(/wave|greet/, false);
    schedule();
  };
  host.shelterWave = (x, y) => {
    if (!animate) return;
    if (!physicsEnabled || x === undefined || y === undefined ||
        !physics.tapHead(x, y, camera, canvas.clientWidth, canvas.clientHeight, size.y)) selectClip(/wave/, false);
    schedule();
  };
  host.shelterDisplace = (x, y) => {
    if (!animate || !visible || !physicsEnabled) return;
    // The overlay window is taller than the projected model by the camera's framing margin.
    const ratio = (camera.top - camera.bottom) / size.y;
    physics.displace(x * ratio, -y * ratio);
    schedule();
  };
  host.shelterMotion = (id) => {
    stopGenerated();
    const name = openAniClip(id);
    if (!name || !animate) return;
    const version = motionVersion;
    if (!generatedClips.has(name)) {
      const url = openAniAssets[`../public/animations/openani-${name}.vrma`];
      generatedClips.set(name, animationLoader.loadAsync(url).then(model => model.userData.vrmAnimations[0])
        .catch(error => { generatedClips.delete(name); throw error; }));
    }
    void generatedClips.get(name)!.then(clip => {
      if (motionVersion !== version || !visible || !animate) return;
      action?.stop();
      action = null;
      generated = new OpenAniPlayback(clip, vrm, name);
      schedule();
    }).catch(error => console.warn("OpenANI-1 motion failed", error));
  };
  host.shelterHeart = () => host.shelterMotion?.("heart");
  host.shelterVisible = (value, motion, savePower = false) => {
    economy = savePower;
    visible = value;
    animate = motion;
    if (!motion) { action?.stop(); stopGenerated(); }
    if (!value || !motion) physics.reset();
    pause();
    schedule();
  };
  const resize = () => {
    const width = Math.max(1, canvas.clientWidth);
    const height = Math.max(1, canvas.clientHeight);
    const ratio = Math.min(devicePixelRatio, overlay ? 1.6 : 1.8, (overlay ? 400 : 680) / Math.max(width, height));
    renderer.setDrawingBufferSize(width, height, ratio);
    const horizontal = movable ? Math.max(size.x, size.z) * .78 : size.x * .58;
    const view = portrait ? size.y * .34 : Math.max(size.y * (movable ? .78 : .57), horizontal * height / width);
    camera.left = -view * width / height;
    camera.right = -camera.left;
    camera.top = view;
    camera.bottom = -view;
    camera.updateProjectionMatrix();
    placeActor();
    schedule();
  };
  canvas.addEventListener("pointerdown", (event) => {
    canvas.setPointerCapture(event.pointerId);
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY, travel: 0 };
  });
  canvas.addEventListener("pointermove", (event) => {
    if (drag?.id !== event.pointerId) return;
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;
    if (movable) {
      const maxX = camera.right - Math.max(size.x, size.z) * .54;
      const maxY = camera.top - size.y * .54;
      if (maxX > 0) shiftX = THREE.MathUtils.clamp(shiftX + dx * (2 * camera.right / canvas.clientWidth) / maxX, -1, 1);
      if (maxY > 0) shiftY = THREE.MathUtils.clamp(shiftY - dy * (2 * camera.top / canvas.clientHeight) / maxY, -1, 1);
      placeActor(true);
    } else yaw += dx * .012;
    drag.travel += Math.hypot(dx, dy);
    drag.x = event.clientX;
    drag.y = event.clientY;
    schedule();
  });
  canvas.addEventListener("pointerup", (event) => {
    if (drag?.id === event.pointerId && drag.travel < 5) {
      const bounds = canvas.getBoundingClientRect();
      host.shelterWave?.((event.clientX - bounds.left) / bounds.width, (event.clientY - bounds.top) / bounds.height);
    }
  });
  canvas.addEventListener("lostpointercapture", () => { drag = null; schedule(); });
  canvas.addEventListener("webglcontextlost", () => { pause(); host.shelterFailed = true; });
  document.addEventListener("visibilitychange", () => { pause(); schedule(); });
  new ResizeObserver(resize).observe(canvas);
  resize();
  host.shelterReady = true;
}

void createViewer().catch(() => { host.shelterFailed = true; });
