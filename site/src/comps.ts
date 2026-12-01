import type { Comp, Data } from "./types";
import { esc, itemIcon, num, pct, portrait, tierClass, traitChip } from "./ui";

type SortKey = "avg" | "pick" | "top4";
const state = { sort: "avg" as SortKey, q: "", open: new Set<string>() };

function ciHalf(c: Comp) {
  return c.ci ? Math.max(c.avg - c.ci[0], c.ci[1] - c.avg) : null;
}

function titleCell(c: Comp) {
  return `<div class="c-title">
    <span class="tier-badge ${tierClass(c.tier)}">${c.tier ?? "–"}</span>
    <div class="c-name">
      <b>${esc(c.label)}</b>
      <div class="tags">
        <span class="tag">${esc(c.tags.style)}</span>
        ${c.tags.level ? `<span class="tag">${c.tags.level}레벨</span>` : ""}
        ${c.contest_warn ? `<span class="tag warn" title="같은 경기에 같은 덱이 겹친 보드 비율">경합 ${pct(c.contest, 0)}</span>` : ""}
        ${c.low_sample ? `<span class="tag">관찰 중</span>` : ""}
      </div>
    </div>
  </div>`;
}

function boardCell(d: Data, c: Comp) {
  const traits = c.board.traits.map((t) => traitChip(d, t.id, t.units, t.style)).join("");
  const units = c.board.units
    .map((u) => portrait(d, u.id, { star: u.star, items: u.carry ? u.items : [], tip: `${c.id}::${u.id}`, size: 48 }))
    .join("");
  return `<div class="c-board"><div class="traits">${traits}</div><div class="units">${units}</div></div>`;
}

function statsCell(c: Comp) {
  const h = ciHalf(c);
  return `<div class="c-stats">
    <div class="avg ${tierClass(c.tier)}-text"><span>${num(c.avg)}</span>${h != null ? `<small title="95% CI ${c.ci![0]}–${c.ci![1]}">±${num(h)}</small>` : ""}<em>평균 등수</em></div>
    <dl>
      <div><dt>픽률</dt><dd>${num(c.pick)}</dd></div>
      <div><dt>top4</dt><dd>${pct(c.top4)}</dd></div>
      <div><dt>1등</dt><dd>${pct(c.win)}</dd></div>
      <div><dt>표본</dt><dd>${c.games.toLocaleString()}</dd></div>
    </dl>
  </div>`;
}

function bar(label: string, v: number, hi = false) {
  return `<div class="bar${hi ? " hi" : ""}"><span class="bl">${label}</span>
    <span class="track"><span class="fill" style="width:${(v * 100).toFixed(1)}%"></span></span><span class="bv">${pct(v)}</span></div>`;
}

function detail(d: Data, c: Comp) {
  const m = c.metrics;
  const f = m.five_cost_funnel;
  const feats: string[] = [];
  const topLv = Object.entries(m.level_dist_top4).sort((a, b) => b[1] - a[1])[0];
  if (topLv) feats.push(`1~4등 판의 ${pct(topLv[1])}는 ${topLv[0]}레벨로 끝났습니다.`);
  if (f.n > 0 && f.avg != null && f.rest_avg != null)
    feats.push(`5코스트 유닛(${f.top5.map(esc).join(", ")})에도 캐리와 같은 수의 공격 아이템이 들어간 판이 ${pct(f.rate)}(${f.n}판)이고,
      이 판들의 평균 등수는 ${num(f.avg)}, 나머지는 ${num(f.rest_avg)}입니다.`);
  feats.push(m.prismatic.n > 0 && m.prismatic.avg != null
    ? `프리즘 특성에 도달한 판은 ${pct(m.prismatic.rate)}(${m.prismatic.n}판), 평균 등수 ${num(m.prismatic.avg)}입니다.`
    : `프리즘 특성에 도달한 판은 관측되지 않았습니다.`);
  const levels = Object.keys({ ...m.level_dist, ...m.level_dist_top4 }).sort((a, b) => +a - +b);
  return `<div class="c-detail">
    <section><h4>핵심 유닛 <small>사용률 ${Math.round(d.meta.rules.core_unit_min_rate * 100)}%+</small></h4>
      <div class="units sm">${c.core_units.map((u) => `<div class="core">${portrait(d, u.id, { size: 40 })}<small>${pct(u.rate, 0)}</small></div>`).join("") || "–"}</div></section>
    <section><h4>캐리(${esc(c.carry.name)}) 아이템</h4>
      ${c.carry_items.map((i) => `<div class="irow">${itemIcon(d, i.id)}<span>${esc(i.name)}</span><span class="track"><span class="fill" style="width:${i.rate * 100}%"></span></span><b>${pct(i.rate, 0)}</b></div>`).join("")}</section>
    <section><h4>상위권 판의 특징</h4><ul class="feats">${feats.map((t) => `<li>${t}</li>`).join("")}</ul></section>
    <section><h4>레벨 분포 <small>전체 / 1~4등</small></h4>
      ${levels.map((lv) => `<div class="pair"><span class="bl">${lv}</span>${bar("전체", m.level_dist[lv] ?? 0)}${bar("1~4등", m.level_dist_top4[lv] ?? 0, true)}</div>`).join("")}</section>
    <section><h4>등수 분포</h4><div class="places">${m.placement_dist.map((v, i) =>
      `<div class="pl"><span class="pv${i < 4 ? " top" : ""}" style="height:${Math.max(2, v * 220)}px" title="${i + 1}등 ${pct(v)}"></span><span>${i + 1}</span></div>`).join("")}</div></section>
  </div>`;
}

