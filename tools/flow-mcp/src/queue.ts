import { trace } from "./trace.js";
import { randomUUID } from "node:crypto";

export type JobStatus = "queued" | "running" | "done" | "failed" | "cancelled";

export interface SceneParams {
  prompt: string;
  type: "video" | "image";
  max_credits: number;
  duration?: number;
  resolution?: "360p" | "720p";
  model?: string;
  aspect_ratio?: string;
  variants?: number;
  first_frame?: string;
  first_frame_at?: number;
  last_frame?: string;
  reference_images?: string[];
  chain_from?: string;
  reference_from?: string;
  edit_asset?: string;
  // Title of a video in the Flow project to lengthen with Flow's Extend; `duration` is the seconds to add (3-10).
  extend_asset?: string;
  agent_scenes?: string[];
  // The scene number each agent scene is saved as. A retry of scenes 7 and 12 keeps scene-07 and scene-12; without it
  // the numbers run on from file_stem.
  agent_numbers?: number[];
  // Reference images for an agent batch: attached once as ingredients in the agent composer (absolute paths, uploaded
  // once, or "asset:<title>"), with a short name each, plus which of them every scene uses (names, per scene).
  agent_refs?: { image: string; name: string; kind?: "character" | "place" | "object" }[];
  agent_scene_refs?: string[][];
  // Flow asset names of agent_refs after upload, so a retry round re-attaches without uploading again.
  agent_ref_assets?: string[];
  continue_from?: string;
  attach?: string[];
  continue_mode?: "exact" | "likeness";
  retries?: number;
  download_quality?: "original" | "upscaled";
  output_dir: string;
  file_stem: string;
}

export interface Job {
  id: string;
  status: JobStatus;
  params: SceneParams;
  files: string[];
  attempts: number;
  credits?: number;
  progress?: string;
  note?: string;
  error?: string;
  // Scene numbers a batch still could not make after all its own retries; flow_retry redoes just these.
  failed_scenes?: number[];
  uploaded?: string[];  // plan 149: the names of the pictures this order has put into Flow, kept when the order itself fails later
  createdAt: string;
  finishedAt?: string;
}

export type JobRunner = (job: Job) => Promise<string[]>;

// Flow is driven like a careful person would: one generation at a time, with a
// randomised pause between them.
let PAUSE_MIN_MS = Number(process.env.FLOW_MCP_PAUSE_MIN_S ?? 25) * 1000;
let PAUSE_MAX_MS = Number(process.env.FLOW_MCP_PAUSE_MAX_S ?? 70) * 1000;
// ASTRA (roadmap 518, the user: "several orders at once and shorter pauses -- I could paste a prompt every 5 seconds by hand"): up to
// FLOW_MCP_INFLIGHT plain pictures are generating at once in the same Flow tab, sent one after another like a person pressing
// Start again while the earlier ones render. Clips, frames, agents, edits and several takes still go one at a time.
export let INFLIGHT = Math.max(1, Number(process.env.FLOW_MCP_INFLIGHT ?? 1));

// ASTRA (plan 150; 09.11 a change of the pace meant stopping the video and restarting Flow, and Google marked the accounts): the pace
// saved in the program comes to this running server; the queue takes it at its next decision. Nothing given: only says what it is.
export function setPace(p: { inflight?: number; pause_min_s?: number; pause_max_s?: number }) {
  if (p.inflight !== undefined) INFLIGHT = Math.max(1, p.inflight);
  if (p.pause_min_s !== undefined) PAUSE_MIN_MS = p.pause_min_s * 1000;
  if (p.pause_max_s !== undefined) PAUSE_MAX_MS = p.pause_max_s * 1000;
  return { inflight: INFLIGHT, pause_min_s: PAUSE_MIN_MS / 1000, pause_max_s: PAUSE_MAX_MS / 1000 };
}

export function canPipeline(s: SceneParams): boolean {
  return INFLIGHT > 1 && s.type === "image" && (s.variants ?? 1) === 1 && !s.first_frame && !s.last_frame && !s.agent_scenes
    && !s.edit_asset && !s.continue_from && !s.chain_from && !s.reference_from;
}

// A pipelined job tells the queue its prompt is sent (its tile is in the grid), so the next one may be sent after the pause.
const submittedHooks = new Map<string, () => void>();
export function markSubmitted(job: Job): void {
  submittedHooks.get(job.id)?.();
  submittedHooks.delete(job.id);
}

// ASTRA (roadmap 521, the user: "as soon as one place in the queue is free -- throw the next log on the fire"): Flow counts only the
// pictures still drawing; a picture drawn (its tile finished, its file being taken) frees its place at once
const landedHooks = new Map<string, () => void>();
export function markLanded(job: Job): void {
  landedHooks.get(job.id)?.();
  landedHooks.delete(job.id);
}

export class JobQueue {
  private jobs = new Map<string, Job>();
  private working = false;
  private lastFinished = 0;
  private running = new Set<string>();
  private drawing = new Set<string>();  // roadmap 521: the pictures Flow is drawing (a place each)
  private wake: (() => void) | null = null;
  pausedReason: string | null = null;
  private sentInPair = 0;  // pictures sent since the last pause

