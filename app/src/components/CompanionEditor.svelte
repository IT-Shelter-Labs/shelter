<script lang="ts">
  import { t as uiText } from "../lib/i18n.svelte";

  import { onMount } from 'svelte';
  import { invoke } from '@tauri-apps/api/core';
  import { open, save } from '../lib/fileDialogs';
  import type { Persona } from '../lib/api';
  import { toastError } from '../lib/store.svelte';
  import Setting from './Setting.svelte';
  import Toggle from './Toggle.svelte';
  import Range from './Range.svelte';
  import { openAniMotions } from '../avatar/openani';
  import type { AvatarAppearance, AvatarLook } from '../avatar/appearance';
  let { persona }: { persona: Persona } = $props();
  let frame = $state<HTMLIFrameElement>();
  let ready = $state(false), error = $state(''), compatibility = $state(''), runtime = $state('');
  let previewVersion = 0;
  const sections = [
    { id: 'motions', name: 'Движения' },
    { id: 'appearance', name: 'Внешность и сцена' },
    { id: 'behavior', name: 'Реакции и физика' },
    { id: 'accessories', name: 'Аксессуары' },
  ] as const;
  let section = $state<(typeof sections)[number]["id"]>('motions');
  let inView = $state(true);
  let generation = $state({gesture:"description", duration:3, style:18});
  let description = $state("");
  let animationName = $state("");
  let keyframes = $state("");
  let speech = $state("");
  let generating = $state(false);
  let generationStatus = $state("");
  let appearance = $state<AvatarAppearance["controls"]>();
  const outfits = $derived(appearance?.outfits ?? []);
  const hairStyles = $derived(appearance?.hairstyles ?? []);
  const sceneOptions = [
    {id:"transparent", label:"Как на рабочем столе"}, {id:"studio", label:"Студия"},
    {id:"night", label:"Ночное небо"}, {id:"sunset", label:"Закат"}
  ];
  const lightOptions = [{id:"model",label:"Исходный"},{id:"soft",label:"Мягкий"},{id:"contrast",label:"Контрастный"}];
  const poseOptions = [{id:"natural",label:"Обычная"},{id:"attentive",label:"Внимательная"},{id:"relaxed",label:"Расслабленная"}];
  const canGenerate = $derived(!generating && ready &&
    (generation.gesture !== "speech" || !!speech) &&
    (generation.gesture !== "description" || description.trim().length >= 3) &&
    (generation.gesture !== "keyframes" || !!keyframes.trim()));
  function updateLook(patch: Partial<AvatarLook>) {
    if (persona.avatar) persona.avatar.look = {...persona.avatar.look, ...patch};
  }
  function clearColor(key: 'hair'|'clothing'|'stockings') {
    if (persona.avatar?.look) delete persona.avatar.look[key];
  }
  const accessoryCache = new Map<string, Promise<ArrayBuffer>>();
  const motions = [{id:'wave',name:'Приветствие',seconds:'4,9 с'}, {id:'nod',name:'Согласие',seconds:'0,8 с'},
    {id:'bow',name:'Поклон',seconds:'3,7 с'}, {id:'dance',name:'Танец',seconds:'повтор'}];
  const send = (data: any) => frame?.contentWindow?.postMessage(data,location.origin);
  function showMotion(data: Record<string, unknown>) {
    if (!inView) frame?.scrollIntoView({block:"nearest"});
    send(data);
  }
  function showMouth() {
    showMotion({kind:"preview-mouth", duration:1.75, delay:0,
      frames:Array.from({length:44}, (_, i) => [.82 * Math.abs(Math.sin(i * .48)), 0, .13, 0, 0])});
  }
  async function model() {
    const version=++previewVersion;
    if (!ready || !persona.avatar?.model) return;
    try {
      const bytes = await invoke<ArrayBuffer>('avatar_model',{path:persona.avatar.model});
      if (version!==previewVersion) return;
      error=''; send({kind:'preview-model',bytes,options:JSON.parse(JSON.stringify({...persona.avatar,scale:1}))});
    } catch { error='Для предпросмотра нового файла сначала сохраните персонажа и откройте редактор снова.'; }
  }
  $effect(() => { if (ready && persona.avatar?.model) void model(); });
  let optionsVersion=0;
  async function previewOptions(options: any) {
    const version=++optionsVersion, accessoryBytes:Record<string,ArrayBuffer>={};
    const files = new Set((options.accessories ?? []).map((item: {file?: string}) => item.file));
    for (const file of accessoryCache.keys()) if (!files.has(file)) accessoryCache.delete(file);
    for(const item of options.accessories??[]) if(item.file) {
      const path = String(item.file);
      if (!accessoryCache.has(path)) accessoryCache.set(path, invoke<ArrayBuffer>('avatar_accessory',{path}));
      try { accessoryBytes[path] = await accessoryCache.get(path)!; }
      catch { accessoryCache.delete(path); error='Для предпросмотра нового аксессуара сначала сохраните персонажа.'; }
    }
    if(version===optionsVersion) send({kind:'preview-options',options,accessoryBytes});
  }
  $effect(() => { if (ready) void previewOptions(JSON.parse(JSON.stringify({...persona.avatar,scale:1}))); });
  $effect(() => { if (ready) send({kind:'preview-visibility',visible:inView}); });
  $effect(() => {
    if (!frame) return;
    const observer = new IntersectionObserver(([entry]) => { inView = entry.isIntersecting; });
    observer.observe(frame);
    return () => observer.disconnect();
  });
  onMount(() => {
    void invoke<{renderer:string}>('avatar_runtime').then(r=>runtime=r?.renderer??'').catch(()=>{});
    const receive = (e:MessageEvent) => {
      if (e.source!==frame?.contentWindow || e.origin!==location.origin) return;
      if(e.data?.kind==='preview-ready') ready=true;
      if(e.data?.kind==='preview-compat') compatibility=String(e.data.text??'');
      if(e.data?.kind==='preview-appearance') appearance=e.data.controls;
    };
    window.addEventListener('message',receive);
    return ()=>window.removeEventListener('message',receive);
  });
  async function accessory(builtin?: string) {
    if(!persona.avatar) return;
    try {
      const path = builtin ? null : await open({multiple:false,filters:[{name:'Аксессуар GLB',extensions:['glb']}]});
      if(!builtin && !path) return;
      persona.avatar.accessories ??= [];
      persona.avatar.accessories.push({id:`a-${Date.now()}`,name:builtin==='glasses'?'Очки':builtin==='headphones'?'Наушники':builtin==='halo'?'Нимб':'Свой аксессуар',
        bone:'head',builtin,file:path as string || undefined,position:[0,0,0],rotation:[0,0,0],scale:1,enabled:true});
    } catch(e) {toastError(e);}
  }

  async function pickSpeech() {
    try {
      const path = await open({multiple:false,filters:[{name:"WAV",extensions:["wav"]}]});
      if (typeof path === "string") speech = path;
    } catch (error) { toastError(error); }
  }

  async function generate(persist: boolean) {
    if (generating) return;
    generating = true;
    generationStatus = "";
    try {
      const output = persist ? await save({defaultPath:"openani-motion.vrma",filters:[{name:"VRM Animation",extensions:["vrma"]}]}) : "";
      if (persist && !output) return;
      const frames = generation.gesture === "keyframes" ? JSON.parse(keyframes) : undefined;
      generationStatus = "Генерирую движение…";
      const response = await invoke<{vrma:string}>("core_post", {
        path:"/api/avatar/generate", body:{...generation, speech, description, frames, output},
      });
      const bytes = Uint8Array.from(atob(response.vrma), character => character.charCodeAt(0));
      showMotion({kind:"preview-clip",bytes:bytes.buffer,loop:false});
      if (output) {
        persona.animations ??= [];
        const name = animationName.trim() || (generation.gesture === "description" ? description.trim() : "Своё движение");
        persona.animations.push({id:"openani-" + Date.now(), name:name.slice(0, 100), file:output,
          phrases:[`покажи движение ${persona.animations.length + 1}`], loop:false});
      }
      generationStatus = output ? "Движение записано в VRMA и добавлено в редактор." : "Движение готово.";
    } catch (error) {
      generationStatus = String(error);
    } finally { generating = false; }
  }
