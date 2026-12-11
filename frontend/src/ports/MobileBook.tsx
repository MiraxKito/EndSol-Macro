import { useEffect, useState } from "react";

type BookPage = { rows: { name: string; facts: string[] }[]; total: number; pageSize: number };
type Props = {
  call: <T>(op: string, args?: object) => Promise<T>;
  t: (label: string) => string;
};

const categories = {
  biomes: "Biomes",
  auras: "Auras",
  items: "Items",
  gauntlets: "Gauntlets",
  achievements: "Achievements",
  npcs: "NPCs",
};

export function MobileBook({ call, t }: Props) {
  const [category, setCategory] = useState<keyof typeof categories>("biomes");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<BookPage>();
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      call<BookPage>("book", { category, query, offset }).then(result => {
        if (active) { setPage(result); setError(""); }
      }).catch(reason => {
        if (active) setError(String(reason));
      });
    }, 140);
    return () => { active = false; window.clearTimeout(timer); };
  }, [call, category, query, offset]);

  return <section>
    <h2>Sol's Book</h2>
    <div className="port-row">
      <select aria-label={t("Catalog")} value={category} onChange={event => {
        setCategory(event.target.value as keyof typeof categories); setOffset(0); setPage(undefined);
      }}>
        {Object.entries(categories).map(([id, label]) => <option key={id} value={id}>{t(label)}</option>)}
      </select>
      <input type="search" aria-label={t("Search")} placeholder={t("Search")} value={query} onChange={event => {
        setQuery(event.target.value); setOffset(0); setPage(undefined);
      }} />
    </div>
    {error ? <p role="alert">{error}</p> : !page ? <p role="status">{t("Loading…")}</p> :
      page.rows.map((row, index) => <details key={`${category}-${offset + index}-${row.name}`}>
        <summary>{row.name}</summary>
        {row.facts.map(fact => <p key={fact}>{fact}</p>)}
      </details>)}
    {page && <div className="port-row">
      <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - page.pageSize))}>{t("Previous")}</button>
      <span>{page.total ? `${offset + 1}–${offset + page.rows.length} / ${page.total}` : t("No entries found")}</span>
      <button type="button" disabled={offset + page.pageSize >= page.total} onClick={() => setOffset(offset + page.pageSize)}>{t("Next")}</button>
    </div>}
  </section>;
}
