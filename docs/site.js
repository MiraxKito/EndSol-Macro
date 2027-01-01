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
