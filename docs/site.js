"use strict";

const repo = "https://github.com/MiraxKito/EndSol-Macro";
const releaseApi = "https://api.github.com/repos/MiraxKito/EndSol-Macro/releases";
const windowsNames = ["endsolmacro.exe", "endsol macro.exe", "endsol_macro.exe", "endsol-macro.exe"];

function stable(release) {
  return release && !release.draft && !release.prerelease &&
    typeof release.tag_name === "string" &&
    /^v?\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?$/.test(release.tag_name) &&
    Array.isArray(release.assets);
}

function assetHref(release, asset) {
  if (!asset || typeof asset.name !== "string" || typeof asset.browser_download_url !== "string" ||
      (asset.state && asset.state !== "uploaded")) return null;
  try {
    const url = new URL(asset.browser_download_url);
    const expected = "/MiraxKito/EndSol-Macro/releases/download/" + release.tag_name + "/" + asset.name;
    return url.origin === "https://github.com" && !url.search && !url.hash &&
      !url.username && !url.password && decodeURIComponent(url.pathname) === expected ? url.href : null;
  } catch {
    return null;
  }
}

function pickAsset(release, platform) {
  if (!stable(release)) return null;
  const assets = release.assets.filter(asset => assetHref(release, asset));
  if (platform === "windows") {
    for (const name of windowsNames) {
      const match = assets.filter(asset => asset.name.toLowerCase() === name);
      if (match.length === 1) return match[0];
    }
    return null;
  }
  const matches = assets.filter(asset => /^EndSol-Macro-[0-9a-zA-Z.-]+-x86_64\.AppImage$/i.test(asset.name));
  return matches.length === 1 ? matches[0] : null;
}

function applyPlatform(release, platform) {
  const match = pickAsset(release, platform);
  if (!match) return false;
  document.getElementById(platform + "-link").href = assetHref(release, match);
  document.getElementById(platform + "-version").textContent = release.tag_name;
  document.getElementById(platform + "-label").textContent = platform === "windows" ? "Download EXE" : "Download AppImage";
  if (platform === "linux") {
    const checksum = assetHref(release, release.assets.find(asset => asset.name === match.name + ".sha256"));
    const link = document.getElementById("linux-checksum");
    if (checksum) link.href = checksum;
    link.hidden = !checksum;
  }
  return true;
}

async function getReleaseData(url) {
  try {
    const response = await fetch(url, { headers: { Accept: "application/vnd.github+json" }, cache: "no-cache" });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

async function refreshDownloads() {
  const latest = await getReleaseData(releaseApi + "/latest");
  const platforms = ["windows", "linux"];
  const missing = platforms.filter(platform => !applyPlatform(latest, platform));
  if (stable(latest)) {
    document.getElementById("latest-release").href = repo + "/releases/tag/" + encodeURIComponent(latest.tag_name);
  }
  // If a Windows-only or Linux-only hotfix is Latest, keep the newest stable
  // release for the other platform. No site update is needed for either case.
  if (missing.length) {
    const previous = await getReleaseData(releaseApi + "?per_page=100");
    if (Array.isArray(previous)) {
      for (const platform of missing) {
        for (const release of previous) {
          if (applyPlatform(release, platform)) break;
        }
      }
    }
  }
}



const siteYear = document.getElementById('site-year');
if (siteYear) siteYear.textContent = Math.max(2027, new Date().getFullYear());

refreshDownloads();

function initializeNavigation() {
  const nav = document.querySelector(".index nav");
  const index = document.querySelector(".index");
  const masthead = document.querySelector(".masthead");
  if (!nav || !index || !masthead) return;

  const entries = Array.from(nav.querySelectorAll('a[href^="#"]'), link => ({
    link,
    anchor: document.getElementById(link.hash.slice(1))
  })).filter(entry => entry.anchor);
  if (!entries.length) return;

  let current = null;
  let frame = 0;
  let chosen = null;

  function activate(entry) {
    if (current === entry) return;
    current = entry;
    for (const item of entries) {
      if (item === entry) item.link.setAttribute("aria-current", "location");
      else item.link.removeAttribute("aria-current");
    }

    // Reveal the active item in the mobile horizontal index without moving the page.
    const box = nav.getBoundingClientRect();
    const item = entry.link.getBoundingClientRect();
    if (item.left < box.left) nav.scrollLeft -= box.left - item.left;
    else if (item.right > box.right) nav.scrollLeft += item.right - box.right;
  }

  function update() {
    frame = 0;
    const root = document.documentElement;
    const y = window.scrollY;

    // At the bottom a short section can share the same final scroll position as
    // its neighbor. Keep the explicitly chosen anchor until the reader scrolls.
    if (chosen && Math.abs(y - chosen.y) <= 2) {
      activate(chosen.entry);
      return;
    }
    chosen = null;

    const topLine = parseFloat(getComputedStyle(root).scrollPaddingTop) + 8;
    const maxY = Math.max(0, root.scrollHeight - window.innerHeight);
    // Near the document end, let the activation line move down the visible
    // viewport. Short final sections can become active before reaching the top.
    const tailRange = Math.max(1, Math.min(window.innerHeight * 0.65, maxY));
    const tailProgress = Math.max(0, Math.min(1, 1 - (maxY - y) / tailRange));
    const activationLine = topLine + Math.max(0, window.innerHeight - 32 - topLine) * tailProgress;
    let entry = entries[0];
    for (const item of entries) {
      if (item.anchor.getBoundingClientRect().top <= activationLine) entry = item;
      else break;
    }
    if (maxY > 0 && maxY - y <= 2) entry = entries[entries.length - 1];
    activate(entry);
  }

  function schedule() {
    if (!frame) frame = requestAnimationFrame(update);
  }

  function measure() {
    const root = document.documentElement;
    root.style.setProperty("--masthead-height", Math.ceil(masthead.getBoundingClientRect().height) + "px");
    const indexHeight = getComputedStyle(index).position === "sticky"
      ? Math.ceil(index.getBoundingClientRect().height) : 0;
    root.style.setProperty("--index-height", indexHeight + "px");
    schedule();
  }

  function selectAnchor(entry) {
    activate(entry);
    // Native fragment navigation preserves browser Back/Forward and focus.
    // The following frame runs after its final scroll position is available.
    requestAnimationFrame(() => {
      chosen = { entry, y: window.scrollY };
      activate(entry);
    });
  }

  nav.addEventListener("click", event => {
    const link = event.target.closest("a");
    const entry = entries.find(item => item.link === link);
    if (entry && event.button === 0 && !event.ctrlKey && !event.metaKey &&
        !event.shiftKey && !event.altKey && !event.defaultPrevented) selectAnchor(entry);
  });

  function selectHash() {
    const entry = entries.find(item => item.link.hash === location.hash);
    if (entry) selectAnchor(entry);
    else { chosen = null; schedule(); }
  }

  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("hashchange", selectHash);
  window.addEventListener("resize", measure, { passive: true });
  if ("ResizeObserver" in window) {
    const observer = new ResizeObserver(measure);
    observer.observe(masthead);
    observer.observe(index.querySelector("nav"));
  }
  measure();
  if (location.hash) selectHash();
}

initializeNavigation();
