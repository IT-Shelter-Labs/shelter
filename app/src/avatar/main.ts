// Окно персонажа: VRM-модель вместо HUD-реактора.
// Ядро присылает состояния (слушаю/думаю/говорю) и громкость речи для губ.
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils, type VRM } from "@pixiv/three-vrm";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { Travel, destination, contains, presentation, MINI_WIDTH, MINI_HEIGHT, type ScreenRect, type Rect, type Point } from "./desktop";
import { VRMAnimationLoaderPlugin, createVRMAnimationClip, VRMLookAtQuaternionProxy, type VRMAnimation } from "@pixiv/three-vrm-animation";
import { RigMotion, type Gesture } from "./motion";
import { Locomotion, tailoredIdle, turnYaw } from "./locomotion";
import { AvatarPhysics, SpringScale } from "./physics";
import { OpenAniPlayback } from "./openaniPlayback";
import { openAniClip } from "./openani";
import { avatarSurface } from "./surface";
import { GarmentMotion } from "./garment";
import { repairFacialSkinning } from "./rigCompatibility";
import { Articulation } from "./articulation";
import { AvatarAppearance, type AvatarLook } from "./appearance";
import { BodyInteraction } from "./interaction";
import { CarryPose } from "./carry";
import { HairMotion } from "./hairMotion";
import { BodyHitArea, useDenseMeshBudget } from "./renderBudget";
import { validateGlb } from "./assets";
import { Lips, vowels } from "./lips";
import { Seating, seatPoint, type Surface } from "./seating";
import { Accessories, type Accessory } from "./accessories";
import { Controls } from "./controls";
import { StateLayer, type Mood } from "./state";
import { CaptionLayout } from "./captions";
import { language, saveLanguage } from '../lib/language';
import { translate } from '../lib/i18n';

type State = "show" | "listening" | "thinking" | "speaking" | "idle" | "hide" | "confirm" | "error";
const REST_AFTER = 45;          // секунд без дела — персонаж «отдыхает»: расслабленно осматривается
const ERROR_HOLD = 3;           // столько секунд держится огорчение после ошибки

const params = new URLSearchParams(location.search);
const PREVIEW = params.has("preview");
const TAURI = "__TAURI_INTERNALS__" in window && !PREVIEW;
if (PREVIEW) document.body.style.background = "radial-gradient(ellipse at 50% 80%, #17313b, #080f17)";
const canvas = document.getElementById("stage") as HTMLCanvasElement;
const backdrop = document.getElementById("avatar-backdrop")!;
const bubble = document.getElementById("say") as HTMLDivElement;
const errorBox = document.getElementById("err") as HTMLDivElement;
const captionBox = document.getElementById("captions")!;
const captions = new CaptionLayout(captionBox);

const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
renderer.setClearColor(0x000000, 0);
renderer.outputColorSpace = THREE.SRGBColorSpace;

const scene = new THREE.Scene();
const camera = new THREE.OrthographicCamera(0, innerWidth, innerHeight, 0, 0.1, 5000);
camera.position.z = 2000;
const renderCamera = camera.clone();
const actor = new THREE.Group();
scene.add(actor);
const gaze = new THREE.Object3D();
const gazeTarget = new THREE.Vector3();
const seatHip = new THREE.Vector3();
const carryHip = new THREE.Vector3();
scene.add(gaze);
const travel = new Travel({ x: innerWidth / 2, y: innerHeight - 16 });
let occupied: number[][] = [];
let corner = "bottom-right";
let home: Point | null = null;
let temporaryScreen: Rect | undefined;
let compact = false;
let screens: ScreenRect[] = [{ x: 0, y: 0, width: innerWidth, height: innerHeight }];
let placed = false;
let dragging = false;
let pointerId: number | null = null;
let pointerAction: "carry" | "head" | "arm" | "leg" | null = null;
let pressedAt: { x: number; y: number; time: number } | null = null;
let dragOffset: Point = { x: 0, y: 0 };
let avatarPersonaId = "";
let lastInteraction = -Infinity;
let hover = false;
let pointerPoint = {x:innerWidth/2,y:innerHeight/2};
let pendingPlace: any = null;
let moveId = "";
let turning = false;
let actorHeight = 350, actorWidth = 180;
// Освещение под MToon (аниме-шейдер VRM): светотень и «цвет тени» рисует сам
// материал, поэтому нужен один ключевой свет яркостью π (так считают физические
// единицы three.js) и совсем немного заполняющего. Сильный AmbientLight заливал
// модель ровным белым — кожа бледнела, одежда «светилась».
// Подобрано по снимкам моделей: 2.0 + 0.2 — кожа тёплая, белое не «горит», тени объёмные.
const LIGHT = { key: Number(params.get("key") ?? 2.2), fill: Number(params.get("fill") ?? 0.3) };
const fill = new THREE.HemisphereLight(0xfff6ee, 0xe0cfc4, LIGHT.fill);   // тёплый: кожа без серости
scene.add(fill);
const sun = new THREE.DirectionalLight(0xffffff, LIGHT.key);
sun.position.set(0.5, 1.4, 2.0);          // спереди-сверху-справа: мягкая тень под чёлкой и подбородком
scene.add(sun);

let vrm: VRM | null = null;
let modelPath = "";
let state: State = "idle";
let headY = 1.4;
let modelHeight = 1.6;
let waistY = 0.8;
let cropY = 0;
let modelWidth = 0.6;
let standingSpan = 0;
let wideUntil = 0;
let modelCenter = new THREE.Vector3(0, 0.8, 0);
const cameraTarget = new THREE.Vector3();
let rig: RigMotion | null = null;
let stateLayer: StateLayer | null = null;
let stateSince = performance.now() / 1000;
let locomotion: Locomotion | null = null;
let springScale: SpringScale | null = null;
let physicalMotion: AvatarPhysics | null = null;
let garmentMotion: GarmentMotion | null = null;
let articulation: Articulation | null = null;
let appearance: AvatarAppearance | null = null;
let interaction: BodyInteraction | null = null;
let carry: CarryPose | null = null;
let hairMotion: HairMotion | null = null;
let bodyHitArea: BodyHitArea | null = null;
let previousPosition: Point | null = null;
let seating: Seating | null = null;
let accessories: Accessories | null = null;
let accessoryItems: Accessory[] = [];
let previewAccessoryBytes: Record<string,ArrayBuffer> = {};
let surfacePolling = false;
let seatTargetX = 0;
const lips = new Lips();
let bundledMotions: Promise<VRMAnimation[]> | null = null;

function loadBundledMotions() {
  return bundledMotions ??= (async () => {
    const read = async (name: string) => {
      const response = await fetch(new URL(`./animations/${name}.vrma`, location.href));
      if (!response.ok) throw new Error("Не удалось загрузить встроенные движения.");
      const bytes = await response.arrayBuffer();
      validateGlb(bytes, "VRMC_vrm_animation");
      const loader = new GLTFLoader();
      loader.register(parser => new VRMAnimationLoaderPlugin(parser));
      return (await loader.parseAsync(bytes, "")).userData.vrmAnimations as VRMAnimation[];
    };
    return (await Promise.all([read("locomotion"), read("gestures"), read("seated")])).flat();
  })().catch(error => { bundledMotions = null; throw error; });
}
let mixer: THREE.AnimationMixer | null = null;
let generatedMotion: { playback: OpenAniPlayback; event: MotionRequest } | null = null;
function clearGeneratedMotion() {
  generatedMotion?.playback.dispose();
  generatedMotion = null;
}
const openAniCache = new Map<string, Promise<VRMAnimation>>();
let motionVersion = 0;
let loadVersion = 0;
let loading = false;
let options = { scale: !TAURI && params.get("scale") ? Number(params.get("scale")) : 1, motion: 1, walk: params.get("walk") === "formal" ? "formal" : "natural", fps: 30, subtitles: true, reactions: true, gaze: false, lips: "auto", lip_delay: 0, desktop_framing: params.get("framing") ?? "full", idle_motion: TAURI || params.get("idle_motion") !== "0", physics: true, spring_gravity: 1, spring_stiffness: 1 };
type MotionRequest = { preserve_seat?: boolean; animation: string; file?: string; loop?: boolean; bpm?: number; motion_id?: string };
let look: AvatarLook | undefined;

