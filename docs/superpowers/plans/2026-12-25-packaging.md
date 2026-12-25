# Packaging Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Install the webcam software with one command on Arch, Debian 13, Ubuntu 26.04, Fedora 43/44, openSUSE Tumbleweed and Leap 16.

**Architecture:** Every package runs `make install`, so there is one file list. Shared shell functions in `packaging/scriptlets.sh` handle reloading, stopping and messages for all formats. `packaging/build.sh` builds and smoke-tests one target in Docker; GitHub Actions runs it for each target.

**Tech Stack:** make, bash, debhelper 13, rpmbuild, makepkg, Docker, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-25-packaging-design.md`

**Reference:** `/home/wunderwungiel/Projects/brother-j470-printer-app/packaging/` (called "the reference" below). Same owner and licence, so copy and adapt.

## Global Constraints

- Package name `creative-live-motion`, version `0.1.0`, licence `GPL-3.0-or-later`, architecture-independent (`any`, `all`, `noarch`).
- URL `https://github.com/WunderWungiel/creative-live-motion`; maintainer `Wunder Wungiel <WunderWungiel@users.noreply.github.com>`.
- Targets: `debian13 ubuntu26.04 fedora43 fedora44 tumbleweed leap16 arch`. Not Ubuntu 24.04.
- Never package `windows/`. `git archive` excludes it because it is ignored.
- No install step may talk to the camera, trigger udev events or start the services. The user replugs.
- Do not create the GitHub repo, push, tag or publish to AUR.
- Never stop or replace the services on this machine without asking: the user may be on camera.

## Review Focus

1. Removing the package while the camera is plugged in: the services stop first, so no virtual camera is left behind (Task 2).
2. Upgrading while the camera is in use: video keeps running; the message says to replug (Task 2).
3. Installing where systemd is not running (container, chroot): succeeds without errors (Task 2 and every smoke test).
4. Kernel headers missing or Secure Boot refusing the module: the install message names both (Task 2).
5. Fedora without RPM Fusion: README gives the command to run before installing (Task 6).

---

### Task 1: Version, licence and installable tree

