import "./style.css";
import { championView, championsView } from "./champions";
import { compsView } from "./comps";
import type { Data } from "./types";
import { bindTooltips, championTip, esc, filterBar, footer, navbar } from "./ui";

const app = document.getElementById("app")!;
const compact = new URLSearchParams(location.search).get("mode") === "compact";
document.documentElement.dataset.mode = compact ? "compact" : "full";

async function load(): Promise<Data> {
  const get = (n: string) =>
    fetch(`./data/${n}.json`).then((r) => {
      if (!r.ok) throw new Error(`${n}.json ${r.status}`);
      return r.json();
    });
  const [meta, comps, champions, traits, items] = await Promise.all(
    ["meta", "comps", "champions", "traits", "items"].map(get),
  );
  return { meta, comps, champions, traits, items };
}

function tipContent(d: Data) {
  return (key: string) => {
    // key = "<comp id>::<champion id>" 또는 "<champion id>"
    const [compId, unitId] = key.includes("::") ? key.split("::") : ["", key];
    const comp = d.comps.find((c) => c.id === compId);
    const deckItems = comp?.board.units.find((u) => u.id === unitId)?.items;
    return championTip(d, unitId, deckItems);
  };
}

function render(d: Data) {
  const h = location.hash || "#/comps";
  const [, route = "comps", arg] = h.match(/^#\/([^/]+)\/?(.*)$/) ?? [];
  const key = route === "champion" ? "champions" : route;
  app.innerHTML = `${navbar(key)}${filterBar(d.meta)}<main id="view"></main>${footer(d.meta)}`;
  const view = document.getElementById("view")!;
  const id = arg ? decodeURIComponent(arg) : undefined;
  switch (route) {
    case "champions":
      championsView(d, view);
      break;
    case "champion":
      championView(d, view, id ?? "");
      break;
    case "items":
    case "traits":
      view.innerHTML = `<div class="soon"><h1>${route === "items" ? "아이템" : "특성"}</h1><p>준비 중입니다.</p></div>`;
      break;
    default:
      compsView(d, view, compact && !id, id);
  }
  document.title = `TFT Meta KR · 시즌 ${d.meta.set}`;
  if (!arg) window.scrollTo(0, 0);
}

load()
  .then((d) => {
    bindTooltips(document.body, tipContent(d));
    render(d);
    window.addEventListener("hashchange", () => render(d));
  })
  .catch((e) => {
    app.innerHTML = `<p class="error">데이터를 불러오지 못했습니다: ${esc(String(e))}</p>`;
  });