function applyLook(value?: AvatarLook) {
  look = value;
  appearance?.apply(look);
  backdrop.dataset.scene = look?.scene ?? "transparent";
  backdrop.hidden = !look?.scene || look.scene === "transparent";
  fill.intensity = look?.light === "soft" ? .53 : look?.light === "contrast" ? .19 : LIGHT.fill;
  sun.intensity = look?.light === "soft" ? 1.65 : look?.light === "contrast" ? 2.45 : LIGHT.key;
}
let pendingMotion: MotionRequest | null = null;
let visible = true;
let lastFrame = 0;
let nextFrame = 0;
let frameInterval = 0;
let firstDraw = Infinity;
let settleUntil = 0;
let drawVersion = 0;
let requestedFrame = 0;
let renderTimer = 0;

function scheduleFrame(delay = 0) {
  if (!visible || document.hidden || !vrm || requestedFrame) return;
  clearTimeout(renderTimer);
  if (delay > 0) renderTimer = window.setTimeout(() => scheduleFrame(), delay);
  else requestedFrame = requestAnimationFrame(tick);
}

function wake() {
  settleUntil = performance.now() + 1200;
  scheduleFrame();
}

// --------------------------------------------------------------- губы
// Ядро присылает формы рта для воспроизводимого PCM и задержку устройства.
const controls = new Controls({
  post: (path, body) => TAURI ? invoke("core_post", { path, body }) : Promise.resolve(),
  motion: id => { if (TAURI) void invoke("core_post", { path: "/api/avatar/motion", body: { animation: id } }).catch(e => controls.notice(String(e), false)); else void playMotion({animation:id}); },
  seat: kind => { if(TAURI) void invoke('core_post',{path:'/api/avatar/motion',body:{animation:kind==='stand'?'stand':'sit-'+kind}}).catch(e=>controls.notice(String(e),false)); else void requestSeat(kind); },
  home: () => { stand(); place({position:"home"}); },
  settings: () => { if (TAURI) void invoke("avatar_settings"); },
  menu: active => {
    if (TAURI) void invoke("avatar_menu_state", {active});
    if (active) reportInteraction(true);
  },
  dismiss: TAURI ? () => { void invoke("avatar_dismiss"); } : undefined,
});
if (PREVIEW) controls.badge.hidden = true;

function reportInteraction(force = false) {
  if (!TAURI || !visible || !avatarPersonaId) return;
  const now = performance.now();
  if (!force && now - lastInteraction < 2000) return;
  lastInteraction = now;
  void invoke("core_post", { path: "/api/avatar/interact", body: { persona_id: avatarPersonaId } }).catch(() => {});
}

function releasePointer() {
  const captured = pointerId;
  pointerId = null;
  pointerAction = null;
  pressedAt = null;
  dragging = false;
  interaction?.release();
  if (captured !== null && canvas.hasPointerCapture(captured)) canvas.releasePointerCapture(captured);
}

let nativeClip = false;
let pendingClip = false;
let lastClip = "";
let lastClipCheck = -Infinity;
function updateClip(timestamp?: number) {
  if (!nativeClip || !visible || pendingClip || performance.now() < firstDraw + 32) return;
  if (timestamp !== undefined) {
    if (timestamp - lastClipCheck < 50) return;
    lastClipCheck = timestamp;
  }
  const rects: number[][] = [];
  if (vrm) {
    const movingLimbs = generatedMotion !== null || mixer !== null || (carry?.weight ?? 0) > 0 ||
      interaction?.active || (rig?.gesture && rig.gesture !== "stop");
    const reach = Math.max(actorWidth * .6, actorHeight * (movingLimbs ? .78 : .36)) + 24;
    const top = innerHeight - actor.position.y - modelHeight * actor.scale.x;
    const bottom = cropY > .001 ? travel.point.y : innerHeight - actor.position.y + actorHeight * .2;
    rects.push([travel.point.x - reach, top - actorHeight * (movingLimbs ? .65 : .18) - 16,
      travel.point.x + reach, bottom + 16]);
  }
  for (const box of [captionBox, controls.root, backdrop]) {
    if (box.hidden) continue;
    const bounds = box.getBoundingClientRect();
    if (bounds.width && bounds.height) rects.push([bounds.left - 2, bounds.top - 2, bounds.right + 2, bounds.bottom + 2]);
  }
  // Let the model move within a padded region without invalidating the native window on every step.
  const rounded = rects.map((r, i) => r.map((v, index) => {
    const grid = i === 0 && vrm ? 48 : 1;
    return grid * (index < 2 ? Math.floor(v / grid) : Math.ceil(v / grid));
  }));
  const signature = JSON.stringify(rounded);
  if (signature === lastClip) return;
  pendingClip = true;
  void invoke("avatar_clip", { rects: rounded }).then(() => { lastClip = signature; })
    .catch(() => { lastClip = ""; }).finally(() => { pendingClip = false; });
}

function stand() {
  if (seating?.seated && TAURI) void invoke('core_post',{path:'/api/avatar/seated',body:{seated:false}}).catch(()=>{});
  seating?.stand(performance.now()/1000);
}
async function requestSeat(kind: string) {
  const now = performance.now()/1000;
  if (!seating) return;
  const requestedSeating=seating;
  if (kind === 'stand') { stand(); place({position:PREVIEW?'bottom':'bottom-right'}); return; }
  const data = TAURI ? await invoke<{surfaces:Surface[]}>('avatar_surfaces') : {surfaces:[{id:'preview',kind:kind==='taskbar'?'taskbar':'window',x:0,y:innerHeight*.62,width:innerWidth,height:100} as Surface]};
  if (requestedSeating!==seating) return;
  const candidates = data.surfaces.filter(r => r.kind === kind).map(surface => ({surface,point:seatPoint(surface,screens,actorHeight,travel.point.x)})).filter(x => x.point);
  candidates.sort((a,b) => Math.hypot(a.point!.x-travel.point.x,a.point!.y-travel.point.y)-Math.hypot(b.point!.x-travel.point.x,b.point!.y-travel.point.y));
  if (!candidates.length) { if(TAURI) void invoke('core_post',{path:'/api/avatar/seated',body:{seated:false}}); controls.notice('Нет свободного края с достаточным местом. Передвиньте или уменьшите окно.',false); return; }
  const {surface,point} = candidates[0];
  ++motionVersion; mixer?.stopAllAction(); mixer=null; clearGeneratedMotion(); rig?.start('stop',now);
  travel.drag(point!); seatTargetX=point!.x; seating.sit(surface,now);
  wake();
}

setInterval(async () => {
  if (!TAURI || !visible || !seating?.surface || surfacePolling) return;
  surfacePolling=true;
  try {
    const id=seating.surface.id;
    const {surfaces} = await invoke<{surfaces:Surface[]}>('avatar_surfaces');
    if (!seating?.surface || seating.surface.id!==id) return;
    const old = seating.surface;
    const surface=surfaces.find(r => r.id===old?.id);
    const point=surface ? seatPoint(surface,screens,actorHeight,seatTargetX+(surface.x-old!.x)) : null;
    if (!point) { stand(); place({position:'bottom-right'}); }
    else {
      seating.surface = surface!;
      seatTargetX = point.x;
      if (point.x !== travel.point.x || point.y !== travel.point.y) { travel.drag(point); wake(); }
    }
  } catch(e) { controls.notice(String(e),false); } finally { surfacePolling=false; }
}, 350);