**Files:** Create `LICENSE` (copy the reference's), `tests/test_install.py`. Modify `Makefile`, `.gitignore` (add `dist/`).

**Produces:** `Makefile` line `VERSION = 0.1.0`, the only place the version is written; `make install DESTDIR=...`, used by every package.

- [ ] **Step 1: Write failing tests** in `tests/test_install.py`, running `make install DESTDIR=<tmp>`:
  - `test_installs_every_module`: each `libexec/creative_live_motion/**/*.py` exists under `usr/lib/creative-live-motion/`.
  - `test_bytecode_ignores_timestamps`: every installed `.pyc` has flags `int.from_bytes(data[4:8], 'little') == 0b11` (checked hash). Packaging tools rewrite timestamps, which would make ordinary bytecode stale.
  - `test_uninstall_leaves_no_files`: after `make uninstall`, no regular files or symlinks remain.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_install`. Expected: the bytecode test fails.
- [ ] **Step 3:** Add `VERSION`, and pass `-f --invalidation-mode checked-hash` to `compileall`.
- [ ] **Step 4:** Run `make check`. Expected: all pass.
- [ ] **Step 5:** Commit.

### Task 2: Shared install scripts

**Files:** Create `packaging/scriptlets.sh` (POSIX sh, functions only), `tests/test_scriptlets.py`.

**Produces:** `post_install`, `post_upgrade`, `pre_remove`, `post_remove`; no arguments. These names are also pacman's `.install` hooks. All return 0.

- [ ] **Step 1: Write failing tests** that source the file under `sh -eu` with stub `systemctl`, `udevadm` and `loginctl` on `PATH` logging their arguments, and `CLM_SYSTEMD_DIR` pointing at a temporary directory (default `/run/systemd/system`):
  - `test_install_reloads`: log is exactly `systemctl daemon-reload`, `systemctl reload user@*.service`, `udevadm control --reload`.
  - `test_install_message`: output contains `Plug in the camera`, `replug`, `kernel headers` and `Secure Boot`.
  - `test_upgrade_does_not_stop_or_restart`: log has no `stop` or `restart`; output contains `replug`.
  - `test_remove_stops_user_services_first`: with one logged-in user, 1000, the log has `systemctl --user --machine=1000@.host stop creative-live-motion@*.service` before `systemctl stop creative-live-motion@*.service`. The daemon holds the virtual camera open, so the order matters.
  - `test_without_systemd_runs_nothing`: directory absent, all four functions exit 0 with an empty log.
  - `test_failures_do_not_fail_the_package`: stubs exit 1, all four functions exit 0.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_scriptlets`. Expected: FAIL, file missing.
- [ ] **Step 3:** Implement. `post_remove` reloads the same three things. List users with `loginctl list-users --no-legend`, first column.
- [ ] **Step 4:** Run the tests. Expected: PASS. Commit.

### Task 3: Build driver and Arch package

**Files:** Create `packaging/build.sh`, `packaging/check-tag.sh`, `packaging/smoke.sh`, `packaging/aur/{PKGBUILD.in,render.sh,build-in-container.sh}`, `packaging/arch/PKGBUILD`.

**Produces:** `build.sh <target> [outdir]`; `source` makes only the tarball `creative-live-motion-<version>.tar.gz`. Container scripts get `<target> <version>`, read `/in`, and write one package to `/out`. `smoke.sh <package-file> <version>`.

- [ ] **Step 1:** Adapt `build.sh` and `check-tag.sh`. Read the version from `HEAD:Makefile`. Drop PAPPL, Avahi and Ubuntu 24.04.
- [ ] **Step 2:** Write `smoke.sh` for all three formats. Install without weak dependencies, then assert:
  - install output contains `Plug in the camera`;
  - `gst-inspect-1.0` finds `v4l2src bayer2rgb videobalance gamma videoconvert v4l2sink`;
  - `v4l2loopback-ctl add -?` output contains `--exclusive-caps`;
  - `creative-live-motion-ptz --help` exits 0, and `/usr/bin/python3 -I` can import `creative_live_motion.daemon` and `creative_live_motion.gui.window` from the installed directory;
  - `systemd-analyze verify`, if present, accepts both units;
  - after removal, `/usr/lib/creative-live-motion` and `/usr/bin/creative-live-motion` are gone.

  On Fedora, enable RPM Fusion free first.
- [ ] **Step 3:** Write both PKGBUILDs: `depends=(python python-gobject python-pyqt6 qt6-multimedia gstreamer gst-plugins-base gst-plugins-good gst-plugins-bad v4l2loopback-dkms v4l2loopback-utils systemd)`, `optdepends` for `linux-headers`, `linux-lts-headers` and `linux-zen-headers`, `checkdepends=(dbus)`, `check()` running `make check`. Use `scriptlets.sh` as the `.install` file.
- [ ] **Step 4:** Commit (the build packages HEAD), then run `packaging/build.sh arch`. Expected: `PASS: creative-live-motion-0.1.0-1-any.pkg.tar.zst`.

### Task 4: Debian and Ubuntu packages

**Files:** Create `packaging/debian/{control,rules,copyright,postinst,prerm,postrm,source/format,build-in-container.sh}`.

- [ ] **Step 1:** Write them from the reference. `Depends: python3, python3-gi, gir1.2-gstreamer-1.0, python3-pyqt6, python3-pyqt6.qtmultimedia, gstreamer1.0-plugins-base, gstreamer1.0-plugins-good, gstreamer1.0-plugins-bad, v4l2loopback-dkms, v4l2loopback-utils`; `Recommends: linux-headers-amd64 | linux-headers-generic`. Add `gstreamer1.0-tools` in the smoke container only.
- [ ] **Step 2:** The maintainer scripts include `scriptlets.sh`: `postinst configure` runs `post_install`, or `post_upgrade` when `$2` is set; `prerm remove` runs `pre_remove`; `postrm remove` runs `post_remove`. Disable debhelper's service and udev steps, which would restart units.
- [ ] **Step 3:** Commit, then run `debian13` and `ubuntu26.04` in parallel. Expected: PASS for both.

### Task 5: Fedora and openSUSE packages

**Files:** Create `packaging/rpm/{creative-live-motion.spec,build-in-container.sh}`.

- [ ] **Step 1:** Write the spec, `BuildArch: noarch`. Fedora requires `python3-gobject python3-pyqt6 gstreamer1-plugins-base gstreamer1-plugins-good gstreamer1-plugins-bad-free v4l2loopback`. openSUSE requires `python3-gobject python3-PyQt6 typelib(Gst) = 1.0 gstreamer-plugins-base gstreamer-plugins-good gstreamer-plugins-bad v4l2loopback-kmp v4l2loopback-utils`, plus `kernel-default-extra` on Leap 16. If a repository lacks one of these names, use the name that provides the same file and record it in the commit message.
- [ ] **Step 2:** Scriptlets: `%post` runs `post_install` when `$1` is 1, else `post_upgrade`; `%preun` and `%postun` run `pre_remove` and `post_remove` only when `$1` is 0.
- [ ] **Step 3:** Commit, then run `fedora43`, `fedora44`, `tumbleweed` and `leap16`, two at a time. Expected: PASS for all four.

### Task 6: Workflow and documentation

**Files:** Create `.github/workflows/packages.yml`. Modify `README.md`.

- [ ] **Step 1:** Adapt the reference workflow: this project's seven targets, same tag check and draft release.
- [ ] **Step 2:** Rewrite the README's Install section: table of distribution and command; the RPM Fusion command for Fedora; replug the camera; headers and Secure Boot notes; Ubuntu 24.04 unsupported and why; the current `make install` steps under "Other distributions"; a License section.
- [ ] **Step 3:** Run `make check` and `bash -n` on every script, check that the workflow parses as YAML and its targets match `build.sh`. Commit.

### Task 7: Check on the real camera

- [ ] **Step 1:** Ask the user before replacing the `make install` files on this machine with the Arch package, then have them install it and replug.
- [ ] **Step 2:** Check that both units are active and the virtual camera delivers about 12.7 fps over 26 frames (`v4l2-ctl --stream-mmap --stream-count=26`).
- [ ] **Step 3:** Ask before publishing: repo creation, push, tag, AUR.
