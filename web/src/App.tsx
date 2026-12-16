import { useEffect } from "preact/hooks";
import { lang, setLanguage } from "./lib/i18n";
import { PRODUCT } from "./lib/product";
import { route } from "./lib/router";
import { auth, info, resume } from "./lib/session";
import { Kit } from "./screens/Kit";
import { People } from "./screens/People";
import { SignIn } from "./screens/SignIn";
import { Tenders } from "./screens/Tenders";
import { Workspace } from "./screens/Workspace";

export function App() {
  useEffect(() => {
    void setLanguage(lang.value, false).catch(() => undefined);
    void resume();
  }, []);

  // the server's language is the default until the person picks one
  useEffect(() => {
    if (info.value && !localStorage.getItem("zeal_lang")) void setLanguage(info.value.lang, false);
  }, [info.value]);

  // the tab says what the tool is, in the chosen language
  useEffect(() => {
    document.title = PRODUCT;
  }, [lang.value]);

  const a = auth.value;
  if (a.state === "checking") return <div class="boot" aria-busy="true" />;
  if (a.state === "out") return <SignIn />;
  const r = route.value;
  if (r.name === "tender") return <Workspace id={r.id} step={r.step} />;
  if (r.name === "kit") return <Kit />;
  if (r.name === "people") return <People />;
  return <Tenders />;
}
