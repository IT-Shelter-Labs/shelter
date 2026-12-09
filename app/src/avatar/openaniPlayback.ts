import { type VRMAnimation } from "@pixiv/three-vrm-animation";
import { type VRM } from "@pixiv/three-vrm";
import { HeartPose } from "./heart";
import { PoseClip } from "./locomotion";
import { needsHeartAlignment } from "./openani";

/** Sample on a detached rig to keep animated and corrected transforms separate. */
export class OpenAniPlayback {
  private readonly clip: PoseClip;
  private readonly heart?: HeartPose;
  private time = 0;

  constructor(private readonly animation: VRMAnimation, private readonly vrm: VRM, name: string) {
    this.clip = new PoseClip(animation, vrm);
    if (needsHeartAlignment(name)) this.heart = new HeartPose(vrm.humanoid);
  }

  update(dt: number) {
    this.time += dt;
    if (this.time >= this.clip.duration) return false;
    this.clip.sample(this.time, false);
    const blend = Math.min(1, this.time / .22, (this.clip.duration - this.time) / .3);
    for (const name of this.animation.humanoidTracks.rotation.keys()) {
      const bone = this.clip.bones.get(name);
      if (bone) this.vrm.humanoid.getNormalizedBoneNode(name)?.quaternion.slerp(bone.quaternion, blend);
    }
    this.heart?.update(this.time, this.clip.duration);
    return true;
  }

  dispose() { this.clip.dispose(); }
}
