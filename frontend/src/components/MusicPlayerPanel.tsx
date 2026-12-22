import { useEffect, useMemo, useState } from "react";
import type { CSSProperties, DragEvent } from "react";
import { useMusicPlayer } from "../contexts/MusicPlayerContext";
import type { MusicTrack, RepeatMode } from "../contexts/MusicPlayerContext";
import { useT } from "../i18n";
import "./MusicPlayerPanel.css";

const REPEAT_LABELS: Record<RepeatMode, string> = { off: "No repeat", one: "Repeat one", all: "Repeat all" };

function PlayerGlyph({ kind }: { kind: "play" | "pause" | "close" }) {
    return <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"
        fill={kind === "play" ? "currentColor" : "none"} stroke="currentColor"
        strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d={kind === "play" ? "M9 5l11 7-11 7z" : kind === "pause" ? "M9 5v14m6-14v14" : "M6 6l12 12M18 6L6 18"} />
    </svg>;
}

const fmtTime = (t: number) => {
    if (!Number.isFinite(t) || t < 0) return "0:00";
    const m = Math.floor(t / 60);
    const s = Math.floor(t % 60);
    return `${m}:${String(s).padStart(2, "0")}`;
};

function dropAfter(event: DragEvent<HTMLDivElement>) {
    const row = event.currentTarget.getBoundingClientRect();
    return event.clientY > row.top + row.height / 2;
}

