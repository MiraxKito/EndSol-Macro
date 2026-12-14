import { useEffect, useState } from "react";
import ToggleSwitch from "../components/ToggleSwitch";
import { useConfig } from "../contexts/ConfigContext";
import { useT } from "../i18n";

type Category = "gear" | "aura" | "item";
const categories: Category[] = ["gear", "aura", "item"];
const labels = { gear: "Gear", aura: "Aura", item: "Item" } as const;

export default function JakeCraftPage({ active = true }: { active?: boolean }) {
    const t = useT();
    const { config, saveConfig } = useConfig();
    const [recipes, setRecipes] = useState<Record<Category, string[]> | null>(null);
    const [error, setError] = useState(false);
    const hasConfig = config !== null;

    useEffect(() => {
        if (!active || !hasConfig || recipes) return;
        let mounted = true;
        setError(false);
        (async () => {
            try {
                const list = await window.pywebview?.api.get_jake_recipes();
                if (mounted) {
                    if (list && categories.every(value => Array.isArray(list[value]))) setRecipes(list);
                    else setError(true);
                }
            } catch {
                if (mounted) setError(true);
            }
        })();
        return () => { mounted = false; };
    }, [active, hasConfig, recipes]);

    if (!config) return null;
    const category: Category = categories.includes(config.jake_craft_category) ? config.jake_craft_category : "gear";
    const recipe = String(config.jake_craft_recipe || "");
    const mode = config.jake_craft_mode === "full" ? "full" : "scheduled";
    const enabled = !!config.enable_jake_craft;
    const conflicting = mode === "full" && (config.fishing_mode
        || (config.enable_potion_crafting && config.potion_occupancy !== "partial"));
    const update = (changes: Record<string, unknown>) => void saveConfig({ ...config, ...changes });

    return (
        <div className="animate-fade-in">
            <div className="page-header">
                <h2>{t("Auto Jake Craft")}</h2>
                <p>{t("Craft at Jake's Workshop or add ingredients on a schedule.")}</p>
            </div>
            <div className="card">
                <ToggleSwitch label={t("Enable Auto Jake Craft")} checked={enabled}
                    onChange={value => update({ enable_jake_craft: value })} />
                {enabled && <>
                    <div className="form-group">
                        <label className="form-label" htmlFor="jake-mode">{t("Crafting mode")}</label>
                        <select className="form-input" id="jake-mode" value={mode}
                            onChange={event => update({ jake_craft_mode: event.target.value })}>
                            <option value="scheduled">{t("Scheduled")}</option>
                            <option value="full">{t("Full busy")}</option>
                        </select>
                        <div className="form-hint">{mode === "full"
                            ? t("Stand near Jake with his workshop closed. Full busy resumes at the workshop after reconnecting and pauses merchant trips.")
                            : t("Adds ingredients once per interval and returns to spawn. During fishing it waits for a closed catch result or a completed sale.")}</div>
                        {conflicting && <div className="form-hint">{t("Full busy waits while Fishing Mode or full-time Potion Crafting is enabled.")}</div>}
                    </div>
                    {mode === "scheduled" && <div className="form-group">
                        <label className="form-label" htmlFor="jake-interval">{t("Crafting interval (minutes)")}</label>
                        <input className="form-input" id="jake-interval" type="number" min={1} max={1440}
                            key={config.jake_craft_interval_min}
                            defaultValue={config.jake_craft_interval_min ?? 60}
                            onBlur={event => {
                                const interval = Math.min(1440, Math.max(1, Math.round(event.currentTarget.valueAsNumber || 60)));
                                event.currentTarget.value = String(interval);
                                update({ jake_craft_interval_min: interval });
                            }} />
                    </div>}
                    <div className="form-group">
                        <label className="form-label" htmlFor="jake-category">{t("Workshop tab")}</label>
                        <select className="form-input" id="jake-category" value={category}
                            onChange={event => update({ jake_craft_category: event.target.value, jake_craft_recipe: "" })}>
                            {categories.map(value => <option key={value} value={value}>{t(labels[value])}</option>)}
                        </select>
                    </div>
                    <div className="form-group">
                        <label className="form-label" htmlFor="jake-recipe">{t("Workshop recipe")}</label>
                        <select className="form-input" id="jake-recipe" value={recipe} disabled={!recipes}
                            onChange={event => update({ jake_craft_recipe: event.target.value })}>
                            <option value="">{t("Select a recipe")}</option>
                            {recipes?.[category].map(name => <option key={name}>{name}</option>)}
                        </select>
                        {error && <div className="form-hint" role="alert">{t("Could not load the workshop recipes.")}</div>}
                    </div>
                    {mode === "scheduled" && <p className="form-hint">{t("Auto Jake Craft uses the built-in route unless you enable a custom route for Jake's Workshop.")}</p>}
                    {recipes && !recipe && <div className="form-hint">{t("Select a recipe before starting the macro.")}</div>}
                </>}
            </div>
        </div>
    );
}
