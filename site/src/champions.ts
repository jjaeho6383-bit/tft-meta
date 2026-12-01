import type { Acc, BuildRow, Builds, Champion, Data } from "./types";
import { esc, img, itemIcon, num, pct, portrait, tierClass, tierOf } from "./ui";

/* ---------------------------------------------------------------- 목록 */
const listState = { sort: "avg" as "avg" | "pick" | "name", q: "" };

export function championsView(d: Data, el: HTMLElement) {
  const draw = () => {
    const q = listState.q.trim().toLowerCase();
    const ids = Object.keys(d.champions).filter((id) => {
      const c = d.champions[id];
      return !q || c.name.toLowerCase().includes(q) ||
        c.traits.some((t) => (d.traits[t]?.name ?? "").toLowerCase().includes(q));
    });
    const cmp = (a: string, b: string) => {
      const x = d.champions[a], y = d.champions[b];
      if (listState.sort === "name") return x.name.localeCompare(y.name, "ko");
      if (listState.sort === "pick") return y.pick - x.pick;
      return (x.avg ?? 9) - (y.avg ?? 9);
    };
    const groups = [1, 2, 3, 4, 5].map((cost) => {
      const g = ids.filter((id) => d.champions[id].cost === cost).sort(cmp);
      if (!g.length) return "";
      return `<section class="cost-group"><h3><span class="cost-dot c${cost}"></span>${cost}코스트 <small>${g.length}</small></h3>
        <div class="champ-grid">${g.map((id) => card(d, id)).join("")}</div></section>`;
    });
    el.querySelector("#champ-list")!.innerHTML = groups.join("") || `<p class="empty">검색 결과가 없습니다.</p>`;
  };
  el.innerHTML = `<div class="toolbar">
      <h1>챔피언 <small>${Object.keys(d.champions).length}명</small></h1>
      <input id="q" type="search" placeholder="챔피언·특성 검색" value="${esc(listState.q)}" aria-label="챔피언·특성 검색">
      <div class="seg" role="group" aria-label="정렬">
        ${(["avg", "pick", "name"] as const).map((k) => `<button data-sort="${k}" class="${listState.sort === k ? "on" : ""}">${{ avg: "평균 등수", pick: "픽률", name: "이름" }[k]}</button>`).join("")}
      </div></div><div id="champ-list"></div>`;
  draw();
  el.querySelector<HTMLInputElement>("#q")!.addEventListener("input", (e) => {
    listState.q = (e.target as HTMLInputElement).value;
    draw();
  });
  el.querySelectorAll<HTMLButtonElement>("[data-sort]").forEach((b) =>
    b.addEventListener("click", () => {
      listState.sort = b.dataset.sort as typeof listState.sort;
      el.querySelectorAll("[data-sort]").forEach((x) => x.classList.toggle("on", x === b));
      draw();
    }),
  );
}

function card(d: Data, id: string) {
  const c = d.champions[id];
  const t = c.avg != null ? tierOf(c.avg, d.meta.rules.tier_cuts, d.meta.rules.tier_rest) : null;
  return `<a class="champ-card" href="#/champion/${encodeURIComponent(id)}">
    ${portrait(d, id, { size: 56, name: false })}
    <div><b>${esc(c.name)}</b>
      <span class="${tierClass(t)}-text">${num(c.avg)}</span><small>픽률 ${num(c.pick)}</small></div></a>`;
}

/* ---------------------------------------------------------------- 상세 */
const detailState = { tab: "builds" as "builds" | "items", star: "all", include: [] as string[] };

function agg(row: BuildRow, star: string): Acc {
  return row.s[star] ?? [0, 0, 0, 0];
}

function baseline(c: Champion, star: string) {
  return star === "all" ? c.avg ?? 0 : c.by_star[star]?.avg ?? c.avg ?? 0;
}

function buildTier(delta: number, d: Data) {
  return tierOf(delta, d.meta.rules.build_tier_cuts, "D");
}

interface Row { items: string[]; games: number; avg: number; delta: number; win: number; freq: number; tier: string }

function rows(d: Data, c: Champion, list: BuildRow[], star: string, include: string[]) {
  const base = baseline(c, star);
  const champGames = star === "all" ? c.games : c.by_star[star]?.games ?? 0;
  const out: Row[] = [];
  let hidden = 0;
  for (const r of list) {
    if (include.length && !include.every((i) => r.items.includes(i))) continue;
    const [g, sum, wins] = agg(r, star);
    if (!g) continue;
    if (g < d.meta.rules.build_min_games) {
      hidden++;
      continue;
    }
    const avg = sum / g;
    out.push({ items: r.items, games: g, avg, delta: avg - base, win: wins / g, freq: champGames ? g / champGames : 0,
      tier: buildTier(avg - base, d) });
  }
  return { out, hidden };
}