</script>

<div class="companion-editor">
  <h2>{uiText("Студия персонажа")}</h2>
  <iframe bind:this={frame} src="avatar.html?preview=1" title={uiText("Предпросмотр персонажа и движений")}></iframe>
  {#if error}<p role="status" class="muted small">{uiText(error)}</p>{/if}
  <div class="studio-nav" role="group" aria-label={uiText("Раздел студии")}>
    {#each sections as item}
      <button type="button" class="btn" aria-pressed={section === item.id} onclick={() => section = item.id}>{uiText(item.name)}</button>
    {/each}
  </div>
  {#if section === 'motions'}
  <div class="motion-grid">
    {#each motions as m}
      <button class="btn" onclick={()=>send({kind:'preview-motion',animation:m.id})}>{m.name} · {m.seconds}</button>
    {/each}
    <button class="btn" onclick={()=>send({kind:'preview-motion',animation:'stop'})}>{uiText("Остановить")}</button>
    <button class="btn" onclick={()=>send({kind:'preview-seat',surface:'window'})}>{uiText("Посадка на край")}</button>
    <button class="btn" onclick={()=>send({kind:'preview-seat',surface:'taskbar'})}>{uiText("Сидя на панели")}</button>
  </div>
  <details class="motion-generator">
    <summary>{uiText("Создать своё движение")}</summary>
    <Setting title={uiText("Основное движение")}>
      <select bind:value={generation.gesture} disabled={generating}>
        <option value="description">{uiText("По описанию")}</option>
        <option value="keyframes">{uiText("Из ключевых кадров")}</option>
        {#each openAniMotions as motion}<option value={motion.id}>{uiText(motion.name)}</option>{/each}
        <option value="speech">{uiText("Движение по речи")}</option>
      </select>
    </Setting>
    {#if generation.gesture === "description"}
      <Setting title={uiText("Описание движения")} hint={uiText("Свободное описание. Shelter использует модель для сложных задач. Простое сальто доступно локально.")} wide>
        <textarea bind:value={description} maxlength={500} rows={3} disabled={generating} placeholder={uiText("Например, сделай сальто назад")}></textarea>
      </Setting>
    {:else if generation.gesture === "keyframes"}
      <Setting title={uiText("Ключевые кадры")} hint={uiText("Массив JSON. time от 0 до 1, lift в метрах, rotations с углами X/Y/Z в градусах.")} wide>
        <textarea bind:value={keyframes} maxlength={18000} rows={4} disabled={generating}
          placeholder={'[{"time":0},{"time":0.5,"rotations":{"leftUpperArm":[0,0,20]}},{"time":1,"rotations":{"leftUpperArm":[0,0,-76]}}]'}></textarea>
      </Setting>
    {:else}
      <p class="muted small">{uiText("OpenANI-1 создаёт варианты жестов и движения по записи речи. При первом запуске скачает 118 МБ весов.")}</p>
    {/if}
    <Setting title={uiText("Длительность")}>
      <Range value={generation.duration} min={3} max={20} step={1} format={v => v + " с"} onchange={v => generation.duration=v} />
    </Setting>
    {#if generation.gesture !== "description" && generation.gesture !== "keyframes"}
      <Setting title={uiText("Манера движения")}>
      <Range value={generation.style} min={0} max={82} step={1} onchange={v => generation.style=v} />
    </Setting>
    <Setting title={uiText("Запись речи")} hint={uiText("Локальный WAV до 20 секунд")}>
      <button class="btn" disabled={generating} onclick={pickSpeech}>{uiText("Выбрать WAV")}</button>
      {#if speech}
        <span class="filename">{speech.split(/[\\/]/).at(-1)}</span>
        <button class="btn" disabled={generating} onclick={() => speech = ""}>{uiText("Убрать")}</button>
      {/if}
    </Setting>
    {/if}
    <Setting title={uiText("Название для сохранения")}>
      <input bind:value={animationName} maxlength={100} disabled={generating} />
    </Setting>
    <div class="motion-grid">
      <button class="btn" disabled={!canGenerate} onclick={() => generate(false)}>{uiText("Создать и показать")}</button>
      <button class="btn" disabled={!canGenerate || (persona.animations?.length ?? 0) >= 256} onclick={() => generate(true)}>{uiText("Создать и сохранить VRMA")}</button>
    </div>
    {#if generationStatus}<p role="status">{uiText(generationStatus)}</p>{/if}
  </details>
  <h3>OpenANI-1</h3>
  <div class="motion-grid">
    {#each openAniMotions as motion}
      <button class="btn" disabled={!ready} onclick={() => showMotion({kind:'preview-motion',animation:'openani-' + motion.id})}>{uiText(motion.name)}</button>
    {/each}
  </div>
  {#each persona.animations ?? [] as animation}
    <Setting title={animation.name} hint={uiText("Роль заменяет стандартный жест. Выберите «По своей фразе», чтобы оставить стандартные жесты")}>
      <select bind:value={animation.role}><option value="">{uiText("По своей фразе")}</option>{#each motions as m}<option value={m.id}>{m.name}</option>{/each}</select>
      <button class="btn" onclick={async()=>{try {const bytes=await invoke<ArrayBuffer>('avatar_animation',{path:animation.file});send({kind:'preview-clip',bytes,loop:animation.loop});}catch{toastError('Сначала сохраните импортированную анимацию');}}}>{uiText("Попробовать")}</button>
    </Setting>
  {/each}

  {:else if section === 'appearance'}
  <Setting title={uiText("Стойка")}>
    <select value={persona.avatar?.look?.pose ?? "natural"} onchange={e=>updateLook({pose:e.currentTarget.value as AvatarLook["pose"]})}>
      {#each poseOptions as item}<option value={item.id}>{uiText(item.label)}</option>{/each}
    </select>
  </Setting>
  <Setting title={uiText("Освещение")}>
    <select value={persona.avatar?.look?.light ?? "model"} onchange={e=>updateLook({light:e.currentTarget.value as AvatarLook["light"]})}>
      {#each lightOptions as item}<option value={item.id}>{uiText(item.label)}</option>{/each}
    </select>
  </Setting>
  <Setting title={uiText("Фон персонажа")}>
    <select value={persona.avatar?.look?.scene ?? "transparent"} onchange={e=>updateLook({scene:e.currentTarget.value as AvatarLook["scene"]})}>
      {#each sceneOptions as item}<option value={item.id}>{uiText(item.label)}</option>{/each}
    </select>
  </Setting>
  {#if outfits.length}
    <Setting title={uiText("Одежда")}>
      <select value={persona.avatar?.look?.outfit ?? outfits[0]} onchange={e=>updateLook({outfit:e.currentTarget.value})}>
        {#each outfits as item}<option>{item}</option>{/each}
      </select>
    </Setting>
  {:else}
    <p class="muted small">{uiText("Отдельные костюмы для этой модели можно добавить из VRM через «+ Облик» в редакторе персонажа.")}</p>
  {/if}
  {#if hairStyles.length}
    <Setting title={uiText("Причёска")}>
      <select value={persona.avatar?.look?.hairstyle ?? hairStyles[0]} onchange={e=>updateLook({hairstyle:e.currentTarget.value})}>
        {#each hairStyles as item}<option>{item}</option>{/each}
      </select>
    </Setting>
  {/if}
  {#each [{key:"hair",title:"Оттенок волос"},{key:"clothing",title:"Оттенок одежды"},{key:"stockings",title:"Оттенок колготок"}] as item}
    {@const key = item.key as 'hair'|'clothing'|'stockings'}
    {#if appearance?.[key]}
      <Setting title={uiText(item.title)}>
        <input aria-label={uiText(item.title)} type="color" value={persona.avatar?.look?.[key] ?? "#ffffff"} oninput={e=>updateLook({[key]:e.currentTarget.value})} />
        <button class="btn" onclick={()=>clearColor(key)}>{uiText("Сбросить")}</button>
      </Setting>
    {/if}
  {/each}
  {#each appearance?.shapes ?? [] as shape}
    <Setting title={shape}>
      <Range value={Math.round((persona.avatar?.look?.shapes?.[shape] ?? 0)*100)} min={0} max={100} step={1} format={v=>v + "%"}
        onchange={v=>updateLook({shapes:{...persona.avatar?.look?.shapes,[shape]:v/100}})} />
    </Setting>
  {/each}
  {:else if section === 'behavior'}
  <p class="dim small">{uiText(compatibility)}</p>
  <Setting title={uiText("Инерция и реакция на касание")} hint={uiText("Корпус наклоняется при перемещении, голова реагирует на нажатие.")}>
    <Toggle checked={persona.avatar?.physics ?? true} onchange={value => persona.avatar && (persona.avatar.physics = value)} />
  </Setting>
  <Setting title={uiText("Гравитация волос и ткани")} hint={uiText("Действует на пружинные кости, заданные в файле VRM.")}>
    <Range value={Math.round((persona.avatar?.spring_gravity ?? 1)*100)} min={0} max={200} step={5} format={v => v + "%"} onchange={v => persona.avatar && (persona.avatar.spring_gravity = v/100)} />
  </Setting>
  <Setting title={uiText("Жёсткость волос и ткани")}>
    <Range value={Math.round((persona.avatar?.spring_stiffness ?? 1)*100)} min={0} max={200} step={5} format={v => v + "%"} onchange={v => persona.avatar && (persona.avatar.spring_stiffness = v/100)} />
  </Setting>
  <Setting title={uiText("Артикуляция")} hint={uiText("Авто: фонетическая разметка подготовленных записей, для новой потоковой речи — анализ звука без задержки. Результат зависит от форм рта в модели")}>
    <select value={persona.avatar?.lips ?? 'auto'} onchange={e=>persona.avatar && (persona.avatar.lips=e.currentTarget.value as 'auto'|'audio'|'off')}>
      <option value="auto">{uiText("Автоматически")}</option><option value="audio">{uiText("Только по звуку")}</option><option value="off">{uiText("Выключена")}</option>
    </select>
    <button class="btn" disabled={!ready || persona.avatar?.lips === 'off'} onclick={showMouth}>{uiText("Проверить движения губ")}</button>
  </Setting>
  <Setting title={uiText("Синхронизация губ")} hint={uiText("Если губы опережают звук — увеличьте задержку. Учитывается также задержка звукового устройства")}>
    <Range value={Math.round((persona.avatar?.lip_delay??0)*1000)} min={-100} max={300} step={10} format={v=>`${v} мс`} onchange={v=>persona.avatar&&(persona.avatar.lip_delay=v/1000)} />
  </Setting>
  <Setting title={uiText("Реакции на задачи")} hint={uiText("Взгляд, выражение лица и мягкая поза во время слушания, размышления и ответа. Также показывает результат действия и отсчёт таймера. Жесты и ходьба имеют приоритет")}>
    <Toggle checked={persona.avatar?.reactions??true} onchange={v=>persona.avatar&&(persona.avatar.reactions=v)} />
  </Setting>
  <Setting title={uiText("Смотреть на курсор")} hint={uiText("Мягкое движение взгляда, когда персонаж стоит или сидит. Можно выключить для спокойного поведения")}>
    <Toggle checked={persona.avatar?.gaze??false} onchange={v=>persona.avatar&&(persona.avatar.gaze=v)} />
  </Setting>
  <p class="dim small">{uiText("Правый клик по персонажу открывает быстрое меню. В Windows Ctrl+Alt+M открывает его даже при включённых кликах насквозь. Посадка выполняется по команде, без самопроизвольных перемещений.")}</p>
  <button class="btn" onclick={()=>invoke('avatar_menu_open').catch(toastError)}>{uiText("Открыть меню персонажа на рабочем столе")}</button>
  {#if runtime && runtime!=='ready'}<p class="muted small">{uiText("Окно персонажа: ")}{uiText(runtime)}</p>{/if}

  {:else}
  <p class="dim small">{uiText("Отдельные предметы прикрепляются к кости. Они не меняют костюм модели. Посадку под волосы и лицо можно подстроить здесь.")}</p>
  <div class="motion-grid">
    <button class="btn" onclick={()=>accessory('glasses')}>{uiText("+ Очки")}</button><button class="btn" onclick={()=>accessory('headphones')}>{uiText("+ Наушники")}</button>
    <button class="btn" onclick={()=>accessory('halo')}>{uiText("+ Нимб")}</button><button class="btn" onclick={()=>accessory()}>{uiText("+ Файл .glb")}</button>
  </div>
  {#each persona.avatar?.accessories??[] as item,i (item.id)}
    <div class="accessory">
      <Setting title={item.name} hint={uiText("Выключение сохраняет настройки предмета")}>
        <Toggle checked={item.enabled??true} onchange={v=>item.enabled=v} /><button class="btn" onclick={()=>persona.avatar?.accessories?.splice(i,1)}>{uiText("Убрать")}</button>
      </Setting>
      <Setting title={uiText("Крепление")} hint={uiText("Предмет следует за выбранной костью во время всех движений")}>
        <select bind:value={item.bone}><option value="head">{uiText("Голова")}</option><option value="chest">{uiText("Грудь")}</option><option value="leftHand">{uiText("Левая кисть")}</option><option value="rightHand">{uiText("Правая кисть")}</option></select>
      </Setting>
      <Setting title={uiText("Смещение, см · X / Y / Z")} hint={uiText("Вправо / вверх / вперёд относительно кости")}>
        <div class="vectors">{#each item.position as value,n}<input aria-label={uiText(`Смещение ${n+1}`)} type="number" min={-100} max={100} step={.5} value={Math.round(value*1000)/10} oninput={e=>item.position[n]=Number(e.currentTarget.value)/100} />{/each}</div>
      </Setting>
      <Setting title={uiText("Поворот · X / Y / Z")} hint={uiText("Градусы вокруг трёх осей кости")}>
        <div class="vectors">{#each item.rotation as value,n}<input aria-label={uiText(`Поворот ${n+1}`)} type="number" min={-180} max={180} step={5} bind:value={item.rotation[n]} />{/each}</div>
      </Setting>
      <Setting title={uiText("Масштаб предмета")} hint={uiText("Отдельно от общего размера персонажа")}><Range value={item.scale} min={.05} max={3} step={.05} format={v=>`${v.toFixed(2)}×`} onchange={v=>item.scale=v} /></Setting>
      <Setting title={uiText("Автор / лицензия")} hint={uiText("Укажите источник и условия для импортированного файла")} wide><input bind:value={item.credit} /></Setting>
    </div>
  {/each}
  {/if}
</div>
<style>
  /* Hallmark · scope: app · redesign: polish · theme: Shelter */
  /* The 3D preview stays above the controls so its frame is visible when choosing a motion. */
  iframe {width:100%;height:clamp(240px, 42vh, 360px);display:block;border:1px solid var(--line-2);border-radius:16px;background:var(--bg);margin:12px 0;}
  .studio-nav, .motion-grid {display:flex;flex-wrap:wrap;gap:8px;margin:12px 0;}
  .studio-nav [aria-pressed="true"] {border-color:var(--accent);color:var(--accent);}
  .studio-nav button:focus-visible, .motion-grid button:focus-visible {outline:2px solid currentColor;outline-offset:3px;}
  .studio-nav button:active, .motion-grid button:active {transform:translateY(1px);}
  .motion-grid button:disabled {opacity:.55;}
  .motion-generator {border-top:1px solid var(--line-2);padding:12px 0;}
  .motion-generator summary {cursor:pointer;}
  .motion-generator summary:focus-visible {outline:2px solid currentColor;outline-offset:3px;}
  .filename {overflow-wrap:anywhere;min-width:0;}
  .small {font-size:12px;}
  .accessory {border:1px solid var(--line-2);border-radius:12px;padding:12px;margin-top:12px;}
  .vectors {display:flex;flex-wrap:wrap;gap:8px;} .vectors input {width:75px;min-width:0;}
</style>
