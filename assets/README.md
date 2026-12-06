# RustFS DSM package icons

This directory contains the RustFS app icon prepared for a Synology DSM SPK:

- `PACKAGE_ICON.PNG` — 64×64 px (DSM 7 package-icon size; replaces the earlier 72×72 brief).
- `PACKAGE_ICON_256.PNG` — 256×256 px high-resolution package icon.
- `dsm/rustfs_{16,24,32,48,64,72,256}.png` — DSM main-menu and desktop shortcut icons. These are resized from the bundled official 256×256 icon with Pillow's Lanczos resampling; the build packages every resolution requested by DSM's `images/rustfs_{0}.png` template.

## Official source and license

- Source repository: [rustfs/design](https://github.com/rustfs/design)
- Official vector app-icon master (also preserved here as `rustfs-app-icon.svg`): [`public/brand/logo/rustfs-app-icon.svg`](https://raw.githubusercontent.com/rustfs/design/main/public/brand/logo/rustfs-app-icon.svg)
- Official raster master used for conversion: [`public/brand/png/rustfs-app-icon-1024.png`](https://raw.githubusercontent.com/rustfs/design/main/public/brand/png/rustfs-app-icon-1024.png)
- License: Apache License 2.0, from the design repository's [`LICENSE`](https://raw.githubusercontent.com/rustfs/design/main/LICENSE); a local copy is included as `LICENSE.apache-2.0`.

The icon is the official RustFS app icon: Signal Blue square background with the white Flow S symbol. No logo was redrawn or invented. The PNGs were produced by resizing the official 1024×1024 RGB PNG with Pillow's Lanczos resampling and saving as RGB PNG. The outputs are 64×64 and 256×256 respectively.
