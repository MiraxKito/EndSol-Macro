import { useState } from "react";
import AuraNameInput from "./AuraNameInput";
import { nameKey } from "../utils/auraSuggestions";
import { useT } from "../i18n";
import "./AuraListEditor.css";

function splitNames(value: string) {
    const names = new Map<string, string>();
    for (const raw of String(value || "").split(/[,\r\n]+/)) {
        const name = raw.trim();
        if (name && !names.has(nameKey(name))) names.set(nameKey(name), name);
    }
    return [...names.values()];
}

type Props = {
    id: string;
    title: string;
    note: string;
    value: string;
    onChange: (value: string) => void;
};

export default function AuraListEditor({ id, title, note, value, onChange }: Props) {
    const t = useT();
    const [draft, setDraft] = useState("");
    const rows = splitNames(value);
    const add = (input: string) => {
        const merged = splitNames([...rows, ...splitNames(input)].join(", "));
        if (merged.length !== rows.length) onChange(merged.join(", "));
        setDraft("");
    };
    const remove = (name: string) => onChange(rows.filter(row => nameKey(row) !== nameKey(name)).join(", "));

    return <section className="aura-list-editor" aria-labelledby={id + "-label"}>
        <div className="aura-list-heading">
            <label htmlFor={id} id={id + "-label"} className="form-label">{t(title)}</label>
            <span className="aura-list-count" aria-label={t("Selected auras")}>{rows.length}</span>
        </div>
        <div className="aura-list-search">
            <AuraNameInput id={id} className="form-input" value={draft} onValueChange={setDraft}
                excluded={rows} onSuggestionSelect={add} onEnter={add}
                placeholder={t("Search auras or paste names")} aria-describedby={id + "-note"} />
            <button type="button" className="btn btn-accent" disabled={!draft.trim()} onClick={() => add(draft)}>{t("Add aura")}</button>
        </div>
        <div className="aura-list-table-wrap">
            {rows.length ? <table className="aura-list-table" aria-label={t(title)}>
                <tbody>{rows.map(name => <tr key={nameKey(name)}>
                    <td data-no-i18n>{name}</td>
                    <td><button type="button" className="aura-list-remove" onClick={() => remove(name)}
                        aria-label={t("Remove aura") + ": " + name} title={t("Remove aura")}><span aria-hidden="true">×</span></button></td>
                </tr>)}</tbody>
            </table> : <div className="aura-list-empty">{t("No auras selected")}</div>}
        </div>
        <small id={id + "-note"} className="aura-list-note">{t(note)}</small>
    </section>;
}