// --------------------------------------------------------------- модель

function resize() {
  const w = window.innerWidth, h = window.innerHeight;
  camera.left = 0; camera.right = w; camera.top = h; camera.bottom = 0;
  camera.updateProjectionMatrix();
  camera.updateMatrixWorld();
  wake();
}
window.addEventListener("resize", resize);
document.addEventListener("visibilitychange", wake);
resize();

// Automatic moves are temporary. Keep the user's normal anchor separate from
// both the mini portrait and the alternate monitor, even across hide/show.
function arrange() {
  if (!vrm || !placed || !visible) return;
  const original = home ?? travel.point;
  const plan = presentation(screens, occupied, original);
  if (!plan && !home) return;
  releasePointer();
  hover = false;
  previousPosition = null;
  if (seating?.seated && !plan?.stay) stand();
  home = plan ? original : null;
  compact = !!plan?.compact;
  temporaryScreen = plan?.target;
  document.body.classList.toggle("mini", compact);
  backdrop.classList.toggle("mini", compact);
  backdrop.hidden = !compact && (!look?.scene || look.scene === "transparent");
  if (!compact) canvas.style.clipPath = "";
  frame();
  if (plan) {
    const r = plan.target;
    const fits = plan.stay && original.y - actorHeight >= r.y &&
      original.x - actorWidth / 2 >= r.x && original.x + actorWidth / 2 <= r.x + r.width;
    travel.drag(fits ? original : destination(r, corner, compact ? MINI_WIDTH : actorWidth,
      compact ? MINI_HEIGHT : actorHeight));
  } else {
    travel.drag(screens.some(r => contains(r, original)) ? original :
      destination(screens[0], "bottom-right", actorWidth, actorHeight));
  }
  frame();
  wake();
}

function frame(dt = 1) {
  const now = performance.now() / 1000;
  const wasMoving = travel.moving;
  travel.update(now);
  if (wasMoving && !travel.moving) saveAnchor();
  const cut = compact ? waistY : options.desktop_framing === "portrait" ? Math.max(waistY, headY - modelHeight * .15) : options.desktop_framing === "waist" ? waistY : 0;
  cropY = dt >= 1 ? cut : cropY + (cut - cropY) * (1 - Math.exp(-Math.max(0, dt) * 9));
  const visibleHeight = Math.max(modelHeight * .2, modelHeight - cropY);
  const normalScale = Math.min(350 / visibleHeight, 400 / modelWidth) * options.scale;
  const targetScale = compact ? (MINI_HEIGHT - 10) / visibleHeight : temporaryScreen
    ? Math.min(normalScale, Math.max(1, temporaryScreen.height - 48) / visibleHeight,
        Math.max(1, temporaryScreen.width - 48) / modelWidth)
    : normalScale;
  const factor = dt >= 1 ? targetScale : actor.scale.x + (targetScale - actor.scale.x) * (1 - Math.exp(-Math.max(0, dt) * 9));
  actorHeight = visibleHeight * factor; actorWidth = modelWidth * factor;
  actor.scale.setScalar(factor);
  springScale?.apply(factor, options.spring_gravity, options.spring_stiffness);
  actor.position.set(travel.point.x, innerHeight - travel.point.y - cropY * factor, 0);
  if (compact) {
    backdrop.style.cssText = `left:${travel.point.x - MINI_WIDTH/2}px;top:${travel.point.y - MINI_HEIGHT}px;width:${MINI_WIDTH}px;height:${MINI_HEIGHT}px`;
  } else if (!backdrop.hidden) {
    const width = Math.max(actorWidth, actorHeight * .65) + 32;
    backdrop.style.cssText = `left:${travel.point.x - width / 2}px;top:${travel.point.y - actorHeight - 22}px;width:${width}px;height:${actorHeight + 36}px`;
  }
  const yaw = locomotion?.yaw ?? 0;
  const eyeHeight = Math.max(actorHeight * .4, Math.min(actorHeight, (headY - cropY) * factor));
  gazeTarget.set(travel.point.x + Math.sin(yaw) * 1000, innerHeight - travel.point.y + eyeHeight, Math.cos(yaw) * 1000);
  // Взгляд по состоянию: думает — вверх и в сторону, огорчён — вниз, отдыхает — осматривается.
  if (stateLayer && options.reactions && !travel.moving &&
    (options.idle_motion || !["idle", "show", "hide"].includes(state))) {
    const look = stateLayer.gaze(performance.now() / 1000);
    gazeTarget.x += look.x * actorHeight;
    gazeTarget.y += look.y * actorHeight;
  }
  if (options.gaze && !travel.moving && !dragging) {
    gazeTarget.x = travel.point.x + Math.max(-actorHeight*.65, Math.min(actorHeight*.65,pointerPoint.x-travel.point.x));
    gazeTarget.y = innerHeight-travel.point.y+eyeHeight + Math.max(-actorHeight*.25,Math.min(actorHeight*.25,(travel.point.y-eyeHeight)-pointerPoint.y));
  }
  gaze.position.lerp(gazeTarget, dt >= 1 ? 1 : 1 - Math.exp(-Math.max(0, dt) * 9));
  captions.place(travel.point.x, travel.point.y-actorHeight, temporaryScreen);
  if (!TAURI) canvas.dataset.actor = JSON.stringify({ ...travel.point, scale: factor, yaw, speed: travel.speed });
}

function saveAnchor() {
  if (TAURI && !home) void invoke("avatar_anchor", travel.point).catch(() => {});
}

function place(event: any) {
  if (!vrm) { pendingPlace = event; return; }
  if (Array.isArray(event.screens) && event.screens.length) screens = event.screens;
  const rect = temporaryScreen ?? event.rect ?? screens.find(r => travel.point.x >= r.x && travel.point.x <= r.x + r.width && travel.point.y >= r.y && travel.point.y <= r.y + r.height) ?? screens[0];
  stand();
  mixer?.stopAllAction(); mixer = null;
  clearGeneratedMotion();
  ++motionVersion;
  rig?.start("stop", performance.now() / 1000);
  locomotion?.begin();
  turning = false;
  moveId = event.motion_id ?? "";
  // The measured stride scales with the character, including short/small rigs.
  const scale = actor.scale.x;
  travel.start(destination(rect, event.position ?? "center", compact ? MINI_WIDTH : actorWidth,
    compact ? MINI_HEIGHT : actorHeight), performance.now() / 1000,
    locomotion ? locomotion.stride * scale / (4 / 3) : 180);
  placed = true;
  wake();
}

/** Только для разработки (?portrait=<адрес>): портрет персонажа по пояс для
 *  карточки в настройках — тем же светом, что и на рабочем столе. */
