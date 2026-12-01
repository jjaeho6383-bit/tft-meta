import "./style.css";
import type { Comp, Data, Meta, Unit } from "./types";

const app = document.getElementById("app")!;
const params = new URLSearchParams(location.search);
const compact = params.get("mode") === "compact";
document.documentElement.dataset.mode = compact ? "compact" : "full";

const pct = (x: number) => `${(x * 100).toFixed(1)}%`;
const esc = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

async function load(): Promise<Data> {
  const get = (n: string) => fetch(`./data/${n}.json`).then((r) => {
    if (!r.ok) throw new Error(`${n}.json ${r.status}`);
    return r.json();
  });
  const [meta, comps, units] = await Promise.all([get("meta"), get("comps"), get("units")]);
  return { meta, comps, units };
}

function tierOrder(meta: Meta): string[] {
  return [...meta.rules.tier_cuts.map(([t]) => t), meta.rules.tier_rest];
}

function costClass(cost: number | undefined) {
  return `cost cost-${cost ?? 0}`;
}

function header(meta: Meta) {
  const since = meta.window.since.slice(0, 16).replace("T", " ");
  const until = meta.window.until.slice(0, 16).replace("T", " ");
  return `
  <header class="top">
    <a class="brand" href="./${location.search}">TFT 덱 티어 <span class="set">시즌 ${meta.set}</span></a>
    <p class="sub">${esc(meta.queue)} · ${esc(meta.tiers_sampled)} · ${since} ~ ${until} (KST) ·
      경기 ${meta.n_matches.toLocaleString()} · 보드 ${meta.n_boards.toLocaleString()}</p>
  </header>`;
}

function ciText(c: Comp) {
  if (!c.ci) return "";
  const half = Math.max(c.avg - c.ci[0], c.ci[1] - c.avg);
  return ` <span class="ci" title="95% 신뢰구간 ${c.ci[0]}–${c.ci[1]} (경기 단위 부트스트랩)">±${half.toFixed(2)}</span>`;
}

function card(c: Comp, units: Record<string, Unit>) {
  const unit = units[c.carry.id];
  return `
  <a class="card${c.low_sample ? " low" : ""}" href="#/comp/${encodeURIComponent(c.id)}">
    <div class="card-head">
      <span class="${costClass(unit?.cost ?? c.carry.cost)}" aria-hidden="true">${c.carry.cost}</span>
      <span class="label">${esc(c.label)}</span>
      ${c.contest_warn ? `<span class="badge warn" title="같은 경기에 같은 덱이 겹친 보드 ${pct(c.contest)}">경합 ${pct(c.contest)}</span>` : ""}
      ${c.low_sample ? `<span class="badge">표본 부족</span>` : ""}
    </div>
    <div class="avg"><span class="num">${c.avg.toFixed(2)}</span>${ciText(c)}<span class="unit">평균 등수</span></div>
    <dl class="stats">
      <div><dt>top4</dt><dd>${pct(c.top4)}</dd></div>
      <div><dt>1등</dt><dd>${pct(c.win)}</dd></div>
      <div><dt>픽률</dt><dd title="경기당 등장 횟수">${c.pick.toFixed(2)}</dd></div>
      <div><dt>표본</dt><dd>${c.games.toLocaleString()}판</dd></div>
    </dl>
  </a>`;
}

function tierListFull(d: Data) {
  const order = tierOrder(d.meta);
  const groups = order.map((t) => {
    const cs = d.comps.filter((c) => c.tier === t).sort((a, b) => a.avg - b.avg);
    if (!cs.length) return "";
    return `<section class="tier tier-${t}">
      <h2><span class="tier-badge t-${t}">${t}</span><span class="count">${cs.length}개 덱</span></h2>
      <div class="grid">${cs.map((c) => card(c, d.units)).join("")}</div>
    </section>`;
  });
  const low = d.comps.filter((c) => c.low_sample).sort((a, b) => b.games - a.games);
  return `${header(d.meta)}
  <main>
    ${groups.join("")}
    ${low.length ? `<section class="tier tier-low">
      <h2><span class="tier-badge t-low">표본 부족</span><span class="count">${d.meta.rules.min_games}판 미만 · ${low.length}개</span></h2>
      <div class="grid">${low.map((c) => card(c, d.units)).join("")}</div></section>` : ""}
    ${footer(d.meta)}
  </main>`;
}