export default function MusicPlayerPanel() {
    const player = useMusicPlayer();
    const t = useT();
    const [filter, setFilter] = useState<"favorites" | "playlist">("favorites");
    const [query, setQuery] = useState("");
    const [draggedId, setDraggedId] = useState<string | null>(null);
    const [dropTarget, setDropTarget] = useState<{ id: string; after: boolean } | null>(null);

    const visible = useMemo<MusicTrack[]>(() => {
        let list = player.tracks;
        if (filter === "playlist") {
            const order = player.settings.playlist;
            list = order
                .map((id) => player.tracks.find((t) => t.id === id))
                .filter(Boolean) as MusicTrack[];
        }
        const q = query.trim().toLowerCase();
        if (q) list = list.filter((t) => t.title.toLowerCase().includes(q) || t.source_name.toLowerCase().includes(q));
        return list;
    }, [player.tracks, player.settings.playlist, filter, query]);

    const { open, setOpen } = player;
    useEffect(() => {
        if (!open) return;
        const close = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
        window.addEventListener("keydown", close);
        return () => window.removeEventListener("keydown", close);
    }, [open, setOpen]);

    if (!player.open) return null;

    const canSeek = Number.isFinite(player.duration) && player.duration > 0;
    const progress = canSeek && Number.isFinite(player.time)
        ? Math.max(0, Math.min(100, (player.time / player.duration) * 100)) : 0;
    const clearDrag = () => {
        setDraggedId(null);
        setDropTarget(null);
    };

    return (
        <div
            onClick={() => player.setOpen(false)}
            style={{ position: "fixed", inset: 0, zIndex: 10000 }}
        >
            <div
                onClick={(e) => e.stopPropagation()}
                className="card music-panel"
                aria-label={t("Music player")}
                style={{
                    position: "absolute", top: 12, right: 12,
                    width: "min(420px, calc(100vw - 24px))",
                    maxHeight: "calc(100vh - 24px)",
                    display: "flex", flexDirection: "column", padding: 0,
                    boxShadow: "0 18px 48px -18px rgba(0,0,0,.9)",
                }}
            >
                <div className="card-header" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "10px 14px" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                        <div className="card-icon">🎵</div>
                        <div style={{ minWidth: 0 }}>
                            <h3 style={{ margin: 0, fontSize: 14 }}>{t("Music player")}</h3>
                            <p style={{ margin: 0, fontSize: 11, color: "var(--text-secondary)" }}>
                                {t("Starred")}: {player.tracks.length} | {t("Playlist")}: {player.settings.playlist.length}
                            </p>
                        </div>
                    </div>
                    <button type="button" className="btn music-close" onClick={() => player.setOpen(false)}
                        title={t("Close")} aria-label={t("Close")}><PlayerGlyph kind="close" /></button>
                </div>

                <div className="music-now">
                    <div className="music-now-main">
                        <button type="button" className="btn music-play" onClick={player.togglePlay}
                            aria-label={t(player.playing ? "Pause" : "Play")} title={t(player.playing ? "Pause" : "Play")}>
                            <PlayerGlyph kind={player.playing ? "pause" : "play"} />
                        </button>
                        <div className="music-now-details">
                            <div className="music-now-title" title={player.current?.title}>
                                {player.current?.title ?? t("Nothing playing")}
                            </div>
                            {player.current?.source_name && <div className="music-now-source" title={player.current.source_name}>
                                {player.current.source_name}
                            </div>}
                        </div>
                    </div>
                    {(player.loading || player.playbackError) && (
                        <p className="music-load-status" role="status">
                            {t(player.loading ? "Loading track…" : player.playbackError === "load"
                                ? "This track could not be loaded. Check your connection and press Play to retry."
                                : "This track could not be played. Press Play to retry.")}
                        </p>
                    )}
                    <input type="range" className="music-seek" min={0} max={100} step={0.1} value={progress}
                        aria-label={t("Seek")} aria-valuetext={fmtTime(player.time)} disabled={!canSeek}
                        onChange={(e) => player.seekTo(e.currentTarget.valueAsNumber / 100)}
                        style={{ "--music-progress": `${progress}%` } as CSSProperties}
                    />
                    <div className="music-times">
                        <span>{fmtTime(player.time)}</span>
                        <span>{canSeek ? fmtTime(player.duration) : "-:--"}</span>
                    </div>
                </div>

                {/* Options */}
                <div style={{ padding: "10px 14px", borderBottom: "1px solid rgba(255,255,255,.08)", display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontSize: 11, color: "var(--text-secondary)" }}>
                    <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        {t("Repeat")}
                        <select
                            className="form-input"
                            value={player.settings.repeat}
                            onChange={(e) => player.setRepeat(e.target.value as RepeatMode)}
                            style={{ fontSize: 11, padding: "3px 6px" }}
                        >
                            {Object.entries(REPEAT_LABELS).map(([value, label]) => (
                                <option key={value} value={value}>{t(label)}</option>
                            ))}
                        </select>
                    </label>
                    <label style={{ display: "flex", alignItems: "center", gap: 6, marginLeft: "auto" }}>
                        {t("Volume")}
                        <input
                            type="range" min={0} max={100} value={Math.round(player.settings.volume * 100)}
                            onChange={(e) => player.setVolume(Number(e.target.value) / 100)}
                            className="music-volume" style={{ width: 78 }}
                        />
                    </label>
                </div>

                <div style={{ padding: "10px 14px", borderBottom: "1px solid rgba(255,255,255,.08)", display: "flex", alignItems: "center", gap: 8, fontSize: 11.5, color: "var(--text-secondary)" }}>
                    <label className="music-autoplay">
                        <span>{t("Play the playlist in the background after the panel starts")}</span>
                        <span className="toggle-switch">
                            <input type="checkbox" role="switch" checked={player.settings.autoplay}
                                onChange={(e) => player.setAutoplay(e.target.checked)} />
                            <span className="toggle-slider" aria-hidden="true" />
                        </span>
                    </label>
                    {player.settings.playlist.length > 0 && (
                        <button className="btn" style={{ marginLeft: "auto", fontSize: 11 }} onClick={player.clearPlaylist}>{t("Clear the playlist")}</button>
                    )}
                </div>

                {/* Filters */}
                <div style={{ padding: "10px 14px", display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    {([["favorites", "Starred"], ["playlist", "Playlist"]] as const).map(([value, label]) => (
                        <button
                            key={value}
                            className="btn"
                            onClick={() => setFilter(value)}
                            aria-pressed={filter === value}
                            style={{
                                fontSize: 11, padding: "3px 10px",
                                borderColor: filter === value ? "var(--accent)" : undefined,
                                color: filter === value ? "var(--accent)" : undefined,
                            }}
                        >
                            {t(label)}
                        </button>
                    ))}
                    <input
                        className="form-input"
                        placeholder={t("Search:")} aria-label={t("Search:")}
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        style={{ flex: "1 1 140px", fontSize: 12, padding: "4px 8px", minWidth: 110 }}
                    />
                </div>

                {/* Tracks */}
                <div onDragLeave={e => {
                    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDropTarget(null);
                }} style={{ overflowY: "auto", padding: "0 8px 10px", minHeight: 110, flex: 1 }}>
                    {visible.length === 0 && (
                        <div className="form-hint" style={{ padding: 12 }}>
                            {t(player.tracks.length === 0
                                ? "No tracks yet. Use the ＋ button in Sol's Book to add one."
                                : "Nothing here.")}
                        </div>
                    )}
                    {visible.map(track => (
                        <div
                            key={track.id}
                            className="music-track-row"
                            data-current={player.currentId === track.id}
                            data-drop={dropTarget?.id === track.id ? (dropTarget.after ? "after" : "before") : undefined}
                            onDragOver={e => {
                                if (!draggedId) return;
                                if (draggedId === track.id) {
                                    setDropTarget(null);
                                    return;
                                }
                                e.preventDefault();
                                e.dataTransfer.dropEffect = "move";
                                const after = dropAfter(e);
                                setDropTarget(target => target?.id === track.id && target.after === after ? target : { id: track.id, after });
                            }}
                            onDrop={e => {
                                if (!draggedId) return;
                                e.preventDefault();
                                player.moveTrack(filter, draggedId, track.id, dropAfter(e));
                                clearDrag();
                            }}
                            style={{
                                opacity: draggedId === track.id ? 0.45 : undefined,
                            }}
                        >
                            <button
                                type="button"
                                className="music-track-name"
                                draggable={visible.length > 1}
                                title={visible.length > 1 ? t("Drag to reorder") : track.title}
                                onClick={() => player.playTrack(track.id)}
                                onDragStart={e => {
                                    e.dataTransfer.effectAllowed = "move";
                                    e.dataTransfer.setData("application/x-endsol-track", track.id);
                                    setDraggedId(track.id);
                                }}
                                onDragEnd={clearDrag}
                            >
                                <span aria-hidden="true" style={{ width: 14, color: player.currentId === track.id ? "var(--accent)" : "var(--text-muted)" }}>
                                    {player.currentId === track.id && player.playing ? "♫" : "•"}
                                </span>
                                <span className="music-track-title">{track.title}</span>
                                <span className="music-track-source">{track.source_name}</span>
                            </button>
                            <button
                                className="btn"
                                title={t(player.inPlaylist(track.id) ? "Remove from the playlist" : "Add to the playlist")}
                                aria-label={t(player.inPlaylist(track.id) ? "Remove from the playlist" : "Add to the playlist")}
                                aria-pressed={!!player.inPlaylist(track.id)}
                                onClick={(e) => { e.stopPropagation(); player.toggleInPlaylist(track.id); }}
                                style={{
                                    padding: "1px 7px", fontSize: 11,
                                    color: player.inPlaylist(track.id) ? "#22c55e" : undefined,
                                }}
                            >
                                {player.inPlaylist(track.id) ? "✓" : "+"}
                            </button>
                            <button
                                className="btn"
                                title={t("Remove")}
                                aria-label={t("Remove")}
                                onClick={(e) => { e.stopPropagation(); player.toggleFavorite(track.id); }}
                                style={{ padding: "1px 7px", fontSize: 12 }}
                            >
                                ✕
                            </button>
                        </div>
                    ))}
                </div>

                <div style={{ padding: "8px 14px", borderTop: "1px solid rgba(255,255,255,.08)", fontSize: 11, color: "var(--text-muted)" }}>
                    Tracks are added from Sol's Book and saved with the macro settings.
                </div>
            </div>
        </div>
    );
}