async function renderPortrait(saveUrl: string) {
  if (!vrm) return;
  visible = false;                                   // главный цикл больше не рисует поверх
  actor.position.set(0, 0, 0); actor.scale.setScalar(1); actor.rotation.set(0, 0, 0);
  vrm.expressionManager?.setValue("blink", 0);
  vrm.update(0);
  actor.updateMatrixWorld(true);
  const head = vrm.humanoid.getNormalizedBoneNode("head")!.getWorldPosition(new THREE.Vector3());
  const cam = new THREE.PerspectiveCamera(24, innerWidth / innerHeight, 0.05, 50);
  const span = Math.max(0.5, modelHeight * 0.56);    // в кадре — голова (с ушками/причёской) и корпус до пояса
  const centerY = head.y - span * 0.17;
  cam.position.set(0, centerY + span * 0.05, span * 2.35);   // 24° по вертикали: span в кадре
  cam.lookAt(0, centerY, 0);
  renderer.setScissorTest(false);
  canvas.style.cssText = "";
  renderer.setPixelRatio(1);
  renderer.setSize(innerWidth, innerHeight, false);
  renderer.render(scene, cam);
  const png = canvas.toDataURL("image/png");          // сразу после render — буфер ещё цел
  await fetch(saveUrl, { method: "POST", body: png });
  canvas.dataset.portrait = "saved";
}

async function load(path: string) {
  if (!path || path === modelPath) return;
  releasePointer();
  modelPath = path;
  const version = ++loadVersion;
  loading = true;
  canvas.dataset.modelStatus = "loading";
  ++motionVersion;
  errorBox.textContent = "";
  try {
    const bytes = TAURI ? await invoke<ArrayBuffer>("avatar_model", { path })
                        : await (await fetch(path)).arrayBuffer();      // разработка в обычном браузере
    validateGlb(bytes, "VRMC_vrm");
    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));
    const gltf = await loader.parseAsync(bytes, "");
    const next = gltf.userData.vrm as VRM;
    if (!next?.humanoid) throw new Error("У модели нет гуманоидного скелета.");
    if (version !== loadVersion) { VRMUtils.deepDispose(next.scene); return; }
    VRMUtils.removeUnnecessaryVertices(gltf.scene);
    VRMUtils.combineSkeletons(gltf.scene);
    useDenseMeshBudget(next);
    repairFacialSkinning(next);
    VRMUtils.rotateVRM0(next);                    // старые VRM 0.x смотрят в другую сторону
    // Чёткие текстуры под углом (ткань, волосы): анизотропная фильтрация.
    const anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
    next.scene.traverse((o: any) => {
      o.frustumCulled = false;
      for (const material of [o.material].flat().filter(Boolean)) {
        for (const key of ["map", "shadeMultiplyTexture", "normalMap"]) {
          if (material[key]?.isTexture && material[key].anisotropy !== anisotropy) {
            material[key].anisotropy = anisotropy; material[key].needsUpdate = true;
          }
        }
      }
    });
    const motions = await loadBundledMotions();
    if (version !== loadVersion) { VRMUtils.deepDispose(next.scene); return; }
    mixer?.stopAllAction(); mixer = null; clearGeneratedMotion();
    accessories?.clear(); accessories=null; seating?.dispose(); seating=null;
    locomotion?.dispose(); locomotion = null;
    if (vrm) { actor.remove(vrm.scene); VRMUtils.deepDispose(vrm.scene); }
    vrm = next;
    articulation = new Articulation(vrm);
    const forward = vrm.meta.metaVersion === "0" ? -1 : 1;
    interaction = new BodyInteraction(vrm.humanoid, forward);
    carry = new CarryPose(vrm.humanoid, forward);
    bodyHitArea = new BodyHitArea(vrm);
    appearance = new AvatarAppearance(vrm);
    applyLook(look);
    physicalMotion = new AvatarPhysics(vrm.humanoid);
    previousPosition = null;
    springScale = new SpringScale(vrm.springBoneManager?.joints ?? []);
    actor.position.set(0, 0, 0);
    actor.scale.setScalar(1);
    actor.rotation.set(0, 0, 0);
    actor.add(vrm.scene);
    actor.updateMatrixWorld(true);
    hairMotion = new HairMotion(vrm);
    garmentMotion = new GarmentMotion(vrm);
    const fittedClothes = garmentMotion.supported || vrm.meta.metaVersion === "0" && vrm.meta.title === "Mita";
    const tailoredStance = tailoredIdle(vrm);
    rig = new RigMotion(vrm.humanoid, { wave: motions[4].duration, nod: motions[5].duration, bow: motions[6].duration },
      tailoredStance);
    stateLayer = new StateLayer(vrm.humanoid, tailoredStance);
    rig.apply(0);
    if (vrm.lookAt) {
      const proxy = new VRMLookAtQuaternionProxy(vrm.lookAt);
      proxy.name = "lookAtQuaternionProxy";
      vrm.scene.add(proxy);
    }
    vrm.update(0);
    const head = vrm.humanoid?.getNormalizedBoneNode("head");
    headY = head ? head.getWorldPosition(new THREE.Vector3()).y : 1.4;
    vrm.scene.updateWorldMatrix(true, true);
    const bounds = new THREE.Box3().setFromObject(vrm.scene);
    modelHeight = Math.max(0.3, bounds.max.y - bounds.min.y);
    headY = Math.max(.1, headY - bounds.min.y);
    modelWidth = Math.max(0.1, bounds.max.x - bounds.min.x);
    bounds.getCenter(modelCenter);
    const pivot = vrm.humanoid.getNormalizedBoneNode("hips")!.getWorldPosition(new THREE.Vector3());
    standingSpan = 2 * Math.max(bounds.max.x - pivot.x, pivot.x - bounds.min.x);
    waistY = Math.max(modelHeight * .25, Math.min(modelHeight * .76, pivot.y - bounds.min.y));
    vrm.scene.position.add(new THREE.Vector3(-pivot.x, -bounds.min.y, -pivot.z));
    locomotion = new Locomotion(vrm, motions.slice(0,7), { fittedClothes, tailoredStance });
    seating = new Seating(vrm, motions.slice(7));
    accessories = new Accessories(vrm, async path => TAURI ? invoke<ArrayBuffer>('avatar_accessory',{path}) : previewAccessoryBytes[path] ?? (await fetch(path)).arrayBuffer());
    void accessories.set(accessoryItems).then(wake).catch(e => controls.notice(String(e),false));
    frame();
    if (!placed) { travel.drag(destination(screens[0], PREVIEW || params.has("center") ? "bottom" : "bottom-right", actorWidth, actorHeight)); placed = true; frame(); }
    // Разработка: ?feet=<y> — ступни ниже окна, в кадре крупно голова и корпус (осмотр мимики и позы).
    if (!TAURI && params.get("feet")) { travel.drag({ x: innerWidth / 2, y: Number(params.get("feet")) }); frame(); }
    arrange();
    if (pendingPlace) { place(pendingPlace); pendingPlace = null; }
    actor.updateMatrixWorld(true);
    vrm.springBoneManager?.reset();
    loading = false;
    canvas.dataset.modelStatus = "ready";
    canvas.setAttribute('aria-label', '3D-персонаж загружен');
    if (TAURI) void invoke('avatar_report',{state:'ready'});
    if (!TAURI && params.get("portrait")) void renderPortrait(params.get("portrait")!);
    if (PREVIEW) parent.postMessage({kind:'preview-compat',text:
      `Кости пальцев: ${vrm.humanoid.getNormalizedBoneNode('rightIndexProximal')?'есть':'нет'}. Артикуляция: ${articulation.supported ? (articulation.forms > 1 ? `${articulation.forms}/5 форм рта` : 'приближённая') : 'модель без форм рта'}.`},location.origin);
    if (PREVIEW) parent.postMessage({kind:"preview-appearance", controls:appearance.controls},location.origin);
    if (!TAURI) {
      const previewGesture = params.get("motion");
      if (previewGesture && ["wave", "nod", "bow", "dance"].includes(previewGesture)) {
        rig.start(previewGesture as Gesture, performance.now() / 1000);
      }
      if (params.get("travel")) {
        const left = params.get("travel") === "left";
        travel.drag(destination(screens[0], left ? "bottom-right" : "bottom-left", actorWidth, actorHeight));
        place({ position: left ? "bottom-left" : "bottom-right" });
      }
    }
    if (pendingMotion) { const request = pendingMotion; pendingMotion = null; void playMotion(request); }
    wake();
  } catch (error) {
    if (version !== loadVersion) return;
    modelPath = "";
    loading = false;
    canvas.dataset.modelStatus = "error";
    canvas.setAttribute('aria-label','Не удалось загрузить персонажа: '+String(error));
    if (TAURI) void invoke('avatar_report',{state:String(error)});
    errorBox.textContent = "Модель персонажа не загрузилась: " + String(error);
  }
}

