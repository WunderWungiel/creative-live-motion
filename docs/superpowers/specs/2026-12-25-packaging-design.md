# Packaging design

## Intent

Installing should take one command, for any owner of this camera, as with
brother-j470: no dependency list to copy and no `make install`.

## Goals

- Packages: AUR for Arch; `.deb` for Debian 13 and Ubuntu 26.04; `.rpm` for
  Fedora 43 and 44, openSUSE Tumbleweed and Leap 16. Leap has `gspca_sq930x`
  only in `kernel-default-extra`, so that package requires it.
- After installing, plug in or replug the camera. No services to enable and no
  configuration.
- Dependencies come with the package. Kernel headers cannot always, so the
  install message and README cover them, and Secure Boot.
- Each package is built, tested, installed and removed in a clean container.
  A version tag creates a draft GitHub release.
- GPL-3.0-or-later, version 0.1.0, README starting with an install table.
- `make install` stays for other distributions.

## Non-goals

- Ubuntu 24.04: its v4l2loopback-ctl 0.12.7 has no `add` command.
- Containers cannot test the camera. That is checked on the Arch machine.
- Creating the GitHub repo, pushing, and publishing to AUR need a separate yes.

## Constraints

- Fedora has v4l2loopback only in RPM Fusion, which users enable first.
- The git-ignored `windows/` directory (Creative's driver) is never packaged.
- Installing must not send motor commands or reset the camera.

## Approaches

1. **Native packages, reusing brother-j470's Docker scripts and workflow**
   (picked). More files, but dependencies, upgrades and removal are handled.
2. Flatpak: cannot install udev rules, a system service or a kernel module.
3. Install script: leaves files that the package manager does not track.

## Left to the builder

File layout under `packaging/`, message wording, exact dependency names.
