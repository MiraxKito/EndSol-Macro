import { useId, useLayoutEffect, useRef, useState } from "react";
import type { CSSProperties, InputHTMLAttributes } from "react";
import { createPortal } from "react-dom";
import { useAuraNames } from "../hooks/useAuraNames";
import { auraToken, completeAura, matchingAuras } from "../utils/auraSuggestions";

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange" | "defaultValue"> & {
    value: string;
    onValueChange: (value: string) => void;
    csv?: boolean;
    excluded?: readonly string[];
    onSuggestionSelect?: (name: string) => void;
    onEnter?: (value: string) => void;
};

export default function AuraNameInput({ value, onValueChange, csv = false, excluded, onSuggestionSelect, onEnter, ...props }: Props) {
    const id = useId();
    const input = useRef<HTMLInputElement>(null);
    const list = useRef<HTMLDivElement>(null);
    const [open, setOpen] = useState(false);
    const [caret, setCaret] = useState(0);
    const [highlight, setHighlight] = useState(-1);
    const [position, setPosition] = useState<CSSProperties | null>(null);
    const names = useAuraNames(open);
    const token = auraToken(value, caret, csv);
    const options = open ? matchingAuras(names, token, excluded) : [];
    const show = !!options.length && !props.disabled && !props.readOnly;

    // The panel scrolls inside its own viewport. A dropdown inside a card can get clipped.
    useLayoutEffect(() => {
        if (!show) return;
        function align() {
            const rect = input.current?.getBoundingClientRect();
            if (!rect || !rect.width || rect.bottom < 0 || rect.top > window.innerHeight) {
                setPosition(null);
                return;
            }
            const below = window.innerHeight - rect.bottom;
            const above = below < 204 && rect.top > below;
            const width = Math.min(Math.max(rect.width, 240), window.innerWidth - 16);
            setPosition({
                position: "fixed", zIndex: 10000, width,
                maxHeight: Math.min(256, Math.max(0, (above ? rect.top : below) - 12)),
                left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
                ...(above ? { bottom: window.innerHeight - rect.top + 4 } : { top: rect.bottom + 4 }),
            });
        }
        align();
        const onScroll = (event: Event) => { if (event.target !== list.current) align(); };
        window.addEventListener("resize", align);
        window.addEventListener("scroll", onScroll, true);
        return () => {
            window.removeEventListener("resize", align);
            window.removeEventListener("scroll", onScroll, true);
        };
    }, [show]);

    useLayoutEffect(() => {
        if (show && highlight >= 0) list.current?.children[highlight]?.scrollIntoView({ block: "nearest" });
    }, [highlight, show]);

    function edit(field: HTMLInputElement) {
        setCaret(field.selectionStart ?? field.value.length);
        setHighlight(-1);
        setOpen(true);
    }

    function choose(name: string) {
        if (onSuggestionSelect) {
            onSuggestionSelect(name);
            setOpen(false);
            setHighlight(-1);
            return;
        }
        const next = completeAura(token, name);
        onValueChange(next.value);
        setOpen(false);
        setHighlight(-1);
        requestAnimationFrame(() => input.current?.setSelectionRange(next.caret, next.caret));
    }

    return <>
        <input {...props} ref={input} value={value} autoComplete="off" spellCheck={false}
            role="combobox" aria-autocomplete="list" aria-expanded={show && !!position}
            aria-controls={show ? id : undefined}
            aria-activedescendant={show && options[highlight] ? id + "-" + highlight : undefined}
            onChange={(event) => {
                edit(event.currentTarget);
                onValueChange(event.currentTarget.value);
            }}
            onFocus={(event) => { props.onFocus?.(event); edit(event.currentTarget); }}
            onClick={(event) => { props.onClick?.(event); edit(event.currentTarget); }}
            onSelect={(event) => {
                props.onSelect?.(event);
                setCaret(event.currentTarget.selectionStart ?? value.length);
            }}
            onBlur={(event) => { setOpen(false); props.onBlur?.(event); }}
            onKeyDown={(event) => {
                props.onKeyDown?.(event);
                if (event.defaultPrevented || event.nativeEvent.isComposing) return;
                if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                    if (!open) { edit(event.currentTarget); event.preventDefault(); return; }
                    if (!show) return;
                    const count = options.length;
                    setHighlight(event.key === "ArrowDown" ? (highlight + 1) % count :
                        (highlight < 0 ? count - 1 : (highlight + count - 1) % count));
                } else if (event.key === "Escape" && show) {
                    setOpen(false);
                    event.stopPropagation();
                } else if (event.key === "Enter" && show && (options[highlight] || onSuggestionSelect)) {
                    choose(options[highlight] || options[0]);
                } else if (event.key === "Enter" && onEnter) {
                    onEnter(value);
                    setOpen(false);
                } else return;
                event.preventDefault();
            }}
        />
        {show && position && createPortal(
            <div data-no-i18n ref={list} id={id} role="listbox" style={{
                ...position, overflowY: "auto", overscrollBehavior: "contain",
                background: "var(--bg-input)", border: "1px solid var(--border-hover)",
                boxShadow: "0 6px 16px #0005", padding: 3,
            }}>
                {options.map((name, i) => <div role="option" aria-selected={highlight === i} key={name}
                    id={id + "-" + i} onMouseDown={event => event.preventDefault()}
                    onMouseEnter={() => setHighlight(i)} onClick={() => choose(name)}
                    style={{
                        cursor: "pointer", padding: "7px 10px", fontSize: 13, overflowWrap: "anywhere",
                        background: i === highlight ? "var(--accent-glow)" : "transparent",
                        color: i === highlight ? "var(--accent-text)" : "var(--text-primary)",
                    }}>{name}</div>)}
            </div>, document.body)}
    </>;
}