function finishMotion(event: MotionRequest) {
  if (TAURI && event.motion_id) void invoke("core_post", { path: "/api/avatar/finished", body: { motion_id: event.motion_id } }).catch(() => {});
}

async function playMotion(event: MotionRequest) {
  if (!vrm || !rig || loading || modelPath === "") { pendingMotion = event; return; }
  const version = ++motionVersion;
  wake();
  mixer?.stopAllAction(); mixer = null; clearGeneratedMotion();
  rig.start("stop", performance.now() / 1000);
  errorBox.textContent = "";
  const builtIn = !event.file ? openAniClip(event.animation) : undefined;
  if (!event.file && !builtIn) {
    const facing = turnYaw(event.animation);
    if (facing !== undefined && locomotion) {
      stand();
      if (travel.moving) { travel.drag(travel.point); saveAnchor(); }
      locomotion.facing = facing;
      moveId = event.motion_id ?? "";
      turning = true;
      return;
    }
    const gesture = event.animation as Gesture;
    if (gesture === "stop") {
      if(!event.preserve_seat) stand();
      travel.drag(travel.point); saveAnchor();
      if (turning && locomotion) locomotion.facing = locomotion.yaw;
      turning = false;
      if (moveId) { finishMotion({ animation: "stop", motion_id: moveId }); moveId = ""; }
    }
    if (gesture === "dance") stand();
    if (["wave", "nod", "bow", "dance", "stop"].includes(gesture)) rig.start(gesture, performance.now() / 1000, event.bpm);
    frame(0);
    return;
  }
  if(event.animation!=="wave" && event.animation!=="nod") stand();
  const target = vrm;
  try {
    const parse = async (bytes: ArrayBuffer) => {
      validateGlb(bytes, "VRMC_vrm_animation");
      const loader = new GLTFLoader();
      loader.register(parser => new VRMAnimationLoaderPlugin(parser));
      const gltf = await loader.parseAsync(bytes, "");
      const animation: VRMAnimation | undefined = gltf.userData.vrmAnimations?.[0];
      if (!animation || !Number.isFinite(animation.duration) || animation.duration <= 0 || animation.duration > 600)
        throw new Error("Анимация пуста или длиннее 10 минут.");
      return animation;
    };
    let animation;
    if (builtIn) {
      if (!openAniCache.has(builtIn)) openAniCache.set(builtIn,
        fetch(new URL(`./animations/openani-${builtIn}.vrma`, location.href)).then(response => {
          if (!response.ok) throw new Error("Не удалось загрузить движение OpenANI-1");
          return response.arrayBuffer();
        }).then(parse).catch(error => { openAniCache.delete(builtIn); throw error; }));
      animation = await openAniCache.get(builtIn)!;
    } else {
      animation = await parse(TAURI ? await invoke<ArrayBuffer>("avatar_animation", { path: event.file }) :
        await (await fetch(event.file!)).arrayBuffer());
    }
    if (version !== motionVersion || target !== vrm) return;
    wake();
    if (builtIn) {
      generatedMotion = { playback: new OpenAniPlayback(animation, target, builtIn), event };
      return;
    }
    mixer = new THREE.AnimationMixer(target.scene);
    const action = mixer.clipAction(createVRMAnimationClip(animation, target));
    action.setLoop(event.loop ? THREE.LoopRepeat : THREE.LoopOnce, event.loop ? Infinity : 1);
    action.clampWhenFinished = true;
    action.fadeIn(0.2).play();
    mixer.addEventListener("finished", () => {
      if (version === motionVersion) { mixer?.stopAllAction(); mixer = null; frame(0); finishMotion(event); }
    });
    frame(0);
  } catch (error) {
    if (version === motionVersion) {
      errorBox.textContent = "Анимация не загрузилась: " + String(error);
      finishMotion(event);
    }
  }
}

// --------------------------------------------------------------- жизнь

let nextBlink = 2, blinkPhase = -1;
let expression: Record<string, number> = {};

function setExpression(target: Record<string, number>, dt: number) {
  const names = ["happy", "relaxed", "surprised", "sad", "angry"];
  for (const name of names) {
    const current = expression[name] ?? 0;
    const want = target[name] ?? 0;
    expression[name] = current + (want - current) * Math.min(1, dt * 4);
    vrm?.expressionManager?.setValue(name, expression[name]);
  }
}

let surface: ReturnType<typeof avatarSurface> | undefined;
function drawAvatar(timestamp: number) {
  const margin = cropY > .001 ? 0 : actorHeight * (seating && seating.weight > .01 ? .9 : .25);
  // Keep headroom while hair, accessories and spring bones settle. Avoid
  // reallocating the framebuffer between consecutive pointer events.
  if (cropY > .001 || accessoryItems.length || Math.abs(actor.rotation.y) > .01 ||
      mixer || generatedMotion || rig?.gesture !== "stop" || interaction?.active || dragging ||
      carry?.weight || seating?.weight || travel.moving || turning || physicalMotion?.active) {
    wideUntil = timestamp + 900;
  }
  const region = avatarSurface(travel.point.x, travel.point.y, actorWidth, actorHeight, margin, devicePixelRatio,
    timestamp < wideUntil ? undefined : standingSpan * actor.scale.x);
  if (!surface || region.width !== surface.width || region.height !== surface.height || region.ratio !== surface.ratio) {
    renderer.setDrawingBufferSize(region.width, region.height, region.ratio);
    canvas.style.width = `${region.width}px`;
    canvas.style.height = `${region.height}px`;
  }
  if (!surface || region.left !== surface.left || region.top !== surface.top) {
    canvas.style.translate = `${region.left}px ${region.top}px`;
  }
  if (compact) {
    const side = (region.width - MINI_WIDTH) / 2;
    canvas.style.clipPath = `inset(${region.height - MINI_HEIGHT}px ${side}px 0 round 22px)`;
  }
  surface = region;
  const top = innerHeight - region.top;
  if (renderCamera.left !== region.left || renderCamera.right !== region.left + region.width ||
      renderCamera.top !== top || renderCamera.bottom !== top - region.height) {
    renderCamera.left = region.left;
    renderCamera.right = region.left + region.width;
    renderCamera.top = top;
    renderCamera.bottom = top - region.height;
    renderCamera.updateProjectionMatrix();
  }
  renderer.render(scene, renderCamera);
  if (!Number.isFinite(firstDraw)) firstDraw = performance.now();
  drawVersion++;
}

