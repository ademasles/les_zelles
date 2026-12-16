// The source of the value picked: its page with the passage marked when the CCTP has
// pages, and always the passage's text, so it can be read, searched and copied.
import type { ComponentChildren } from "preact";
import { useEffect, useState } from "preact/hooks";
import { ExternalLink, FileText, X } from "lucide-preact";
import { fileUrl, tenders, type Chunk } from "../lib/api";
import { t } from "../lib/i18n";
import { showSource, source } from "../lib/source";
import "./SourcePane.css";

/** ``text`` with ``part`` marked where it first appears, ignoring case and spacing. */
function marked(text: string, part: string, cls: string, inner?: (s: string) => ComponentChildren) {
  const flat = (s: string) => s.toLowerCase().replace(/\s+/g, " ");
  const at = part ? flat(text).indexOf(flat(part).trim()) : -1;
  if (at < 0) return [text];
  const end = at + flat(part).trim().length;
  const found = text.slice(at, end);
  return [text.slice(0, at), <mark class={cls}>{inner ? inner(found) : found}</mark>, text.slice(end)];
}

export function SourcePane({ id, paginated }: { id: string; paginated: boolean }) {
  const picked = source.value;
  const [chunk, setChunk] = useState<Chunk | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setChunk(null);
    setFailed(false);
    if (!picked) return;
    let live = true;
    tenders.chunk(id, picked.chunk_id).then(
      (c) => live && setChunk(c),
      () => live && setFailed(true),
    );
    return () => {
      live = false;
    };
  }, [id, picked?.chunk_id]);

  useEffect(() => () => showSource(null), [id]);

  if (!picked) {
    return (
      <>
        <div class="source-head small">
          <FileText aria-hidden="true" />
          <span>{t("Source")}</span>
        </div>
        <p class="muted small source-empty">{t("Pick a value to see the passage it comes from, on its page.")}</p>
      </>
    );
  }

  const page = picked.page ?? chunk?.page_start ?? null;
  const image =
    paginated && page != null
      ? `${fileUrl(id, `pages/${page}.png`)}?chunk_id=${encodeURIComponent(picked.chunk_id)}&quote=${encodeURIComponent(picked.quote.slice(0, 200))}`
      : null;
  const strong = (s: string) => marked(s, picked.value, "source-value");

  return (
    <div class="source">
      <div class="source-head small">
        <FileText aria-hidden="true" />
        <h2 class="source-where clip" title={picked.where}>{picked.where}</h2>
        {page != null && <span class="faint">{t("p. {n}", { n: page })}</span>}
        <button type="button" class="icon-btn" aria-label={t("Close the source")} title={t("Close the source")} onClick={() => showSource(null)}>
          <X />
        </button>
      </div>
      {chunk && chunk.section_path.length > 0 && (
        <p class="source-path small muted">{chunk.section_path.join(" › ")}</p>
      )}
      {image && (
        <figure class="source-page">
          <img src={image} alt={t("Page {n} of the CCTP, the passage marked", { n: page! })} loading="lazy" />
          <figcaption class="small">
            <a href={image} target="_blank" rel="noopener">
              {t("Open the page at full size")} <ExternalLink aria-hidden="true" />
            </a>
          </figcaption>
        </figure>
      )}
      <div class="source-text">
        <h3 class="small muted">{t("The passage")}</h3>
        {failed ? (
          <p class="small muted">{t("The passage could not be loaded.")}</p>
        ) : chunk ? (
          <p class="source-passage">{marked(chunk.text, picked.quote, "source-quote", strong)}</p>
        ) : (
          <p class="source-passage">{strong(picked.quote)}</p>
        )}
      </div>
    </div>
  );
}