function row(d: Data, c: Comp) {
  const open = state.open.has(c.id);
  return `<article class="c-row${c.low_sample ? " low" : ""}${open ? " open" : ""}" data-id="${esc(c.id)}">
    <div class="c-main" role="button" tabindex="0" aria-expanded="${open}">
      ${titleCell(c)}${boardCell(d, c)}${statsCell(c)}
    </div>
    ${open ? detail(d, c) : ""}
  </article>`;
}

function rowCompact(c: Comp) {
  return `<a class="row${c.low_sample ? " low" : ""}" href="#/comps/${encodeURIComponent(c.id)}">
    <span class="tier-badge sm ${tierClass(c.tier)}">${c.tier ?? "–"}</span>
    <span class="label">${esc(c.label)}${c.contest_warn ? ` <i class="dot" title="경합 ${pct(c.contest)}">●</i>` : ""}</span>
    <span class="num ${tierClass(c.tier)}-text">${num(c.avg)}</span>
    <span class="n">${c.low_sample ? "관찰 중" : c.games + "판"}</span></a>`;
}

function filtered(d: Data) {
  const q = state.q.trim().toLowerCase();
  const match = (c: Comp) =>
    !q || c.label.toLowerCase().includes(q) ||
    c.board.units.some((u) => (d.champions[u.id]?.name ?? "").toLowerCase().includes(q));
  const key = state.sort;
  const cmp = (a: Comp, b: Comp) => (key === "avg" ? a.avg - b.avg : (b[key] as number) - (a[key] as number));
  const all = d.comps.filter(match);
  return { main: all.filter((c) => !c.low_sample).sort(cmp), low: all.filter((c) => c.low_sample).sort(cmp) };
}

export function compsView(d: Data, el: HTMLElement, compact: boolean, focus?: string) {
  if (focus) state.open = new Set([focus]);
  const draw = () => {
    const { main, low } = filtered(d);
    const list = el.querySelector<HTMLElement>("#comp-list")!;
    list.innerHTML = compact
      ? `<div class="list-head"><span>티어</span><span>덱</span><span>평균</span><span>표본</span></div>
         ${[...main, ...low].map(rowCompact).join("")}`
      : `${main.map((c) => row(d, c)).join("")}
         ${low.length ? `<h3 class="sep">관찰 중 <small>${d.meta.rules.min_games}판 미만 · ${low.length}개</small></h3>${low.map((c) => row(d, c)).join("")}` : ""}`;
    if (!main.length && !low.length) list.innerHTML = `<p class="empty">검색 결과가 없습니다.</p>`;
  };
  el.innerHTML = `<div class="toolbar">
      <h1>조합 <small>${d.comps.length}개 덱</small></h1>
      <input id="q" type="search" placeholder="덱·유닛 이름 검색" value="${esc(state.q)}" aria-label="덱·유닛 이름 검색">
      ${compact ? "" : `<div class="seg" role="group" aria-label="정렬">
        ${(["avg", "pick", "top4"] as SortKey[]).map((k) => `<button data-sort="${k}" class="${state.sort === k ? "on" : ""}">${{ avg: "평균 등수", pick: "픽률", top4: "top4" }[k]}</button>`).join("")}
      </div>`}
    </div>
    ${compact ? "" : `<div class="c-head"><span>덱</span><span>최종 조합</span><span>덱 정보</span></div>`}
    <div id="comp-list"></div>`;
  draw();
  el.querySelector<HTMLInputElement>("#q")!.addEventListener("input", (e) => {
    state.q = (e.target as HTMLInputElement).value;
    draw();
  });
  el.querySelectorAll<HTMLButtonElement>("[data-sort]").forEach((b) =>
    b.addEventListener("click", () => {
      state.sort = b.dataset.sort as SortKey;
      el.querySelectorAll("[data-sort]").forEach((x) => x.classList.toggle("on", x === b));
      draw();
    }),
  );
  const toggle = (t: HTMLElement) => {
    const art = t.closest<HTMLElement>(".c-row");
    if (!art || !t.closest(".c-main")) return;
    const id = art.dataset.id!;
    state.open.has(id) ? state.open.delete(id) : state.open.add(id);
    draw();
  };
  el.addEventListener("click", (e) => toggle(e.target as HTMLElement));
  el.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && (e.target as HTMLElement).classList.contains("c-main")) {
      e.preventDefault();
      toggle(e.target as HTMLElement);
    }
  });
  if (focus) el.querySelector(`[data-id="${CSS.escape(focus)}"]`)?.scrollIntoView({ block: "start" });
}