function tick(timestamp: number) {
  requestedFrame = 0;
  if (!visible || document.hidden || !vrm) return;
  const waiting = state === "idle" || state === "show" || state === "hide";
  const active = state === "speaking" || options.lips !== "off" && lips.hasPlayback(timestamp / 1000) ||
    Boolean(mixer || generatedMotion || physicalMotion?.active || interaction?.active ||
    travel.moving || turning || moveId || dragging || (carry?.weight ?? 0) > 0 || rig && rig.gesture !== "stop");
  if (active) settleUntil = timestamp + 1000;
  const animatedIdle = options.idle_motion && options.motion > 0;
  const fps = active || blinkPhase >= 0 ? options.fps : Math.min(options.fps, 30);
  const interval = 1000 / fps;
  if (frameInterval !== interval || timestamp - lastFrame > 500) nextFrame = timestamp;
  frameInterval = interval;
  if (timestamp + 1.5 < nextFrame) { scheduleFrame(); return; }
  nextFrame = Math.max(nextFrame + interval, timestamp + interval / 2);
  const resumed = timestamp - lastFrame > 500;
  const motionDelta = Math.min((timestamp - lastFrame) / 1000, 1);
  const dt = Math.min(motionDelta, 0.1);
  lastFrame = timestamp;
  const t = timestamp / 1000;
  const now = performance.now() / 1000;
  const em = articulation?.manager ?? vrm.expressionManager;

  // Моргание: раз в 2–5 с, 0.15 с.
  const canBlink = (active || animatedIdle) && !!em?.getExpression("blink")?.binds.length;
  if (canBlink && blinkPhase < 0 && t > nextBlink) blinkPhase = 0;
  if (blinkPhase >= 0) {
    blinkPhase += dt / 0.15;
    em?.setValue("blink", Math.sin(Math.min(1, blinkPhase) * Math.PI));
    if (blinkPhase >= 1) { blinkPhase = -1; nextBlink = t + 2 + Math.random() * 3; em?.setValue("blink", 0); }
  }

  frame(dt);
  if (!options.physics || options.motion <= 0 || (seating?.weight ?? 0) > .001) physicalMotion?.reset();
  else {
    physicalMotion?.restoreHead();
    if (previousPosition && !resumed) {
      const height = Math.max(1, modelHeight * actor.scale.x);
      physicalMotion?.displace((travel.point.x - previousPosition.x) / height, (previousPosition.y - travel.point.y) / height);
    }
  }
  previousPosition = travel.point;
  const naturalMotion = waiting && !animatedIdle ? 0 : options.motion;
  const carrying = dragging && options.physics && options.motion > 0;
  carry?.blend(carrying, dt);
  if (vrm.lookAt) {
    const tracking = options.gaze || options.reactions && (!waiting || animatedIdle);
    if (tracking) vrm.lookAt.target = gaze;
    else if (vrm.lookAt.target) {
      vrm.lookAt.target = null;
      vrm.lookAt.yaw = 0;
      vrm.lookAt.pitch = 0;
    }
  }
  rig?.apply(now, naturalMotion, state === "confirm" || state === "error" ? "listening" : state, dt);
  const weights = options.lips === "off" ? [0,0,0,0,0] : lips.sample(now);
  locomotion?.update(motionDelta, now, travel.moving, travel.speed, travel.travelled, travel.direction, actor.scale.x,
    rig?.gesture ?? "stop", mixer !== null || generatedMotion !== null, (now - (rig?.beatOrigin ?? 0)) * (rig?.bpm ?? 120) / 120,
    options.walk, now - (rig?.started ?? now), !waiting || animatedIdle, naturalMotion);
  actor.rotation.y = locomotion?.yaw ?? 0;
  if ((turning || moveId) && !travel.moving && locomotion?.readyToRest && locomotion.facingSettled) {
    turning = false;
    finishMotion({ animation: "stop", motion_id: moveId }); moveId = "";
  }
  mixer?.update(dt);
  if (generatedMotion && !generatedMotion.playback.update(dt)) {
    finishMotion(generatedMotion.event);
    clearGeneratedMotion();
  }
  seating?.update(now,dt,mixer || generatedMotion ? 'custom' : rig?.gesture ?? 'stop');
  if (seating && seating.weight > .001) {
    actor.updateMatrixWorld(true);
    const hip=vrm.humanoid.getNormalizedBoneNode('hips');
    if (hip) {
      const local=actor.worldToLocal(hip.getWorldPosition(seatHip));
      if (seating.kind === "window") actor.position.y -= local.y*actor.scale.y*seating.weight;
    }
  }
  // Слой состояния — после анимаций: жест, танец и шаг важнее, поза уступает им и возвращается сама.
  if (stateLayer) {
    if (state === "error" && now - stateSince > ERROR_HOLD && !(!TAURI && params.get("state"))) {
      state = "idle";
      stateSince = now;
      settleUntil = timestamp + 1000;
    }
    const mood: Mood = state === "idle" || state === "show" ? (now - stateSince > REST_AFTER ? "rest" : "idle")
      : state === "hide" ? "idle" : state;
    if (stateLayer.mood !== mood) settleUntil = Math.max(settleUntil, timestamp + 1000);
    stateLayer.set(mood, now);
    if (!TAURI && params.get("state")) stateLayer.snap();
    const busy = (rig?.gesture && rig.gesture !== "stop") || mixer !== null || generatedMotion !== null || (locomotion?.walkingWeight ?? 0) > 0.1 ? 1 : 0;
    const speech = Math.min(1, weights.reduce((a, b) => a + b, 0) * 1.6);
    stateLayer.apply(now, dt, speech, busy, options.reactions ? naturalMotion : 0);
  }
  if (!travel.moving && !mixer && !generatedMotion && rig?.gesture === "stop" && (seating?.weight ?? 0) < .01) {
    const chest = vrm.humanoid.getNormalizedBoneNode("chest");
    const head = vrm.humanoid.getNormalizedBoneNode("head");
    if (look?.pose === "attentive") { chest?.rotateX(.045); head?.rotateZ(.075); }
    if (look?.pose === "relaxed") { chest?.rotateZ(-.07); head?.rotateZ(.033); }
  }
  interaction?.apply(dt);
  controls.update(travel.point.x, travel.point.y-actorHeight-40,now,!PREVIEW && visible && options.reactions);

  // Эмоции по состоянию — из того же слоя, чтобы лицо, поза и взгляд совпадали.
  const face = options.reactions ? stateLayer?.face() ?? { relaxed: 0.25 } : {};
  const petting = interaction?.petting ?? 0;
  setExpression(options.reactions && controls.mood ? {[controls.mood]: .45} :
    options.reactions && petting > .005 ? { ...face, relaxed: .55 * petting, happy: .18 * petting } : face, dt);

  articulation?.apply(weights, dt);

  if (!TAURI) {
    canvas.dataset.mouth = JSON.stringify(vowels.map(v=>em?.getValue(v)??0));
    canvas.dataset.lipActivity = String(articulation?.amount ?? 0);
    canvas.dataset.seated=String(seating?.seated??false);
  }
  physicalMotion?.update(dt);
  const pitch = physicalMotion?.pitch ?? 0, roll = physicalMotion?.roll ?? 0;
  const carryWeight = carry?.weight ?? 0;
  actor.rotation.set(pitch, actor.rotation.y * (1 - carryWeight) + 1.03 * carryWeight, roll, "YXZ");
  if (carryWeight > 0) {
    carry?.apply(roll, pitch);
    const grip = carry?.grip(modelHeight, carryHip);
    if (grip) {
      actor.position.x += (travel.point.x - grip.x) * carryWeight;
      actor.position.y += (actor.position.y + (waistY - modelHeight * .068) * actor.scale.y - grip.y) * carryWeight;
    }
  }
  if (!TAURI && params.has("demo")) canvas.dataset.carry = String(carryWeight);
  if (resumed) { actor.updateMatrixWorld(true); vrm.springBoneManager?.reset(); }
  vrm.update(dt);
  hairMotion?.update(dt, actor, options.spring_gravity, options.spring_stiffness, options.physics, resumed);
  articulation?.sync();
  garmentMotion?.update(dt, actor.scale.x, options.spring_gravity, options.spring_stiffness, options.physics, resumed, carryWeight);
  if (!TAURI && params.has("inspect")) {
    canvas.dataset.gait = JSON.stringify(Object.fromEntries(["hips", "leftFoot", "rightFoot", "leftToes", "rightToes", "leftLowerLeg", "rightLowerLeg", "leftUpperArm", "rightUpperArm", "leftHand", "rightHand"].map(name => {
      const bone = vrm!.humanoid.getNormalizedBoneNode(name as any);
      return [name, bone ? { position: bone.getWorldPosition(new THREE.Vector3()).toArray(), rotation: bone.quaternion.toArray() } : null];
    })));
  }
  drawAvatar(timestamp);
  updateClip(timestamp);
  if (active || animatedIdle || blinkPhase >= 0 || timestamp < settleUntil) {
    scheduleFrame();
  } else {
    const stateDeadline = state === "error" && !(!TAURI && params.get("state")) ? stateSince + ERROR_HOLD :
      waiting && now < stateSince + REST_AFTER && options.reactions ? stateSince + REST_AFTER : Infinity;
    const next = Math.min(canBlink ? nextBlink : Infinity, stateDeadline);
    if (Number.isFinite(next)) scheduleFrame(Math.max(100, (next - now) * 1000));
  }
}