function rowCompact(c: Comp) {
  const tier = c.tier ?? "–";
  return `<a class="row${c.low_sample ? " low" : ""}" href="#/comp/${encodeURIComponent(c.id)}"
     data-search="${esc((c.label + " " + c.core_units.map((u) => u.name).join(" ")).toLowerCase())}">
    <span class="tier-badge sm t-${c.tier ?? "low"}">${tier}</span>
    <span class="label">${esc(c.label)}${c.contest_warn ? ` <span class="dot" title="경합 ${pct(c.contest)}">●</span>` : ""}</span>
    <span class="num">${c.avg.toFixed(2)}</span>
    <span class="n">${c.low_sample ? "표본 부족" : c.games + "판"}</span>
  </a>`;
}

function tierListCompact(d: Data) {
  const order = tierOrder(d.meta);
  const rank = (c: Comp) => (c.tier ? order.indexOf(c.tier) : order.length);
  const cs = [...d.comps].sort((a, b) => rank(a) - rank(b) || a.avg - b.avg);
  return `${header(d.meta)}
  <main>
    <label class="search"><span class="sr">덱 검색</span>
      <input id="q" type="search" placeholder="덱·유닛 이름 검색" autocomplete="off" /></label>
    <div class="list-head"><span>티어</span><span>덱</span><span>평균</span><span>표본</span></div>
    <div id="rows">${cs.map(rowCompact).join("")}</div>
    <p id="empty" class="empty" hidden>검색 결과가 없습니다.</p>
    ${footer(d.meta)}
  </main>`;
}

function bar(label: string, v: number, hi = false) {
  return `<div class="bar${hi ? " hi" : ""}"><span class="bl">${label}</span>
    <span class="track"><span class="fill" style="width:${(v * 100).toFixed(1)}%"></span></span>
    <span class="bv">${pct(v)}</span></div>`;
}

function detail(d: Data, c: Comp) {
  const m = c.metrics;
  const levels = Object.keys({ ...m.level_dist, ...m.level_dist_top4 }).sort((a, b) => +a - +b);
  const f = m.five_cost_funnel;
  const features: string[] = [];
  const topLv = Object.entries(m.level_dist_top4).sort((a, b) => b[1] - a[1])[0];
  if (topLv) features.push(`1~4등 판의 ${pct(topLv[1])}는 ${topLv[0]}레벨로 끝났습니다.`);
  if (f.n > 0 && f.avg !== null && f.rest_avg !== null)
    features.push(`5코스트 유닛(${f.top5.map(esc).join(", ")})에 캐리와 같은 수의 공격 아이템이 들어간 판이
      ${pct(f.rate)}(${f.n}판)이며, 이 판들의 평균 등수는 ${f.avg.toFixed(2)}, 나머지는 ${f.rest_avg.toFixed(2)}입니다.`);
  if (m.prismatic.n > 0 && m.prismatic.avg !== null)
    features.push(`프리즘 특성에 도달한 판은 ${pct(m.prismatic.rate)}(${m.prismatic.n}판), 평균 등수 ${m.prismatic.avg.toFixed(2)}입니다.`);
  else features.push(`프리즘 특성에 도달한 판은 관측되지 않았습니다.`);

  return `${header(d.meta)}
  <main class="detail">
    <a class="back" href="./${location.search}">← 티어표</a>
    <div class="detail-head">
      ${c.tier ? `<span class="tier-badge t-${c.tier}">${c.tier}</span>` : `<span class="tier-badge t-low">표본 부족</span>`}
      <h1>${esc(c.label)}</h1>
    </div>
    <dl class="stats big">
      <div><dt>평균 등수</dt><dd>${c.avg.toFixed(2)}${c.ci ? `<small> (95% CI ${c.ci[0]}–${c.ci[1]})</small>` : ""}</dd></div>
      <div><dt>top4</dt><dd>${pct(c.top4)}</dd></div>
      <div><dt>1등</dt><dd>${pct(c.win)}</dd></div>
      <div><dt>픽률</dt><dd>${c.pick.toFixed(2)}</dd></div>
      <div><dt>표본</dt><dd>${c.games.toLocaleString()}판</dd></div>
      <div><dt>경합</dt><dd${c.contest_warn ? ' class="warn-text"' : ""}>${pct(c.contest)}</dd></div>
    </dl>
    ${c.low_sample ? `<p class="note">표본이 ${d.meta.rules.min_games}판 미만이라 티어를 매기지 않았습니다.</p>` : ""}

    <section><h2>핵심 유닛 <small>사용률 ${Math.round(d.meta.rules.core_unit_min_rate * 100)}% 이상</small></h2>
      <ul class="chips">${c.core_units.map((u) => `<li><span class="${costClass(d.units[u.id]?.cost)}">${d.units[u.id]?.cost ?? ""}</span>${esc(u.name)} <small>${pct(u.rate)}</small></li>`).join("") || "<li>해당 없음</li>"}</ul>
    </section>

    <section><h2>캐리(${esc(c.carry.name)}) 아이템 상위</h2>
      ${c.carry_items.map((i) => bar(esc(i.name), i.rate)).join("")}
    </section>

    <section><h2>상위권 판의 특징</h2>
      <ul class="features">${features.map((t) => `<li>${t}</li>`).join("")}</ul>
    </section>

    <section><h2>레벨 분포 <small>전체 / 1~4등</small></h2>
      ${levels.map((lv) => `<div class="pair"><span class="bl">${lv}레벨</span>
        ${bar("전체", m.level_dist[lv] ?? 0)}${bar("1~4등", m.level_dist_top4[lv] ?? 0, true)}</div>`).join("")}
    </section>

    <section><h2>등수 분포</h2>
      <div class="places">${m.placement_dist.map((v, i) => `<div class="pl"><span class="pv" style="height:${Math.max(2, v * 240)}px" title="${i + 1}등 ${pct(v)}"></span><span>${i + 1}</span></div>`).join("")}</div>
    </section>
    ${footer(d.meta)}
  </main>`;
}

