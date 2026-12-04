# Source of the Mainsail build

The Mainsail build `mainsail-phase-correction.zip` (a release asset, see
`url` in `../build.json`) is Mainsail (GPLv3,
https://github.com/mainsail-crew/mainsail) at tag `v2.19.0` plus the patch
in this directory, which adds the "Phase correction" dashboard panel. The
patch is the corresponding source of that build under the GPLv3.

Rebuild:

```bash
git clone --branch v2.19.0 https://github.com/mainsail-crew/mainsail.git
cd mainsail
git am /path/to/klipper-phase-correction/web/mainsail/source/*.patch
npm ci
npm run build          # -> dist/mainsail.zip
```

`../build.json` records the base version, the fork commit, the download
URL and the checksum of the released zip; `install-mainsail-panel.sh`
installs only a zip with that checksum (`ZIP=dist/mainsail.zip` for a
local build after updating `sha256`). The panel has not been proposed to Mainsail
upstream.
