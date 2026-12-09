export type Mode = "blender" | "script";
export type JobType = "blender" | "py" | "kaggle";

export interface Job {
  mode: Mode; gpu: string; count: number; max_cost: number; entry: string; data: string; requirements: string;
  project: string; frame_start: number; frame_end: number; min_chunk: number; fps: number; device: string; blender_build: string;
}
// count 0: the user has not chosen how many GPUs yet
export const emptyJob = (): Job => ({
  mode: "blender", gpu: "L40S", count: 0, max_cost: 5, entry: "", data: "", requirements: "", project: "",
  frame_start: 1, frame_end: 250, min_chunk: 20, fps: 24, device: "OPTIX", blender_build: "",
});

export interface Settings {
  theme: "system" | "light" | "dark"; accent: string; compact: boolean; text_scale: number; motion: boolean;
  default_cap: number; hold_over: number; always_test: boolean; priority: "cost" | "balanced" | "fast";
  output_folder: string; auto_download: boolean; open_on_finish: boolean;
  notify: { done: boolean; fail: boolean; cap80: boolean; sound: boolean };
  history_days: "30" | "90" | "all"; gpu_limit: number;
  warn_cloud_join: boolean; nav_collapsed: boolean; runs_list_hidden: boolean; onboarded: boolean;
}

export interface Gpu { name: string; usd_per_second: number; usd_per_hour: number; vram_gb: number | null; rel_speed: number | null }

export type RunState = "uploading" | "running" | "done" | "failed" | "cancelled" | "capped";
export interface Run {
  id: string; job: string; mode: Mode; kind: "run" | "test"; gpu: string; count: number; app_id?: string; started: number;
  finished?: number; state: RunState; max_cost: number; timeout_s: number; error: { code: string; message: string } | null;
  estimate?: Estimate; warnings?: string[]; pulled_to?: string; join?: { state: string; output: string | null; error: string | null; where?: "pc" | "cloud" };
  spec?: Job; origin?: Job; cost?: number; spawned?: number; target?: { frames: number; containers: number; gpu: string };
  start?: number; end?: number; fps?: number;
}
export interface Chunk { index: number; start: number; end: number; total: number; done: number | null; state: string }
export interface Status {
  state: RunState; containers: { total: number; done: number; running: number; failed: number };
  frames: { done: number | null; total: number } | null; chunks: Chunk[] | null; elapsed_s: number;
  cost_so_far: number; cost_final: number | null;
}
export interface Estimate {
  error?: string; startup_s: number; s_per_frame: number; accurate: boolean; gpu: string; frame: number;
  breakdown?: { cold_start_s: number; load_and_compile_s: number | null };
  projected: { seconds_per_container: number; cost_low: number; cost_high: number; frames: number; containers: number };
}
export interface TableRow {
  name: string; vram_gb: number | null; usd_per_hour: number; rel_speed: number; source: "measured" | "scaled" | null; basis: string | null;
  s_per_frame: number | null; startup_s: number | null; minutes: number | null; cost_low: number | null; cost_high: number | null;
}
export interface EstimateTable {
  kind: "blender" | "script"; baseline: { gpu: string; source: string } | null; adjusted?: number | null; rows: TableRow[];
  rank: { cost: string; balanced: string; fast: string }; frames?: number; containers?: number;
}
export interface Inspect {
  ok: boolean; errors: string[]; warnings: string[]; name?: string; blender_version?: string; scene_checked?: boolean;
  engine?: string; resolution?: [number, number]; frame_start?: number; frame_end?: number; fps?: number; unpacked?: string[];
  python?: string; requirements?: string | null; folder?: string; notebook?: boolean; size_bytes?: number;
  sends?: string[]; sends_bytes?: number; packages?: string[]; unknown_imports?: string[];
}
export interface Preflight { ok: boolean; errors: string[]; warnings: string[]; detected: Record<string, any> }
export interface DoctorItem { group: string; id: string; name: string; detail: string; state: "ok" | "warn" | "fail" | "info"; action: { label: string; kind: string; value: string } | null }
export interface Doctor { checks: DoctorItem[]; checked_at: number; ok: number; warn: number; total: number; note: string }
export interface Account {
  signed_in: boolean; expired: boolean; workspace: string | null;
  login_running: boolean; login_failed: boolean; login_url: string | null; login_code: string | null;
  profiles: { name: string; workspace?: string; active: boolean }[];
}
export interface Stats { live: number; month_spend: number; month: string }
export interface FsListing { path: string; parent: string | null; home: string; drives: string[]; entries: { name: string; dir: boolean; size: number | null }[]; truncated: boolean }
