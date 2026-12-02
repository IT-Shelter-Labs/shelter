import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils, type VRM } from "@pixiv/three-vrm";
import { VRMAnimationLoaderPlugin, VRMLookAtQuaternionProxy, createVRMAnimationClip } from "@pixiv/three-vrm-animation";
import { RigMotion } from "../src/avatar/motion";
import yuki from "../../personas/anime/appearance.vrm?url";
import manju from "../../personas/manju/appearance.vrm?url";
import gestures from "../public/animations/gestures.vrma?url";
import locomotion from "../public/animations/locomotion.vrma?url";

type Phase = "idle" | "listening" | "thinking" | "speaking" | "walking";
const links: Record<string, string> = { yuki, manju, imported: "/personal/avatar.vrm" };
const params = new URLSearchParams(location.search);
const choice = params.get("model") ?? "yuki";
const portrait = params.get("frame") === "portrait" && choice !== "manju";
const canvas = document.querySelector("canvas")!;
const host = window as Window & {
  shelterReady?: boolean;
  shelterFailed?: boolean;
  shelterPhase?: (phase: Phase) => void;
  shelterVisible?: (visible: boolean, motion: boolean) => void;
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
  VRMUtils.rotateVRM0(vrm);
  const actor = new THREE.Group();
  actor.add(vrm.scene);
  scene.add(actor);
  const rig = new RigMotion(vrm.humanoid);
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
  let action: THREE.AnimationAction | null = null;
  let phase: Phase = "idle";
  let yaw = 0;
  let drag: { id: number; x: number; travel: number } | null = null;
  let visible = true;
  let animate = true;
  let timer = 0;
  let last = 0;
  let request = 0;
  const face = vrm.expressionManager;

  const draw = (timestamp: number) => {
    const dt = last ? Math.min((timestamp - last) / 1000, .1) : 0;
    last = timestamp;
    const now = timestamp / 1000;
    if (!action?.isRunning()) rig.apply(animate ? now : 0, animate ? 0.7 : 0, phase, dt);
    else mixer.update(dt);
    actor.rotation.y = yaw + (phase === "walking" && animate ? 0.35 : 0);
    face?.setValue("blink", animate ? Math.max(0, 1 - Math.abs((now % 4.1) - 0.14) * 9) : 0);
    face?.setValue("aa", phase === "speaking" && animate ? 0.13 + Math.abs(Math.sin(now * 14)) * 0.24 : 0);
    vrm.update(dt);
    renderer.render(scene, camera);
  };
  const tick = (timestamp: number) => {
    request = 0;
    if (!visible || document.hidden) { last = 0; return; }
    draw(timestamp);
    if (animate) timer = window.setTimeout(schedule, phase === "idle" && !action?.isRunning() ? 95 : 40);
  };
  function schedule() {
    if (!request && visible && !document.hidden) request = requestAnimationFrame(tick);
  }
  const pause = () => {
    clearTimeout(timer);
    cancelAnimationFrame(request);
    request = 0;
    last = 0;
  };
  const selectClip = (matcher: RegExp, loop: boolean) => {
    const clip = [...clips.entries()].find(([name]) => matcher.test(name))?.[1];
    if (!clip || !animate) return;
    action?.stop();
    action = mixer.clipAction(clip).reset().setLoop(loop ? THREE.LoopRepeat : THREE.LoopOnce, loop ? Infinity : 1);
    action.play();
  };
  host.shelterPhase = (value) => {
    if (phase === value) return;
    phase = value;
    action?.stop();
    action = null;
    if (value === "walking") selectClip(/walk/, true);
    else if (value === "listening") selectClip(/wave|greet/, false);
    schedule();
  };
  host.shelterVisible = (value, motion) => {
    visible = value;
    animate = motion;
    if (!motion) action?.stop();
    pause();
    schedule();
  };
  const resize = () => {
    const width = Math.max(1, canvas.clientWidth);
    const height = Math.max(1, canvas.clientHeight);
    const ratio = Math.min(devicePixelRatio, 1.8, 680 / Math.max(width, height));
    renderer.setPixelRatio(ratio);
    renderer.setSize(width, height, false);
    const view = portrait ? size.y * .34 : Math.max(size.y * .57, size.x * .58 * height / width);
    camera.left = -view * width / height;
    camera.right = -camera.left;
    camera.top = view;
    camera.bottom = -view;
    camera.updateProjectionMatrix();
    schedule();
  };
  canvas.addEventListener("pointerdown", (event) => {
    canvas.setPointerCapture(event.pointerId);
    drag = { id: event.pointerId, x: event.clientX, travel: 0 };
  });
  canvas.addEventListener("pointermove", (event) => {
    if (drag?.id !== event.pointerId) return;
    const delta = event.clientX - drag.x;
    yaw += delta * .012;
    drag.travel += Math.abs(delta);
    drag.x = event.clientX;
    schedule();
  });
  canvas.addEventListener("pointerup", (event) => {
    if (drag?.id === event.pointerId && drag.travel < 5) { selectClip(/wave/, false); schedule(); }
  });
  canvas.addEventListener("lostpointercapture", () => { drag = null; });
  canvas.addEventListener("webglcontextlost", () => { pause(); host.shelterFailed = true; });
  document.addEventListener("visibilitychange", () => { pause(); schedule(); });
  new ResizeObserver(resize).observe(canvas);
  resize();
  host.shelterReady = true;
}

void createViewer().catch(() => { host.shelterFailed = true; });