function deltaCell(x: number) {
  const cls = x <= -0.05 ? "good" : x >= 0.05 ? "bad" : "";
  return `<span class="delta ${cls}">${x > 0 ? "+" : ""}${x.toFixed(2)}</span>`;
}

function table(d: Data, rs: Row[], hidden: number, kind: "builds" | "items") {
  if (!rs.length) return `<p class="empty">조건에 맞는 ${kind === "builds" ? "빌드" : "아이템"}가 없습니다${hidden ? ` (표본 부족 ${hidden}개)` : ""}.</p>`;
  return `<table class="btable"><thead><tr>
      <th>${kind === "builds" ? "빌드" : "아이템"}</th><th>티어</th><th>평균 등수</th>
      <th title="빌드 평균 − 챔피언 평균 (낮을수록 좋음)">등수 변화</th><th>1등률</th><th>빈도</th></tr></thead>
    <tbody>${rs.map((r) => `<tr>
      <td class="b-items">${r.items.map((i) => itemIcon(d, i)).join("")}${kind === "items" ? `<span>${esc(d.items[r.items[0]]?.name ?? r.items[0])}</span>` : ""}</td>
      <td><span class="tier-badge xs ${tierClass(r.tier)}">${r.tier}</span></td>
      <td>${num(r.avg)}</td><td>${deltaCell(r.delta)}</td><td>${pct(r.win)}</td>
      <td>${r.games.toLocaleString()} <small>${pct(r.freq)}</small></td></tr>`).join("")}</tbody></table>
    ${hidden ? `<p class="note">표본 부족 ${hidden}개 (${d.meta.rules.build_min_games}판 미만)는 표에서 숨김</p>` : ""}`;
}

function topCards(d: Data, rs: Row[], n: number) {
  return [...rs].sort((a, b) => a.avg - b.avg || b.games - a.games).slice(0, n)
    .map((r) => `<div class="top-card">
      <div class="b-items">${r.items.map((i) => itemIcon(d, i, "item lg")).join("")}</div>
      <div class="tc-stats"><b>${num(r.avg)}</b>${deltaCell(r.delta)}<small>${r.games.toLocaleString()}판 · ${pct(r.freq, 0)}</small></div>
    </div>`).join("") || `<p class="note">${d.meta.rules.build_min_games}판 이상인 항목이 없습니다.</p>`;
}

