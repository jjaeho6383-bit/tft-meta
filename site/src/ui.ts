import type { Champion, Data, Meta } from "./types";

export const pct = (x: number | null | undefined, d = 1) => (x == null ? "–" : `${(x * 100).toFixed(d)}%`);
export const num = (x: number | null | undefined, d = 2) => (x == null ? "–" : x.toFixed(d));
export const esc = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

export const img = {
  champ: (id: string) => `./img/champions/${id}.webp`,
  item: (id: string) => `./img/items/${id}.webp`,
  trait: (id: string) => `./img/traits/${id}.webp`,
};

/** 티어 문자 → CSS 클래스 (S/A/B/C/D, 없으면 low) */
export const tierClass = (t: string | null | undefined) => `t-${t ?? "low"}`;

export function tierOf(avg: number, cuts: [string, number][], rest: string) {
  for (const [t, c] of cuts) if (avg <= c) return t;
  return rest;
}

export function stars(n: number) {
  return `<span class="stars s${n}" aria-label="${n}성">${"★".repeat(Math.max(1, Math.min(3, n)))}</span>`;
}

export function itemIcon(d: Data, id: string, cls = "item") {
  const name = d.items[id]?.name ?? id;
  return `<img class="${cls}" src="${img.item(id)}" alt="${esc(name)}" title="${esc(name)}" loading="lazy" width="22" height="22">`;
}

/** 챔피언 초상화 (코스트 테두리). opts.tip 이 있으면 hover 툴팁 대상 */
export function portrait(d: Data, id: string, opts: { size?: number; star?: number; tip?: string; items?: string[]; name?: boolean } = {}) {
  const c: Champion | undefined = d.champions[id];
  const size = opts.size ?? 52;
  const name = c?.name ?? id;
  return `<span class="unit" ${opts.tip ? `data-tip="${esc(opts.tip)}" tabindex="0"` : ""} style="--sz:${size}px">
    ${opts.star ? stars(opts.star) : ""}
    <img class="portrait c${c?.cost ?? 0}" src="${img.champ(id)}" alt="${esc(name)}" loading="lazy" width="${size}" height="${size}">
    ${opts.items?.length ? `<span class="u-items">${opts.items.map((i) => itemIcon(d, i, "item xs")).join("")}</span>` : ""}
    ${opts.name !== false ? `<span class="u-name">${esc(name)}</span>` : ""}
  </span>`;
}

export const STYLE_NAME: Record<number, string> = { 1: "브론즈", 2: "실버", 3: "고유", 4: "골드", 5: "프리즘" };

export function traitChip(d: Data, id: string, units: number, style: number) {
  const t = d.traits[id];
  const name = t?.name ?? id;
  return `<span class="trait st${style}" title="${esc(name)} ${units} (${STYLE_NAME[style] ?? ""})">
    <img src="${img.trait(id)}" alt="" width="16" height="16" loading="lazy"><b>${units}</b></span>`;
}

export function navbar(route: string) {
  const tab = (href: string, label: string, key: string) =>
    `<a href="${href}" class="${route === key ? "on" : ""}">${label}</a>`;
  return `<nav class="nav"><div class="nav-in">
    <a class="logo" href="#/comps">TFT Meta <span>KR</span></a>
    <div class="tabs">
      ${tab("#/comps", "조합", "comps")}${tab("#/champions", "챔피언", "champions")}
      ${tab("#/items", "아이템", "items")}${tab("#/traits", "특성", "traits")}
    </div></div></nav>`;
}

export function filterBar(m: Meta) {
  const t = (s: string) => s.slice(0, 16).replace("T", " ");
  const period = m.window.days ? `최근 ${m.window.days}일` : `${t(m.window.since)} 이후`;
  return `<div class="filters"><div class="f-in">
    <span class="pill"><small>세트</small>${m.set}${m.patch ? ` · 패치 ${esc(m.patch)}` : ""}</span>
    <span class="pill"><small>기간</small>${period}</span>
    <span class="pill"><small>티어</small>${esc(m.tiers_sampled)}</span>
    <span class="pill"><small>큐</small>${esc(m.queue)}</span>
    <span class="pill"><small>분석 경기</small>${m.n_matches.toLocaleString()}</span>
    <span class="pill muted" title="${t(m.window.since)} ~ ${t(m.window.until)} KST"><small>갱신</small>${t(m.generated_at)}</span>
  </div></div>`;
}

