// Every component in one page, in the chosen language: the reference for design
// reviews and the page the accessibility test walks (#/kit).
import { Download, FilePlus2, Trash2 } from "lucide-preact";
import { Button } from "../components/Button";
import { Field } from "../components/Field";
import { Kbd, Mark, type LineState } from "../components/Mark";
import { Menu } from "../components/Menu";
import { TopBar } from "../components/TopBar";
import { t } from "../lib/i18n";
import "./Kit.css";

const STATES: LineState[] = ["check", "kept", "fixed", "added", "removed", "inherited"];
const SWATCHES = ["paper", "surface", "sunk", "rule", "ink", "ink-2", "ink-3", "check", "kept", "fixed", "danger"];

export function Kit() {
  return (
    <>
      <TopBar trail={<span class="here">{t("Components")}</span>} />
      <main id="main" tabIndex={-1} class="page kit">
        <h1>{t("Components")}</h1>

        <section>
          <h2>{t("Colours")}</h2>
          <ul class="swatches">
            {SWATCHES.map((name) => (
              <li>
                <span class={`swatch sw-${name}`} />
                <span class="mono xs">--{name}</span>
              </li>
            ))}
          </ul>
        </section>

        <section>
          <h2>{t("Type")}</h2>
          <p class="type-xl">Lot 05, menuiseries extérieures</p>
          <p>Fenêtres et portes-fenêtres en PVC, ouvrant à la française et oscillo-battant.</p>
          <p class="small muted">Uw ≤ 1,3 W/m².K, Sw ≥ 0,40, RAL 9016</p>
          <p class="mono">4/16/4 FE argon</p>
        </section>

        <section>
          <h2>{t("Buttons")}</h2>
          <div class="row">
            <Button variant="primary" icon={<FilePlus2 />}>{t("Add a CCTP")}</Button>
            <Button>{t("Open")}</Button>
            <Button variant="ghost">{t("About this analysis")}</Button>
            <Button variant="danger" icon={<Trash2 />}>{t("Delete")}</Button>
            <Button disabled>{t("Open")}</Button>
            <Menu
              variant="primary"
              icon={<Download />}
              label={t("Export")}
              items={[
                { label: t("Recap (.xlsx)"), hint: t("One column per joinery item, each value with its page"), onSelect: () => undefined },
                { label: "CSV", hint: t("For another tool"), onSelect: () => undefined },
              ]}
            />
          </div>
        </section>

        <section>
          <h2>{t("Line states")}</h2>
          <div class="row">
            {STATES.map((s) => (
              <Mark state={s} />
            ))}
          </div>
          <div class="row">
            <span class="small">{t("Keys")}</span> <Kbd keys="K" /> <Kbd keys="C" /> <Kbd keys="X" /> <Kbd keys="↓" /> <Kbd keys="Entrée" />
          </div>
        </section>

        <section class="narrow">
          <h2>{t("Fields")}</h2>
          <Field label={t("Your key")} type="password" hint={t("Ask this server's administrator for it. It stays in this browser until you sign out.")} />
          <Field label={t("Your key")} type="password" error={t("This key is not valid on this server")} />
        </section>

        <section>
          <h2>{t("Table")}</h2>
          <table class="grid">
            <thead>
              <tr>
                <th scope="col">{t("Field")}</th>
                <th scope="col">{t("Value")}</th>
                <th scope="col">{t("Source")}</th>
                <th scope="col">{t("State")}</th>
              </tr>
            </thead>
            <tbody>
              <tr><td>Uw</td><td>≤ 1,3 W/m².K</td><td class="small">art. 2.3, p. 15</td><td><Mark state="kept" /></td></tr>
              <tr><td>Coloris</td><td>gris anthracite RAL 7016 sablé</td><td class="small">art. 3.1, p. 18</td><td><Mark state="check" /></td></tr>
              <tr><td>Vitrage</td><td>44.2 feuilleté</td><td class="small">art. 2.4, p. 16</td><td><Mark state="fixed" /></td></tr>
            </tbody>
          </table>
        </section>
      </main>
    </>
  );
}
