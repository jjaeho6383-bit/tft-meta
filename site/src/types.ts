export type Acc = [number, number, number, number]; // 판수, 등수합, 1등수, top4수

export interface Meta {
  set: number;
  patch: string | null;
  generated_at: string;
  window: { since: string; until: string; days: number | null };
  queue: string;
  tiers_sampled: string;
  n_matches: number;
  n_boards: number;
  n_unknown: number;
  rules: {
    tie_rule_desc: string;
    tier_cuts: [string, number][];
    tier_rest: string;
    min_games: number;
    contest_warn: number;
    core_unit_min_rate: number;
    build_tier_cuts: [string, number][];
    build_min_games: number;
  };
}

export interface BoardUnit { id: string; rate: number; star: number; items: string[]; carry: boolean }
export interface BoardTrait { id: string; rate: number; units: number; style: number }

export interface Comp {
  id: string;
  label: string;
  carry: { id: string; name: string; cost: number };
  tier: string | null;
  low_sample: boolean;
  games: number;
  avg: number;
  ci: [number, number] | null;
  top4: number;
  win: number;
  pick: number;
  contest: number;
  contest_warn: boolean;
  tags: { style: string; level: number | null };
  board: { units: BoardUnit[]; traits: BoardTrait[] };
  core_units: { id: string; name: string; rate: number }[];
  carry_items: { id: string; name: string; role: string; rate: number }[];
  metrics: {
    five_cost_funnel: { rate: number; avg: number | null; rest_avg: number | null; n: number; top5: string[] };
    prismatic: { rate: number; avg: number | null; n: number };
    level_dist: Record<string, number>;
    level_dist_top4: Record<string, number>;
    placement_dist: number[];
  };
}

export interface Perf { games: number; avg: number | null; win: number | null; top4: number | null }

export interface Champion extends Perf {
  name: string;
  cost: number;
  traits: string[];
  ability: { name: string; desc: string; values_missing: boolean; mana: number | null; initial_mana: number | null };
  pick: number;
  by_star: Record<string, Perf>;
  level_dist: Record<string, number>;
}

export interface BuildRow { items: string[]; s: Record<string, Acc> }
export interface Builds { id: string; exclude_emblem: boolean; builds: BuildRow[]; items: BuildRow[] }

export interface Data {
  meta: Meta;
  comps: Comp[];
  champions: Record<string, Champion>;
  traits: Record<string, { name: string; breakpoints: number[] }>;
  items: Record<string, { name: string; role: string }>;
}