export function footer(m: Meta) {
  const cuts = m.rules.tier_cuts.map(([t, v]) => `${t} ≤ ${v}`).join(" · ");
  return `<footer class="foot">
    <p>덱 분류: 메인 캐리(공격 아이템 최다 유닛) 기준. ${esc(m.rules.tie_rule_desc)}. 티어(평균 등수): ${cuts} · ${m.rules.tier_rest} 나머지.
      ${m.rules.min_games}판 미만은 "관찰 중". ± 는 경기 단위 부트스트랩 95% 신뢰구간의 반폭.</p>
    <p>데이터: Riot Games API · 이름/아이콘: Community Dragon. TFT Meta KR 은 Riot Games 와 무관하며 보증을 받지 않았습니다.</p>
  </footer>`;
}

/** 공용 hover 툴팁 — [data-tip] 요소의 HTML 을 보여줌 (content 는 tipContent 콜백으로 생성) */
export function bindTooltips(root: HTMLElement, content: (key: string) => string) {
  let tip = document.getElementById("tip");
  if (!tip) {
    tip = document.createElement("div");
    tip.id = "tip";
    tip.setAttribute("role", "tooltip");
    document.body.appendChild(tip);
  }
  const t = tip;
  const show = (el: HTMLElement) => {
    t.innerHTML = content(el.dataset.tip!);
    t.style.display = "block";
    const r = el.getBoundingClientRect();
    const w = t.offsetWidth, h = t.offsetHeight;
    let x = r.left + r.width / 2 - w / 2;
    x = Math.max(8, Math.min(x, window.innerWidth - w - 8));
    let y = r.top - h - 8;
    if (y < 8) y = r.bottom + 8;
    t.style.left = `${x + window.scrollX}px`;
    t.style.top = `${y + window.scrollY}px`;
  };
  const hide = () => (t.style.display = "none");
  root.addEventListener("mouseover", (e) => {
    const el = (e.target as HTMLElement).closest<HTMLElement>("[data-tip]");
    if (el) show(el);
  });
  root.addEventListener("mouseout", (e) => {
    if ((e.target as HTMLElement).closest("[data-tip]")) hide();
  });
  root.addEventListener("focusin", (e) => {
    const el = (e.target as HTMLElement).closest<HTMLElement>("[data-tip]");
    if (el) show(el);
  });
  root.addEventListener("focusout", hide);
  window.addEventListener("scroll", hide, { passive: true });
}

export function championTip(d: Data, id: string, deckItems?: string[]) {
  const c = d.champions[id];
  if (!c) return esc(id);
  const traits = c.traits.map((t) => d.traits[t]?.name ?? t).join(" · ");
  const desc = c.ability.desc ? esc(c.ability.desc).replace(/\n+/g, "<br>") : "<i>설명 없음</i>";
  return `<div class="tt-head"><img class="portrait c${c.cost}" src="${img.champ(id)}" width="36" height="36" alt="">
      <div><b>${esc(c.name)}</b><small>${c.cost}코스트 · ${esc(traits)}</small></div></div>
    <div class="tt-ab"><b>${esc(c.ability.name || "스킬")}</b>${c.ability.mana != null ? `<small>마나 ${c.ability.initial_mana ?? 0}/${c.ability.mana}</small>` : ""}</div>
    <p class="tt-desc">${desc}</p>
    ${c.ability.values_missing ? `<p class="tt-note">? = Community Dragon 에 수치 없음</p>` : ""}
    ${deckItems?.length ? `<div class="tt-items"><small>이 덱에서 많이 쓴 아이템</small>${deckItems.map((i) => itemIcon(d, i)).join("")}</div>` : ""}`;
}
