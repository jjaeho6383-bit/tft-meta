export interface Meta {
  set: number;
  generated_at: string;
  window: { since: string; until: string };
  queue: string;
  tiers_sampled: string;
  n_matches: number;
  n_boards: number;
  n_unknown: number;
  rules: {
    classifier: string;
    tie_rule: string;
    tie_rule_desc: string;
    tier_cuts: [string, number][];
    tier_rest: string;
    min_games: number;
    contest_warn: number;
    core_unit_min_rate: number;
  };
}

export interface UnitRef {
  id: string;
  name: string;
  rate: number;
}

export interface ItemRef {
  id: string;
  name: string;
  role: string;
  rate: number;
}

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
  high_rate: number;
  core_units: UnitRef[];
  carry_items: ItemRef[];
  metrics: {
    five_cost_funnel: { rate: number; avg: number | null; rest_avg: number | null; n: number; top5: string[] };
    prismatic: { rate: number; avg: number | null; n: number };
    level_dist: Record<string, number>;
    level_dist_top4: Record<string, number>;
    placement_dist: number[];
  };
}

export interface Unit {
  name: string;
  cost: number;
  traits: string[];
}

export interface Data {
  meta: Meta;
  comps: Comp[];
  units: Record<string, Unit>;
}
