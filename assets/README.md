# Bundled hardware helpers

The two original AArch64 ELF executables are included unchanged in `bin/`.
The builder verifies `bin/SHA256SUMS` and installs them with executable permissions.

| File | Function |
|---|---|
| `bin/poco-dm-vendor-a` | Read-only vendor_a partition mapping for Wi-Fi initialization |
| `bin/haptic-periodic-aarch64` | Hardware force-feedback helper |

These are binary-only imports from the original Chopin project archive, not
rebuilds from source. The original source filenames found in the binaries are
`poco_dm_vendor_a.c` and `haptic-periodic.c`. Source and licensing provenance
have not been independently established; no new license is asserted. The
maintainer requested that these originals be included. Their device-layout
and driver assumptions must be validated before use on another installation.

To verify integrity:

```bash
(cd assets/bin && sha256sum -c SHA256SUMS)
```

Set `POCO_ASSET_DIR` to a directory of trusted compatible ARM64 executables
if you need to override the bundled versions. The override is not covered
by the bundled hashes; verify its provenance and integrity separately.

MagiskBoot remains external. The original `magiskboot` and `libmagiskboot.so`
were byte-identical ARM64 executables, not separate dependencies.
