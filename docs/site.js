"use strict";

const repo = "https://github.com/MiraxKito/EndSol-Macro";
const releaseApi = "https://api.github.com/repos/MiraxKito/EndSol-Macro/releases/latest";

function assetHref(asset) {
  if (!asset || typeof asset.browser_download_url !== "string") return null;
  try {
    const url = new URL(asset.browser_download_url);
    return url.origin === "https://github.com" &&
      url.pathname.startsWith("/MiraxKito/EndSol-Macro/releases/download/") ? url.href : null;
  } catch {
    return null;
  }
}

function updateRelease(release) {
  if (!release || release.draft || release.prerelease ||
      typeof release.tag_name !== "string" || !/^v\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?$/.test(release.tag_name) ||
      !Array.isArray(release.assets)) return;
  const windows = release.assets.find(asset => asset.name === "EndSolMacro.exe");
  const linux = release.assets.find(asset => /^EndSol-Macro-[0-9a-zA-Z.-]+-x86_64\.AppImage$/.test(asset.name));
  const windowsUrl = assetHref(windows);
  if (windowsUrl) {
    document.getElementById("windows-link").href = windowsUrl;
    document.getElementById("windows-version").textContent = release.tag_name;
  }
  const linuxUrl = assetHref(linux);
  if (linuxUrl) {
    document.getElementById("linux-link").href = linuxUrl;
    document.getElementById("linux-version").textContent = release.tag_name;
    const checksum = assetHref(release.assets.find(asset => asset.name === linux.name + ".sha256"));
    const checksumLink = document.getElementById("linux-checksum");
    if (checksum) checksumLink.href = checksum;
    else checksumLink.hidden = true;
  }
  document.getElementById("latest-release").href = repo + "/releases/tag/" + encodeURIComponent(release.tag_name);
}

fetch(releaseApi, { headers: { Accept: "application/vnd.github+json" }, cache: "no-cache" })
  .then(response => response.ok ? response.json() : null)
  .then(updateRelease)
  .catch(() => { /* Keep the verified release links available offline. */ });
