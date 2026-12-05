# Preparing an Oi, Grandad! CI build

## Why recent changes were missing

The workflows compile committed exports. They do **not** open HISE and regenerate
the project from XML, HIP or scripts.

For each format, CI prefers a complete `oi grandad/CIExports/<format>/` snapshot
over `oi grandad/Binaries/`. The snapshots present on 4 December 2026 were stamped
**25 August 2026**, with different `PresetData.cpp` and `MatrixTest2.h` contents
from the live export. Updating only `Binaries/Source` leaves CI using old code.

## Before committing

**Audio safety source changes:** CI now applies the repository-owned HISE audio
safety patch before compiling. The preparation helper applies it to the selected
`--hise-source` checkout too. Existing binaries remain unprotected until rebuilt.
For manual builds from another HISE checkout, see
[`diagnostics/gain-overload/README.md`](diagnostics/gain-overload/README.md).
The diagnostic build also exposes an audio-safety window using Control+Option+D
on macOS (Ctrl+Alt+D on Windows/Linux), with live counters and JSON report export.

1. **Save the active project in HISE.** The preparation script reads
   `oi grandad/XmlPresetBackups/oi grandad.xml`, including its sibling
   `oi grandadUIData/` UI files. Saving a different XML with the same name elsewhere
   in the repository will not update that input. Save external scripts too.

2. **Regenerate changed DSP networks.** After Scriptnode graph, parameter-range or
   native DSP changes, regenerate the corresponding exported headers under
   `oi grandad/AdditionalSourceCode/nodes/`. A local `.dylib` alone does not update
   the C++ source CI compiles.

3. **Refresh all three CI snapshots.** From the repository root, run:

bash "./oi grandad/BuildScripts/prepare_ci_exports.sh" \
  --hise-bin "/Users/rick/HISE Standalone - App 2026-07-13 16-23-07/HISE.app" \
  --hise-source "/Users/rick/Documents/GitHub/HISE"
  
  
   Paste the command itself into Terminal, starting with `bash`. The `sh` label
   above the code block identifies its syntax; it is not a separate command.
   Do not escape spaces inside double-quoted paths. Each continuation backslash
   must be the last character on its line, with no blank lines between arguments.

   Substitute the HISE application and source checkout you actually use. Keep the
   source revision consistent with the repository's pinned `HISE` submodule.
   Projucer is detected automatically; use `--projucer-bin` if necessary.

   **Let the command finish successfully.** It exports VST3, AU and standalone,
   re-saves their build projects, and copies each generated export to `CIExports`.
   This helper currently performs local compilation too. Merely starting the GUI
   exporter until `Binaries/Source` changes does not refresh these snapshots.

4. **Review the commit's generated files as well as the editable sources.**

   | Files | Purpose |
   | --- | --- |
   | `oi grandad/XmlPresetBackups/` and `Scripts/` | Editable project, UI and scripts |
   | Changed `DspNetworks/Networks/`, native headers and other DSP sources | Editable DSP and generated network definitions |
   | `oi grandad/AdditionalSourceCode/` | Live exported DSP code |
   | `oi grandad/CIExports/` | Snapshots actually preferred by CI, including per-format `Source/`, `AdditionalSourceCode/`, `DspNetworks/`, `Builds/`, `JuceLibraryCode/`, project files and metadata |
   | Relevant `project_info.xml` / `user_info.xml` changes | Project/version/export configuration |

   Check `git status --short` and the staged diff. Exported changes must be in the
   commit, not just present locally. Build caches and locally compiled binaries
   are not substitutes for the generated source and snapshot files.

5. **Commit and push to `main`.** CI builds the pushed commit, not your working
   tree. No need to change the product version merely to refresh the sources.

## Quick checks when a build still looks old

- Check each format's `oi grandad/CIExports/<format>/export-metadata.txt` for the
  project path, format and a new timestamp. Timestamp alone is not proof: inspect
  the changed embedded preset data and DSP headers too.
- Confirm the Actions run's commit SHA matches the commit containing the exports.
- Check the selected `VST3_ROOT`, `AU_ROOT` and `STANDALONE_ROOT`. Current source
  fingerprint logs mostly hash live `Binaries` files, so those hashes alone do
  not prove that the chosen snapshot is fresh.
- Download artifacts from that exact run and check the plug-in/app path you load.

**Current helper caveat:** do not use `--snapshot-current all` as the shortcut yet.
It deletes the format snapshot directories before copying only the shared
payload, leaving their format-specific build files absent. The full export path
above creates complete snapshots. This checklist does not change the helper or
workflows.