// --------------------------------------------------------------- события ядра

let bubbleTimer = 0;
function showText(text: string) {
  if (!options.subtitles) return;
  bubble.textContent = text.length > 220 ? text.slice(0, 217) + "…" : text;
  bubble.classList.add("on");
  clearTimeout(bubbleTimer);
  bubbleTimer = window.setTimeout(() => bubble.classList.remove("on"), Math.max(4000, text.length * 70));
}

function onEvent(e: any) {
  controls.event(e);
  if (e.kind === "mouth") lips.push({...e,delay:(Number(e.delay)||0)+(options.lip_delay||0)},performance.now()/1000);
  else if (e.kind === "avatar") {
    const nextOccupied = e.occupied ?? [];
    const nextCorner = e.corner ?? "bottom-right";
    const changed = !visible || JSON.stringify(occupied) !== JSON.stringify(nextOccupied) || corner !== nextCorner;
    occupied = nextOccupied;
    corner = nextCorner;
    visible = e.state !== "hide";
    if (typeof e.id === "string" && e.id !== avatarPersonaId) {
      releasePointer();
      avatarPersonaId = e.id;
      lastInteraction = -Infinity;
    }
    if (!visible) { lips.clear(); bubble.classList.remove("on"); }
    if (e.options) {
      options = { ...options, desktop_framing: "full", idle_motion: true, physics: true, spring_gravity: 1, spring_stiffness: 1, ...e.options };
      options.fps = [20, 24, 30, 60].includes(options.fps) ? options.fps : 30;
      options.scale = Number.isFinite(options.scale) ? Math.max(0.2, Math.min(4, options.scale)) : 1;
      options.motion = Number.isFinite(options.motion) ? Math.max(0, Math.min(1.5, options.motion)) : 1;
      applyLook(e.options.look);
      if (!options.subtitles) bubble.classList.remove("on");
    }
    if (["idle","listening","thinking","hide"].includes(e.state)) lips.clear();
    if (!visible) { controls.close(); controls.badge.hidden=true; releasePointer(); backdrop.hidden = true; }
    else if (compact || look?.scene && look.scene !== "transparent") backdrop.hidden = false;
    if (changed && !loading) arrange();
    if (e.state && e.state !== "show" && e.state !== "hide" && e.state !== state) { state = e.state; stateSince = performance.now() / 1000; }
    if (Array.isArray(e.options?.accessories)) { accessoryItems=e.options.accessories; void accessories?.set(accessoryItems).then(wake).catch(err=>controls.notice(String(err),false)); }
    if (e.model) load(e.model);
  } else if (e.kind === "reply" && e.text) showText(e.text);
  else if (e.kind === "avatar_seat") void requestSeat(e.surface).catch(err=>controls.notice(String(err),false));
  else if (e.kind === "avatar_place") place(e);
  else if (e.kind === "avatar_motion") void playMotion(e);
  else if (e.kind === "avatar_beat") rig?.sync(performance.now() / 1000, e.bpm, e.age);
  else if (e.kind === "avatar_notice") {
    errorBox.textContent = translate(String(e.text ?? ""),language());
    if (e.motion_id) finishMotion({ animation: "stop", motion_id: e.motion_id });
  }
  else if (e.kind === "persona" && e.persona?.avatar?.model) load(e.persona.avatar.model);
  if (["mouth", "avatar", "reply", "avatar_beat", "avatar_notice", "tool_start", "tool_result", "run", "error", "timers"].includes(e.kind)) wake();
}

if (TAURI || PREVIEW || params.has("demo")) {
  canvas.addEventListener("pointerdown", event => {
    if (event.button !== 0 || !visible || !vrm || pointerId !== null ||
        !bodyHitArea?.hit(event.clientX, innerHeight - event.clientY, modelHeight * actor.scale.x)) return;
    const height = modelHeight * actor.scale.y;
    const y = innerHeight - event.clientY;
    const grip = carry?.grip(modelHeight, carryHip);
    const gripY = grip && Math.max(grip.y, innerHeight - travel.point.y + (cropY > .001 ? actorHeight * .10 : 0));
    const central = grip && gripY !== undefined &&
      Math.abs(event.clientX - grip.x) < Math.max(9, height * .084) && Math.abs(y - gripY) < Math.max(8, height * .053);
    pointerAction = central ? "carry" : options.physics && options.motion > 0
      ? interaction?.grab(event.clientX, y, height, actor.rotation.y) ?? null : null;
    if (!pointerAction) return;
    pointerId = event.pointerId;
    canvas.setPointerCapture(event.pointerId);
    pressedAt = { x: event.clientX, y: event.clientY, time: event.timeStamp };
    dragOffset = { x: travel.point.x - event.clientX, y: travel.point.y - event.clientY };
    reportInteraction(true);
    wake();
  });
  canvas.addEventListener("pointermove", event => {
    if (event.pointerId !== pointerId) return;
    if (pressedAt && Math.hypot(event.clientX - pressedAt.x, event.clientY - pressedAt.y) > 5) {
      pressedAt = null;
      if (pointerAction === "carry") {
        stand();
        dragging = true;
        if (options.physics && options.motion > 0) {
          dragOffset = { x: 0, y: Math.max((waistY - modelHeight * .068 - cropY) * actor.scale.y, actorHeight * .10) };
        }
      }
    }
    if (dragging) {
      travel.drag({ x: Math.max(24, Math.min(innerWidth - 24, event.clientX + dragOffset.x)),
        y: Math.max(48, Math.min(innerHeight - 8, event.clientY + dragOffset.y)) });
    } else if (pointerAction !== "carry") interaction?.move(event.clientX, innerHeight - event.clientY);
    reportInteraction();
    wake();
  });
  const release = (event: PointerEvent) => {
    if (event.pointerId !== pointerId) return;
    if (pointerAction === "head" && event.type === "pointerup" && pressedAt && event.timeStamp - pressedAt.time <= 250 &&
      Math.hypot(event.clientX - pressedAt.x, event.clientY - pressedAt.y) <= 5 && options.physics && options.motion > 0) {
      physicalMotion?.tapHead(event.clientX / innerWidth, event.clientY / innerHeight, camera,
        innerWidth, innerHeight, modelHeight * actor.scale.x);
    }
    if (dragging) {
      if (temporaryScreen && !contains(temporaryScreen, travel.point)) arrange();
      saveAnchor();
    }
    releasePointer();
    reportInteraction(true);
    wake();
  };
  if (TAURI) canvas.addEventListener("contextmenu", event => { event.preventDefault(); if (hover) controls.show(event.clientX,event.clientY); });
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);
  canvas.addEventListener("lostpointercapture", release);
}

