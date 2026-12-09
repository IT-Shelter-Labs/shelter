# Character studio

## Built-in gestures

On desktop, open **Character → Edit → Character studio → Motions**. Try the three heart variants, four waves, or the outfit hem gesture. The character menu also has **Make a heart**. Voice commands include **«Покажи сердечко»** and **«Помаши двумя руками»**. On Android, open **Settings → Character → More gestures**.

Use the physics switch in the character studio to enable inertia and touch reactions. Tap the character’s head to see it react. Hair and cloth movement depend on the VRM.

## Characters and outfits

**Character → 3D character catalog** downloads Miyabi (T-T), Mita (Kysaka / Niko), and Ryuko Matoi (Kazuma / Studio TRIGGER). The Android catalog is in **Settings → Character**. The models are downloaded separately from the installation and verified by SHA-256. [Avatar assets and credits](https://github.com/IT-Shelter-Labs/shelter/releases/tag/avatar-catalog-v1)

With your own `.vrm` file, use **Character → Edit → 3D model → .vrm model** on desktop or **Settings → Character → Import VRM** on Android. On desktop, **+ Appearance** adds a complete VRM outfit to the same character. **Character studio → Appearance and scene** sets lighting, background and standing pose. Outfit, hair and body shape controls depend on the imported VRM. **Accessories** attaches separate GLB objects to the head, chest, or either hand.

With physics enabled, grab and drag a hand on the desktop or in the studio preview to reposition the arm. The character looks towards the hand and returns to their pose when you let go. Drag the body to reposition the character.

## Generate a motion in Shelter

On desktop, expand **Generate a motion** in the character studio. Pick a gesture variation or **Motion from speech**, adjust duration and style, and optionally choose a WAV up to 20 seconds. **Generate and preview** keeps the result for this preview. **Generate and save VRMA** exports a reusable clip and adds it to the character draft. Save the character to keep the draft. The local Python runtime needs PyTorch, NumPy and SciPy. On the first run Shelter downloads and verifies the 118 MiB OpenANI-1 body checkpoint. Existing presets and Android playback use the smaller clips.

**From a description** asks the configured complex-task language model to write humanoid keyframes for a free-form description. A simple forward or backward flip works offline. **From keyframes** compiles an explicit JSON sequence with `time`, `lift` and `rotations`. Both modes preview or export a reusable VRMA.

## Generate a clip from source

Use Python 3.11 or later with PyTorch, NumPy and SciPy installed. Download the OpenANI-1 body checkpoint from the linked revision. The tool verifies its SHA-256 before running inference. Import the new file through **Character → Edit → Custom motions and phrases → Import .vrma**.

```powershell
python tools/bake_openani.py --weights path/to/openani-1-body.safetensors --gesture heart --output heart.vrma
```

[Body checkpoint revision](https://huggingface.co/howdeploy/OpenANI-1/tree/8e2d10e43d4991cb364c48a1cedb2f8d77518f3b)