export async function championView(d: Data, el: HTMLElement, id: string) {
  const c = d.champions[id];
  if (!c) {
    el.innerHTML = `<p class="empty">챔피언을 찾을 수 없습니다.</p>`;
    return;
  }
  detailState.include = [];
  const res = await fetch(`./data/champion_builds/${encodeURIComponent(id)}.json`);
  const b: Builds = res.ok ? await res.json() : { id, exclude_emblem: false, builds: [], items: [] };
  const t = c.avg != null ? tierOf(c.avg, d.meta.rules.tier_cuts, d.meta.rules.tier_rest) : null;
  const traits = c.traits.map((tid) => `<span class="trait-name"><img src="${img.trait(tid)}" alt="" width="16" height="16">${esc(d.traits[tid]?.name ?? tid)}</span>`).join("");
  const lv = Object.entries(c.level_dist);

  el.innerHTML = `<a class="back" href="#/champions">← 챔피언</a>
  <div class="champ-page">
    <aside class="panel left">
      <div class="ch-head">${portrait(d, id, { size: 88, name: false })}
        <div><h1>${esc(c.name)}</h1><span class="cost-label c${c.cost}">${c.cost}코스트</span><div class="ch-traits">${traits}</div></div></div>
      <div class="ab">
        <div class="ab-head"><b>${esc(c.ability.name || "스킬")}</b>
          ${c.ability.mana != null ? `<span class="mana">마나 ${c.ability.initial_mana ?? 0} / ${c.ability.mana}</span>` : ""}</div>
        <p>${c.ability.desc ? esc(c.ability.desc).replace(/\n+/g, "<br>") : "<i>설명 없음</i>"}</p>
        ${c.ability.values_missing ? `<p class="note">? 표시는 Community Dragon 데이터에 수치가 없는 값입니다.</p>` : ""}
      </div>
      <div class="kv"><div><span>평균 등수</span><b class="${tierClass(t)}-text">${num(c.avg)}</b></div>
        <div><span>픽률</span><b>${num(c.pick)}</b></div><div><span>top4</span><b>${pct(c.top4)}</b></div>
        <div><span>1등</span><b>${pct(c.win)}</b></div><div><span>표본</span><b>${c.games.toLocaleString()}</b></div></div>
      <h4>성급별 성적</h4>
      <table class="mini"><thead><tr><th>성급</th><th>판수</th><th>평균</th><th>top4</th></tr></thead><tbody>
        ${["1", "2", "3"].map((s) => { const p = c.by_star[s]; return `<tr><td>${"★".repeat(+s)}</td><td>${p?.games ?? 0}</td><td>${num(p?.avg)}</td><td>${pct(p?.top4)}</td></tr>`; }).join("")}
      </tbody></table>
      <h4>레벨 분포</h4>
      ${lv.map(([k, v]) => `<div class="bar"><span class="bl">${k}레벨</span><span class="track"><span class="fill" style="width:${v * 100}%"></span></span><span class="bv">${pct(v)}</span></div>`).join("")}
    </aside>
    <div class="right">
      <div class="tops">
        <section class="panel"><h3>성적 좋은 빌드</h3><div id="top-builds" class="top-list"></div></section>
        <section class="panel"><h3>성적 좋은 아이템</h3><div id="top-items" class="top-list items"></div></section>
      </div>
      <section class="panel">
        <div class="tabbar">
          <button data-tab="builds">빌드</button><button data-tab="items">아이템</button>
          <div class="seg sm" role="group" aria-label="성급">${["all", "1", "2", "3"].map((s) => `<button data-star="${s}">${s === "all" ? "전체" : "★".repeat(+s)}</button>`).join("")}</div>
        </div>
        <div class="include"><small>포함 아이템 (최대 2개)</small><div id="inc"></div></div>
        <div id="btable"></div>
      </section>
      <p class="note">"성적 좋은" = ${d.meta.rules.build_min_games}판 이상 중 평균 등수가 낮은 순. 등수 변화 = 빌드 평균 − 챔피언 평균(같은 성급 필터 기준). 빌드 티어는 등수 변화 기준.</p>
    </div>
  </div>`;

  const draw = () => {
    const star = detailState.star;
    const br = rows(d, c, b.builds, star, detailState.include);
    const ir = rows(d, c, b.items, star, detailState.include.slice(0, 1));
    el.querySelector("#top-builds")!.innerHTML = topCards(d, rows(d, c, b.builds, star, []).out, 3);
    el.querySelector("#top-items")!.innerHTML = topCards(d, rows(d, c, b.items, star, []).out, 5);
    const cur = detailState.tab === "builds" ? br : ir;
    el.querySelector("#btable")!.innerHTML = table(d, cur.out, cur.hidden, detailState.tab);
    // 포함 아이템 후보: 단일 아이템 빈도 상위 14
    const cands = [...b.items].sort((x, y) => (agg(y, "all")[0] - agg(x, "all")[0])).slice(0, 14).map((r) => r.items[0]);
    el.querySelector("#inc")!.innerHTML = cands.map((i) =>
      `<button class="inc ${detailState.include.includes(i) ? "on" : ""}" data-inc="${esc(i)}" title="${esc(d.items[i]?.name ?? i)}">${itemIcon(d, i)}</button>`).join("");
    el.querySelectorAll<HTMLButtonElement>("[data-tab]").forEach((x) => x.classList.toggle("on", x.dataset.tab === detailState.tab));
    el.querySelectorAll<HTMLButtonElement>("[data-star]").forEach((x) => x.classList.toggle("on", x.dataset.star === star));
  };
  el.addEventListener("click", (e) => {
    const t = e.target as HTMLElement;
    const tab = t.closest<HTMLElement>("[data-tab]");
    const st = t.closest<HTMLElement>("[data-star]");
    const inc = t.closest<HTMLElement>("[data-inc]");
    if (tab) detailState.tab = tab.dataset.tab as "builds" | "items";
    else if (st) detailState.star = st.dataset.star!;
    else if (inc) {
      const i = inc.dataset.inc!;
      const s = detailState.include;
      detailState.include = s.includes(i) ? s.filter((x) => x !== i) : [...s, i].slice(-2);
    } else return;
    draw();
  });
  draw();
}