if (TAURI) {
  void (async () => {
    const settings=await invoke<any>('settings_get').catch(()=>({}));
    saveLanguage(settings.user?.ui?.language ?? settings.defaults?.ui?.language ?? language());
    await listen<string>('ui:language',({payload})=>saveLanguage(payload));
    const layout = await invoke<{ screens: Rect[]; anchor: Point | null; nativeClip?: boolean }>("avatar_layout");
    nativeClip = !!layout.nativeClip;
    if (layout.screens.length) screens = layout.screens;
    if (layout.anchor) { travel.drag(layout.anchor); placed = true; }
    await listen("avatar:menu", () => { controls.show(travel.point.x,travel.point.y-actorHeight); updateClip(); });
    await listen<any>("core:event", ({ payload }) => onEvent(payload));
    const timers=await invoke<any>("core_get",{path:"/api/avatar/timers"}).catch(()=>({items:[]}));
    controls.event({kind:"timers",items:timers.items});
    const current = await invoke<any>("avatar_snapshot");
    onEvent({ ...current, kind: "avatar" });
    if (!current.model && params.get("model")) void load(params.get("model")!);
    if (current.placement) place(current.placement);
  })().catch(error => { errorBox.textContent = String(error); });
  // WebView may throttle animation frames while the initial native region is empty.
  setInterval(updateClip, 250);
  setInterval(() => { if (pointerId !== null || controls.open) reportInteraction(); }, 1000);
  setInterval(() => {
    if (!visible || document.hidden) return;
    controls.update(travel.point.x, travel.point.y-actorHeight-40, performance.now()/1000, options.reactions);
    captions.place(travel.point.x, travel.point.y-actorHeight, temporaryScreen);
  }, 1000);
  // Отключили монитор или поменяли разрешение — персонаж не остаётся за пределами экрана.
  setInterval(async () => {
    if (!visible || dragging) return;
    try {
      const layout = await invoke<{ screens: Rect[] }>("avatar_layout");
      if (!layout.screens.length || JSON.stringify(layout.screens) === JSON.stringify(screens)) return;
      screens = layout.screens;
      if (occupied.length || home) arrange();
      const inside = screens.some(r => travel.point.x >= r.x && travel.point.x <= r.x + r.width && travel.point.y >= r.y && travel.point.y <= r.y + r.height);
      if (!inside) { stand(); travel.drag(destination(screens[0], "bottom-right", actorWidth, actorHeight)); saveAnchor(); wake(); }
    } catch { /* окно ещё не готово */ }
  }, 4000);
  let rayFrame = -1;
  let rayLoad = -1;
  let rayTime = -Infinity;
  let polling = false;
  setInterval(async () => {
    if (polling || !visible) return;
    polling = true;
    try {
      const point = await invoke<Point>("avatar_pointer", { interactive: pointerId !== null || hover || controls.open });
      const moved = point.x !== pointerPoint.x || point.y !== pointerPoint.y;
      pointerPoint=point;
      const now = performance.now();
      if (pointerId === null && vrm && (moved || rayLoad !== loadVersion ||
          (travel.moving || turning || mixer || generatedMotion) && rayFrame !== drawVersion && now - rayTime > 240)) {
        rayFrame = drawVersion;
        rayLoad = loadVersion;
        rayTime = now;
        const near = Math.abs(point.x - travel.point.x) < Math.max(actorWidth, actorHeight) &&
                     Math.abs(point.y - (travel.point.y - actorHeight / 2)) < actorHeight;
        const inCard = !compact || (Math.abs(point.x - travel.point.x) <= MINI_WIDTH / 2 &&
          point.y >= travel.point.y - MINI_HEIGHT && point.y <= travel.point.y);
        hover = inCard && near && !!bodyHitArea?.hit(point.x, innerHeight - point.y, modelHeight * actor.scale.x);
      }
      if (moved && options.gaze && !dragging) wake();
    } catch { hover = false; } finally { polling = false; }
  }, 80);
} else if (PREVIEW) {
  window.addEventListener('message', async event => {
    if (event.source!==parent || event.origin!==location.origin) return;
    if (event.data?.kind==='preview-model' && event.data.bytes instanceof ArrayBuffer) {
      const url=URL.createObjectURL(new Blob([event.data.bytes]));
      try { options={...options,...event.data.options}; applyLook(event.data.options?.look); await load(url); wake(); } finally { URL.revokeObjectURL(url); }
    } else if (event.data?.kind==='preview-clip' && event.data.bytes instanceof ArrayBuffer) {
      const url=URL.createObjectURL(new Blob([event.data.bytes]));
      try { await playMotion({animation:'custom',file:url,loop:event.data.loop}); } finally { URL.revokeObjectURL(url); }
    } else if (event.data?.kind==='preview-visibility') { visible = event.data.visible === true; wake(); }
    else if (event.data?.kind==='preview-motion') onEvent({...event.data,kind:'avatar_motion'});
    else if (event.data?.kind==='preview-seat') void requestSeat(event.data.surface);
    else if (event.data?.kind==='preview-mouth') onEvent({...event.data,kind:'mouth'});
    else if (event.data?.kind==='preview-options') { previewAccessoryBytes=event.data.accessoryBytes??{}; options={...options,...event.data.options}; applyLook(event.data.options?.look); accessoryItems=event.data.options.accessories??[]; void accessories?.set(accessoryItems).then(wake); wake(); }
  });
  parent.postMessage({kind:'preview-ready'},location.origin);
} else if (params.get("demo")) {
  // Без приложения: показать, как персонаж слушает, думает и говорит.
  // Только для разработки в браузере: доступ к модели для численной проверки позы.
  (window as any).__avatar = { vrm: () => vrm, layer: () => stateLayer, hair: () => hairMotion?.count,
    grip: () => carry?.grip(modelHeight, new THREE.Vector3()), THREE, renderCamera };
  const holdParam = params.get("state");
  const hold = (holdParam === "rest" ? "idle" : holdParam) as State | null;
  if (hold) setTimeout(() => {
    onEvent({ kind: "avatar", state: hold });
    if (holdParam === "rest") stateSince -= REST_AFTER + 1;           // сразу «давно без дела»
    if (hold === "error") setInterval(() => onEvent({ kind: "avatar", state: hold }), 2500);     // «ошибка» сама проходит — повторить для осмотра
    if (hold === "speaking") setInterval(sampleSpeech, 1800);
    if (params.has('captions')) {
      const sample=()=>{
        onEvent({kind:'reply',text:'Хорошо! Я выполнила действие и продолжаю слушать вашу следующую просьбу.'});
        onEvent({kind:'tool_result',ok:true,outcome:'done'});
      };
      sample(); setInterval(sample,5000);
    }
  }, 300);
  const states: State[] = ["listening", "thinking", "speaking", "confirm", "error", "idle"];
  const sampleSpeech = () => onEvent({ kind: "mouth", duration: 1.65, delay: 0,
    frames: Array.from({ length: 40 }, (_, k) => [.8 * Math.abs(Math.sin(k * .45)), 0, .13, 0, 0]) });
  let i = 0;
  if (!hold) setInterval(() => {
    const next = states[i++ % states.length];
    onEvent({ kind: "avatar", state: next });
    if (next === "speaking") {
      sampleSpeech();
      onEvent({ kind: "reply", text: "Хорошо, хозяин! Таймер на пятнадцать минут поставлен." });
    }
  }, 2000);
}

if (!TAURI && !PREVIEW) void load(params.get("model") ?? "");
