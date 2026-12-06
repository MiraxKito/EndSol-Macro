"""Sign the final EXE and staged PE dependencies with Windows SDK SignTool."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


def _powershell(command, **variables):
    env = {key: value for key, value in os.environ.items() if key.casefold() != "psmodulepath"}
    shell = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return subprocess.check_output(
        [str(shell), "-NoProfile", "-NonInteractive", "-Command", command],
        env={**env, **variables},
        text=True,
    )


def _signing_configuration():
    thumbprint = os.environ.get("ENDSOL_SIGNING_THUMBPRINT", "")
    if not re.fullmatch(r"[0-9a-fA-F]{40}", thumbprint):
        raise ValueError("Set ENDSOL_SIGNING_THUMBPRINT to your code-signing certificate thumbprint.")
    sign_tool = os.environ.get("ENDSOL_SIGNTOOL_PATH") or shutil.which("signtool.exe")
    if not sign_tool or not Path(sign_tool).is_file():
        raise ValueError("Install Windows SDK Signing Tools and set ENDSOL_SIGNTOOL_PATH or add SignTool to PATH.")
    _powershell(
        "$ErrorActionPreference = 'Stop'; "
        "$now = Get-Date; "
        "$cert = Get-ChildItem Cert:\\CurrentUser\\My -CodeSigningCert | Where-Object { "
        "$_.Thumbprint -eq $env:ENDSOL_SIGNING_THUMBPRINT -and $_.HasPrivateKey "
        "-and $_.NotBefore -le $now -and $_.NotAfter -gt $now }; "
        "if (-not $cert) { throw 'The selected certificate needs a current private key in CurrentUser\\My.' }"
    )
    return str(Path(sign_tool).resolve()), thumbprint


def _binary_signatures(file_list):
    return _powershell(
        "$ErrorActionPreference = 'Stop'; "
        "$files = Get-Content -LiteralPath $env:ENDSOL_ARTIFACT_LIST -Raw -Encoding UTF8 | ConvertFrom-Json; "
        "foreach ($file in $files) { "
        "$signature = Get-AuthenticodeSignature -LiteralPath $file; "
        'Write-Output "$($signature.Status):$($signature.SignatureType)" }',
        ENDSOL_ARTIFACT_LIST=str(file_list),
    ).splitlines()


def _sign_file(sign_tool, thumbprint, target):
    subprocess.run(
        [sign_tool, "sign", "/sha1", thumbprint, "/fd", "SHA256", "/tr",
         "http://timestamp.digicert.com", "/td", "SHA256", str(target)],
        check=True,
    )
    subprocess.run([sign_tool, "verify", "/pa", "/tw", str(target)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--file", type=Path)
    mode.add_argument("--file-list", type=Path)
    args = parser.parse_args()
    sign_tool, thumbprint = _signing_configuration()
    if args.check:
        return
    if args.file is not None:
        _sign_file(sign_tool, thumbprint, args.file.resolve(strict=True))
        return

    files = json.loads(args.file_list.read_text(encoding="utf-8"))
    signatures = _binary_signatures(args.file_list)
    if len(files) != len(signatures):
        raise ValueError("Could not verify the signature status of all bundled binaries.")
    for file, status in zip(files, signatures):
        if status == "Valid:Authenticode":
            continue
        if status != "NotSigned:None":
            raise ValueError(f"Bundled binary needs signature review ({status}): {file}")
        _sign_file(sign_tool, thumbprint, Path(file).resolve(strict=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Windows release signing failed: {error}") from None
