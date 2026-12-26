import { useState, useEffect, useRef, memo, useCallback } from "react";
import "./App.css";
import { useConfig } from "./contexts/ConfigContext";
import { PanelEffectsContext, normalizePanelEffectQuality, usePanelEffectQuality } from "./contexts/PanelEffectsContext";
import { ToastProvider } from "./contexts/ToastContext";
import { MusicPlayerProvider } from "./contexts/MusicPlayerContext";
import MusicPlayerPanel from "./components/MusicPlayerPanel";
import { ErrorBoundary } from "./components/ErrorBoundary";
import Sidebar from "./components/Sidebar";
import WinterOverlay from "./components/WinterOverlay";
import HeaderBar from "./components/HeaderBar";
import DeveloperNotice from "./components/DeveloperNotice";
import NoticePage from "./pages/NoticePage";
import WebhookPage from "./pages/WebhookPage";
import { isLinuxDesktop } from "./utils/desktop";
import { usePanelTheme } from "./hooks/usePanelTheme";
import { usePanelSounds } from "./hooks/usePanelSounds";
import CalibrationPage from "./pages/CalibrationPage";
import MiscPage from "./pages/MiscPage";
import FishingPage from "./pages/FishingPage";
import MerchantPage from "./pages/MerchantPage";
import AutoPopBuffPage from "./pages/AutoPopBuffPage";
import AurasPage from "./pages/AurasPage";
import PotionCraftPage from "./pages/PotionCraftPage";
import JakeCraftPage from "./pages/JakeCraftPage";
import StatusPage from "./pages/StatusPage";
import StatsPage from "./pages/StatsPage";
import SolsBookPage from "./pages/SolsBookPage";
import SolSimPage from "./pages/SolSimPage";
import OtherFeaturesPage from "./pages/OtherFeaturesPage";
import CreditsPage from "./pages/CreditsPage";
import DonationsPage from "./pages/DonationsPage";
import RemoteAccessPage from "./pages/RemoteAccessPage";
import CalibrationOverlay from "./components/CalibrationOverlay";
import GlitchOverlay from "./components/GlitchOverlay";
import UpdateBanner from "./components/UpdateBanner";
import CustomizationPage from "./pages/CustomizationPage";
import PanelCustomizationPage from "./pages/PanelCustomizationPage";
import MovementsPage from "./pages/MovementsPage";
import CustomPathsPage from "./pages/CustomPathsPage";
import RecorderWindow from "./pages/RecorderWindow";
import BiomeConfirmWindow from "./pages/BiomeConfirmWindow";
import MultiInstancePage from "./pages/MultiInstancePage";
import InstructionsPage from "./pages/InstructionsPage";
import { I18nDom, useT } from "./i18n";
import { useMacroControls } from "./hooks/useMacroControls";

