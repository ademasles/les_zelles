// Step 3, "Asbestos": the pages of the tender's asbestos surveys to read before pricing,
// their conclusions and every page that finds asbestos in a material the joinery lot
// removes or seals (putty, sealant, sill, shutter box), each with its passage. It never
// says a building holds no asbestos: with no such page found, it says the survey is still
// to be read.
import { useEffect, useState } from "preact/hooks";
import { FileText } from "lucide-preact";
import { tenders, type TenderSurveys } from "../lib/api";
import { count, t } from "../lib/i18n";
import { spans } from "../lib/pages";
import "./Sheet.css";

export function AsbestosStep({ id }: { id: string }) {
  const [found, setFound] = useState<TenderSurveys | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setFound(null);
    tenders
      .asbestos(id)
      .then((surveys) => live && setFound(surveys))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [id]);

  const joinery = found?.pages.filter((p) => p.reason === "joinery") ?? [];
  const conclusions = found?.pages.filter((p) => p.reason === "conclusions") ?? [];

  return (
    <section aria-labelledby="step-title" class="sheet">
      <div class="sheet-head">
        <div>
          <h2 id="step-title">{t("Asbestos")}</h2>
          {found && found.folder && (
            <p class="small muted">
              {count(found.read.length, "{n} survey read", "{n} surveys read")}, {count(joinery.length, "{n} page on joinery materials", "{n} pages on joinery materials")}
            </p>
          )}
        </div>
      </div>

      {error && <p class="notice-error" role="alert">{t(error)}</p>}
      {!found && !error && <p class="muted small coming">{t("Looking through the surveys…")}</p>}

      {found && !found.folder && (
        <p class="muted small coming">
          {t("This tender started from its CCTP alone. Add it again from its whole folder to look through its surveys.")}
        </p>
      )}
      {found && found.folder && found.surveys === 0 && found.read.length === 0 && (
        <p class="small sheet-why">
          {t("The folder holds no asbestos survey. Ask for it before pricing work on existing frames.")}
        </p>
      )}
      {found && found.unread.length > 0 && (
        <p class="small sheet-why">
          {t("No text could be read in: {files}. Read them by hand.", { files: found.unread.join(", ") })}
        </p>
      )}
      {found &&
        Object.entries(found.skipped ?? {}).map(([file, pages]) => (
          <p class="small sheet-why">
            {t(
              pages.length === 1
                ? "In {file}, page {pages} gives no text to trust (an image or a font that cannot be read). Read it by hand."
                : "In {file}, pages {pages} give no text to trust (images or a font that cannot be read). Read them by hand.",
              { file, pages: spans(pages) },
            )}
          </p>
        ))}
      {found && found.read.length > 0 && joinery.length === 0 && (
        <p class="small sheet-why">
          {t("No page found that names a joinery material with asbestos. This is no proof there is none: read the conclusions.")}
        </p>
      )}

      {found && (joinery.length > 0 || conclusions.length > 0) && (
        <dl class="terms">
          {[
            [t("Joinery materials with asbestos found"), joinery] as const,
            [t("Conclusions"), conclusions] as const,
          ]
            .filter(([, pages]) => pages.length)
            .map(([label, pages]) => (
              <div class="term">
                <dt>{label}</dt>
                <dd>
                  <ul class="term-passages">
                    {pages.map((p) => (
                      <li>
                        <blockquote>{p.quote}</blockquote>
                        <p class="small muted">
                          <a href={found.links[p.document]} class="term-file">
                            <FileText aria-hidden="true" />
                            {p.document}
                          </a>
                          {p.page != null && <>, {t("page {n}", { n: p.page })}</>}
                        </p>
                      </li>
                    ))}
                  </ul>
                </dd>
              </div>
            ))}
        </dl>
      )}
    </section>
  );
}