  constructor(private runner: JobRunner) {}

  add(params: SceneParams): Job {
    const job: Job = {
      id: randomUUID().slice(0, 8),
      status: "queued",
      params,
      files: [],
      attempts: 0,
      createdAt: new Date().toISOString(),
    };
    this.jobs.set(job.id, job);
    void this.work();
    return job;
  }

  get busy(): boolean {
    return this.list().some((j) => j.status === "running");
  }

  get(id: string): Job | undefined {
    return this.jobs.get(id);
  }

  list(): Job[] {
    return [...this.jobs.values()];
  }

  // Puts a failed or cancelled job back in line with the same settings and file name.
  retry(id: string): Job | undefined {
    const job = this.jobs.get(id);
    if (job && (job.status === "failed" || job.status === "cancelled")) {
      job.status = "queued";
      job.error = undefined;
      job.finishedAt = undefined;
      void this.work();
    }
    return job;
  }

  cancel(id: string): Job | undefined {
    const job = this.jobs.get(id);
    if (job && job.status === "queued") {
      job.status = "cancelled";
      job.finishedAt = new Date().toISOString();
    }
    return job;
  }

  // A promise that resolves when a running job finishes (or a new job comes) -- the loop sleeps on it instead of polling.
  private nextEvent(): Promise<void> {
    return new Promise((resolve) => {
      this.wake = () => {
        this.wake = null;
        resolve();
      };
    });
  }

  private poke(): void {
    this.wake?.();
  }

  private async run(job: Job): Promise<void> {
    try {
      job.files = await this.runner(job);
      job.status = "done";
      job.error = undefined;
    } catch (err) {
      job.error = err instanceof Error ? err.message : String(err);
      // Failed tiles are already retried inside Flow (its own Retry button); only an agent that produced nothing
      // is re-queued here. Timeouts are never retried automatically: they may still have spent credits.
      const retryable = /agent finished without creating/i.test(job.error);
      job.status = retryable && job.attempts <= (job.params.retries ?? 1) ? "queued" : "failed";
    } finally {
      submittedHooks.delete(job.id);
      landedHooks.delete(job.id);
      this.drawing.delete(job.id);
      job.finishedAt = new Date().toISOString();
      this.lastFinished = Date.now();
      this.running.delete(job.id);
      this.poke();
    }
  }

  private async work(): Promise<void> {
    if (this.working) {
      this.poke();
      return;
    }
    this.working = true;
    try {
      for (;;) {
        const job = this.list().find((j) => j.status === "queued");
        if (!job) {
          if (!this.running.size) return;
          await this.nextEvent();
          continue;
        }
        const parallel = canPipeline(job.params);
        // A job that must go alone waits for the pictures in flight; a picture waits for a free place.
        if ((!parallel && this.running.size) || this.drawing.size >= INFLIGHT) {
          trace(job, "queue: waits for a place", { drawing: this.drawing.size, running: this.running.size });  // plan 74
          await this.nextEvent();
          continue;
        }
        // Story Studio (2026-12-14, the user: «2 made, pause, 2 made, pause»): pictures go in pairs (INFLIGHT) one right after the
        // other; the pause comes between the pairs, not before every picture
        const inPair = parallel && this.sentInPair > 0 && this.sentInPair < INFLIGHT;
        if (this.lastFinished && !inPair) {
          this.sentInPair = 0;
          const [low, high] = parallel ? [PAUSE_MIN_MS, PAUSE_MAX_MS] : [Math.max(PAUSE_MIN_MS, 25_000), Math.max(PAUSE_MAX_MS, 70_000)];
          const pause = low + Math.random() * (high - low);
          const remaining = this.lastFinished + pause - Date.now();
          if (remaining > 0) {
            trace(job, "queue: pause", { ms: Math.round(remaining) });  // plan 74
            this.pausedReason = `pacing: next generation in ${Math.ceil(remaining / 1000)}s`;
            await new Promise((r) => setTimeout(r, remaining));
            this.pausedReason = null;
          }
        }
        if (job.status !== "queued") continue;
        job.status = "running";
        this.sentInPair = parallel ? this.sentInPair + 1 : 0;
        trace(job, "queue: goes", { drawing: this.drawing.size, running: this.running.size, inPair: this.sentInPair });  // plan 74
        job.attempts++;
        this.running.add(job.id);
        this.drawing.add(job.id);
        landedHooks.set(job.id, () => {
          this.drawing.delete(job.id);
          this.lastFinished = Date.now();  // plan 147 (Long_163, Google's "unusual activity"): the pause counts from the picture that came too, the next one never goes the moment a place frees
          this.poke();
        });
        const sent = new Promise<void>((resolve) => submittedHooks.set(job.id, resolve));
        const finished = this.run(job);
        if (parallel) {
          await Promise.race([sent, finished]);  // its prompt is in Flow: the next one may go after the pause
          this.lastFinished = Date.now();  // the pause counts from the last prompt sent
        } else {
          await finished;
        }
      }
    } finally {
      this.working = false;
    }
  }
}