// --- Safe Mode (Browser failsafe via HTTP) ---
const isSafeMode = new URLSearchParams(window.location.search).get("safe_mode");
if (isSafeMode && !(window as any).pywebview) {
  const panelToken = new URLSearchParams(window.location.hash.slice(1)).get("panel") || "";
  console.log(`[SafeMode] Initializing HTTP bridge...`);
  (window as any).isSafeMode = true;

  (window as any).pywebview = {
    api: new Proxy({}, {
      get: (_target, method: string) => {
        return async (...args: any[]) => {
          try {
            const response = await fetch(`/api/${method}`, {
              method: "POST",
              headers: { "Content-Type": "application/json", "X-EndSol-Panel": panelToken },
              body: JSON.stringify(args)
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            return data;
          } catch (err) {
            console.error(`[SafeMode] API Error (${method}):`, err);
            throw err;
          }
        };
      }
    })
  };
}

// Hidden pages stay mounted. Sol's Sim keeps the clock running without drawing.
const pages: Record<string, React.ComponentType<{ active?: boolean }>> = {
  notice: NoticePage,
  webhook: WebhookPage,
  calibrations: CalibrationPage,
  remoteaccess: RemoteAccessPage,
  misc: MiscPage,
  fishing: FishingPage,
  merchant: MerchantPage,
  autopopbuff: AutoPopBuffPage,
  auras: AurasPage,
  movements: MovementsPage,
  custompaths: CustomPathsPage,
  potioncraft: PotionCraftPage,
  jakecraft: JakeCraftPage,
  stats: StatsPage,
  solbook: SolsBookPage,
  solsim: SolSimPage,
  status: StatusPage,
  otherfeatures: OtherFeaturesPage,
  ...(!isLinuxDesktop && { multiinstances: MultiInstancePage }),
  customization: CustomizationPage,
  panelcustomization: PanelCustomizationPage,
  instructions: InstructionsPage,
  credits: CreditsPage,
  donations: DonationsPage,
  // puzzle: PuzzlePage,
};

const PageHost = memo(function PageHost({ component: PageComponent, active }: { component: React.ComponentType<{ active?: boolean }>; active: boolean }) {
  return (
    <div style={{ display: active ? "block" : "none" }} aria-hidden={!active}>
      <ErrorBoundary><PageComponent active={active} /></ErrorBoundary>
    </div>
  );
});

function App() {
  const [activeTab, setActiveTab] = useState("notice");
  const { config, saveConfig } = useConfig();
  const t = useT();
  // Every tab switch also nudges the shared data refresh: pages stay mounted,
  // so without this they would keep showing whatever they loaded at startup.
  const handleTabChange = useCallback((tab: string) => {
    setActiveTab(tab);
    window.dispatchEvent(new Event("endsol:refresh"));
  }, []);
  const [isApiReady, setIsApiReady] = useState(new URLSearchParams(window.location.search).get("safe_mode") !== null);
  // Backend readiness (tracker + config). The panel stays blocked until this
  // is true — before, the overlay disappeared as soon as the webview bridge
  // existed, while the backend was still initialising.
  const [appReady, setAppReady] = useState(new URLSearchParams(window.location.search).get("safe_mode") !== null);
  const [gpuAllowed, setGpuAllowed] = useState<boolean | null>(null);
  const theme = String(config?.selected_theme || "midnight");
  const customTheme = usePanelTheme(theme, config?.custom_theme_data);
  const [isGlitching, setIsGlitching] = useState(false);
  const [macroVersion, setMacroVersion] = useState("v?.?.?");
  const [updateInfo, setUpdateInfo] = useState<{ version: string; url: string } | null>(null);
  const [updateStatus, setUpdateStatus] = useState<string | null>(null);
  const autoUpdateTriggerRef = useRef<string | null>(null);
  const startupUpdateCheckRequestedRef = useRef(false);
  // Auto-update follows the "Auto Update (Startup)" toggle in Other Features.
  const isAutoUpdateEnabled = !isLinuxDesktop && config?.auto_update_enabled === true;




  useEffect(() => {
    (window as any).onFishingFailsafeWarning = (message: string) => {
      if (message) {
        alert(message);
      }
      setActiveTab("misc");
    };

    return () => {
      delete (window as any).onFishingFailsafeWarning;
    };
  }, []);

  // Biome Listener
  useEffect(() => {
    const setupBiomeListener = async () => {
      (window as any).onBiomeUpdate = (payload: string) => {
        const biome = (payload || "").toUpperCase().trim();
        if ((biome === "GLITCHED") && config?.enable_glitch_effect) {
          setIsGlitching(true);
        } else {
          setIsGlitching(false);
        }
      };
    };

    setupBiomeListener();

    return () => {
      delete (window as any).onBiomeUpdate;
    };
  }, [config]);



  // Check Update Listener
  useEffect(() => {
    (window as any).onUpdateAvailable = (version: string, url: string) => {
      console.log("Update available:", version, url);
      setUpdateInfo({ version, url });
    };

    (window as any).onUpdateStatus = (status: string) => {
      console.log("Update status:", status);
      setUpdateStatus(status);
    };

    return () => {
      delete (window as any).onUpdateAvailable;
      delete (window as any).onUpdateStatus;
    };
  }, []);

  useEffect(() => {
    const shouldAutoUpdate = isAutoUpdateEnabled;
    if (!updateInfo || !shouldAutoUpdate) return;

    const updateKey = `${updateInfo.version}|${updateInfo.url}`;
    if (autoUpdateTriggerRef.current === updateKey) return;
    autoUpdateTriggerRef.current = updateKey;

    const applyAutoUpdate = async () => {
      try {
        setUpdateStatus("downloading");
        if (window.pywebview?.api?.apply_update) {
          await window.pywebview.api.apply_update(updateInfo.url, updateInfo.version);
        }
      } catch (err) {
        console.error("Auto update apply failed:", err);
        setUpdateStatus("failed");
        autoUpdateTriggerRef.current = null;
      }
    };

    void applyAutoUpdate();
  }, [updateInfo, isAutoUpdateEnabled]);

  useEffect(() => {
    if (!config) return;
    if (startupUpdateCheckRequestedRef.current) return;
    startupUpdateCheckRequestedRef.current = true;

    const requestUpdateCheck = async () => {
      if (isLinuxDesktop) return;
      try {
        if (window.pywebview?.api?.check_for_updates) {
          await window.pywebview.api.check_for_updates();
        }
      } catch (err) {
        console.error("Update check failed:", err);
      }
    };

    const onReady = () => {
      setIsApiReady(true);
      void requestUpdateCheck();
    };

    if (window.pywebview?.api || (window as any).isSafeMode) {
      setIsApiReady(true);
      void requestUpdateCheck();
      return;
    }

    window.addEventListener("pywebviewready", onReady, { once: true });
    return () => {
      window.removeEventListener("pywebviewready", onReady);
    };
  }, [config]);

  // Backend readiness gate. `get_app_readiness` is the real state (tracker
  // and config exist), so the overlay no longer disappears at first paint.
  useEffect(() => {
    if ((window as any).isSafeMode) {
      setAppReady(true);
      return;
    }
    if (!isApiReady) return;
    let cancelled = false;
    let attempts = 0;
    const api = () => (window as any).pywebview?.api;
    const poll = async () => {
      if (cancelled) return;
      if (typeof api()?.get_app_readiness !== "function") {
        // Older backend without the endpoint: do not lock the panel forever.
        setAppReady(true);
        return;
      }
      try {
        const res = await api().get_app_readiness();
        if (cancelled) return;
        if (typeof res?.webview_gpu_allowed === "boolean") setGpuAllowed(res.webview_gpu_allowed);
        if (res && res.ready) {
          setAppReady(true);
          return;
        }
      } catch {
        if (!cancelled) setAppReady(true);
        return;
      }
      attempts += 1;
      if (attempts > 160) {  // 40 s safety release
        setAppReady(true);
        return;
      }
      window.setTimeout(poll, 250);
    };
    void poll();
    return () => { cancelled = true; };
  }, [isApiReady]);

  // Connectivity is shown on the Status page (it used to sit in the header
  // and pushed the other controls around).

  useEffect(() => {
    (window as any).onNavigateTab = (tabId: string) => {
      const normalized = String(tabId || "").trim().toLowerCase();
      if (Object.hasOwn(pages, normalized)) {
        handleTabChange(normalized);
      }
    };
    return () => {
      delete (window as any).onNavigateTab;
    };
  }, [handleTabChange]);

  // Load macro version from backend (single source in main.py)
  useEffect(() => {
    let cancelled = false;

    const applyVersion = (value: unknown) => {
      const version = String(value ?? "").trim();
      if (!version) return false;
      if (!cancelled) {
        setMacroVersion(version);
      }
      document.title = `EndSol Macro ${version}`;
      return true;
    };

    const loadMacroVersion = async (): Promise<boolean> => {
      try {
        if (window.pywebview?.api && typeof window.pywebview.api.get_macro_version === "function") {
          const version = await window.pywebview.api.get_macro_version();
          return applyVersion(version);
        }
      } catch (err) {
        console.error("Failed to load macro version:", err);
      }
      return false;
    };

    const tryLoad = async () => {
      for (let i = 0; i < 10 && !cancelled; i++) {
        if (await loadMacroVersion()) return;
        await new Promise(r => setTimeout(r, 500));
      }
    };

    void tryLoad();

    return () => {
      cancelled = true;
    };
  }, []);



  const handleThemeChange = (next: string) => {
    if (config && theme !== next) void saveConfig({ ...config, selected_theme: next }).catch(() => undefined);
  };

  const eventThemeEnabled = config?.event_theme_enabled !== false;
  const month = new Date().getMonth();
  const winterSeason = month === 11 || month === 0;
  const winterTheme = winterSeason && eventThemeEnabled;
  const effectQuality = usePanelEffectQuality(
    normalizePanelEffectQuality(config?.panel_effect_quality),
    gpuAllowed ?? (config?.webview_gpu_acceleration === true),
    isApiReady && appReady && !!config && (winterTheme || isGlitching || activeTab === "solsim"),
  );
  const animateGlitch = isGlitching && effectQuality === "full";
  const handleEventThemeChange = (enabled: boolean) => {
    if (config) {
      saveConfig({ ...config, event_theme_enabled: enabled });
    }
  };



  // Window params may arrive as a URL fragment (file:// windows cannot carry
  // a query string), so read the hash as a fallback.
  const readAppParam = (key: string): string | null => {
    const fromSearch = new URLSearchParams(window.location.search).get(key);
    if (fromSearch !== null) return fromSearch;
    const rawHash = (window.location.hash || "").replace(/^#/, "");
    const hashParams = new URLSearchParams(rawHash.startsWith("?") ? rawHash.slice(1) : rawHash);
    return hashParams.get(key);
  };
  const activePageQuery = (window as any).__INJECTED_OVERLAY__ || readAppParam("overlay");
  const controls = useMacroControls(Boolean(!activePageQuery && isApiReady && appReady && config));
  const windowType = (window as any).__INJECTED_WINDOW_TYPE__ || readAppParam("window");
  usePanelSounds(Boolean(!windowType && !activePageQuery && config?.panel_sounds_enabled === true), config?.panel_sound_volume);

  if (windowType === "recorder") {
    return <RecorderWindow />;
  }

  if (windowType === "biome_confirm") {
    return <BiomeConfirmWindow />;
  }

  if (activePageQuery) {
    const mode = activePageQuery === "region" ? "region" : "point";
    return <CalibrationOverlay mode={mode} />;
  }

  const appContent = (
    <div className={`window-frame ${animateGlitch ? 'is-glitching' : ''}${winterTheme ? ' winter-theme' : ''}`}
         data-panel-effects={effectQuality}
         data-background={theme === "custom" ? customTheme.bg_type : undefined}
         data-motion={theme === "custom" ? customTheme.variables?.["--bg-animation"] : undefined}>
      <div className="corner-bracket tl" />
      <div className="corner-bracket tr" />
      <div className="corner-bracket bl" />
      <div className="corner-bracket br" />
      <div className="app-layout" style={(!isApiReady || !appReady || !config) ? { pointerEvents: 'none', opacity: 0.62 } : {}}>
        <Sidebar activeTab={activeTab} onTabChange={handleTabChange} isGlitching={animateGlitch} macroVersion={macroVersion} customTheme={customTheme} winterTheme={winterTheme} />
        <div className="main-content" style={{ position: "relative" }}>
          <HeaderBar
            isRunning={controls.running}
            pending={controls.pending}
            onToggle={controls.toggleMacro}
            theme={theme}
            onThemeChange={handleThemeChange}
            isGlitching={animateGlitch}
            setActiveTab={handleTabChange}
            pauseLabel={controls.pauseLabel}
            eventTheme={eventThemeEnabled}
            winterSeason={winterSeason}
            onEventThemeChange={handleEventThemeChange}
            hasCustomPalette={Boolean(
              config?.custom_theme_data
              && typeof (config.custom_theme_data as any).variables === "object"
              && Object.keys((config.custom_theme_data as any).variables || {}).length
            )}
          />
          {controls.problem && <div role="alert" style={{ display: "flex", padding: "8px 13px", gap: 12, alignItems: "center", background: "var(--bg-card)", borderBottom: "1px solid var(--warning)" }}>
            <span style={{ flex: 1, overflowWrap: "anywhere" }}>{t(controls.problem)}</span>
            <button type="button" className="btn btn-secondary" onClick={controls.clearProblem}>{t("Dismiss")}</button>
          </div>}
          {(!isLinuxDesktop && activeTab === "notice" && updateInfo && !(config as any)?.update_notifications_disabled) && (
            <UpdateBanner
              version={updateInfo.version}
              downloadUrl={updateInfo.url}
              updateStatus={updateStatus}
              onDismiss={() => setUpdateInfo(null)}
              onDontAskAgain={async () => {
                if (config) {
                  await saveConfig({ ...config, update_notifications_disabled: true });
                }
                setUpdateInfo(null);
              }}
            />
          )}
          <div className="page-viewport">
            <div className="page-content">
              {Object.entries(pages).map(([pageId, PageComponent]) => (
                <PageHost key={pageId} component={PageComponent} active={activeTab === pageId} />
              ))}
            </div>
            <div id="page-effects" />
          </div>
        </div>
      </div>
      {winterTheme && isApiReady && appReady && config && (
        <WinterOverlay quality={effectQuality} />
      )}
      {(!isApiReady || !appReady || !config) && (
        <div role="status" aria-live="polite" style={{ position: "absolute", inset: 0, zIndex: 3000, display: "flex", alignItems: "center", justifyContent: "center", background: "rgba(5,5,10,0.98)", color: "var(--text-primary, #fff)", cursor: "progress" }}>
          <div style={{ textAlign: "center", padding: "28px", minWidth: "260px" }}>
            <div className="loading-spinner" style={{ margin: "0 auto 16px" }} />
            <strong>Loading EndSol Macro</strong>
            <div style={{ marginTop: "8px", color: "var(--text-secondary, #aaa)", fontSize: "13px" }}>Starting the backend and loading configuration…</div>
          </div>
        </div>
      )}
      {animateGlitch && <GlitchOverlay />}
    </div>
  );

  return (
    <ToastProvider>
      <I18nDom />
      <ErrorBoundary>
        <MusicPlayerProvider>
          <PanelEffectsContext.Provider value={effectQuality}>{appContent}</PanelEffectsContext.Provider>
          <MusicPlayerPanel />
          {isApiReady && appReady && config && !(window as any).isSafeMode && <DeveloperNotice />}
        </MusicPlayerProvider>
      </ErrorBoundary>
    </ToastProvider>
  );
}

export default App;