function footer(meta: Meta) {
  const cuts = meta.rules.tier_cuts.map(([t, v]) => `${t} ≤ ${v}`).join(" · ");
  return `<footer class="foot">
    <p>분류: 메인 캐리(공격 아이템 최다 유닛) 기준. ${esc(meta.rules.tie_rule_desc)}.
      티어: ${cuts} · ${meta.rules.tier_rest} 나머지 · ${meta.rules.min_games}판 미만은 표본 부족.</p>
    <p>경합 = 같은 경기에 같은 덱이 둘 이상 나온 보드 비율 (${Math.round(meta.rules.contest_warn * 100)}% 이상 표시). 갱신 ${meta.generated_at.slice(0, 16).replace("T", " ")}</p>
  </footer>`;
}

function bindSearch() {
  const q = document.getElementById("q") as HTMLInputElement | null;
  if (!q) return;
  const rows = [...document.querySelectorAll<HTMLElement>("#rows .row")];
  const empty = document.getElementById("empty")!;
  q.value = params.get("q") ?? "";
  const apply = () => {
    const v = q.value.trim().toLowerCase();
    let shown = 0;
    for (const r of rows) {
      const ok = !v || (r.dataset.search ?? "").includes(v);
      r.hidden = !ok;
      if (ok) shown++;
    }
    empty.hidden = shown > 0;
  };
  q.addEventListener("input", apply);
  apply();
}

function render(d: Data) {
  const m = location.hash.match(/^#\/comp\/(.+)$/);
  if (m) {
    const c = d.comps.find((x) => x.id === decodeURIComponent(m[1]));
    app.innerHTML = c ? detail(d, c) : `${header(d.meta)}<main><p>덱을 찾을 수 없습니다.</p></main>`;
    window.scrollTo(0, 0);
  } else {
    app.innerHTML = compact ? tierListCompact(d) : tierListFull(d);
    bindSearch();
  }
  document.title = `TFT 덱 티어 · 시즌 ${d.meta.set}`;
}

load()
  .then((d) => {
    render(d);
    window.addEventListener("hashchange", () => render(d));
  })
  .catch((e) => {
    app.innerHTML = `<p class="error">데이터를 불러오지 못했습니다: ${esc(String(e))}</p>`;
  });
