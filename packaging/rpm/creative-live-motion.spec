# SPDX-License-Identifier: GPL-3.0-or-later
# For Fedora and openSUSE. build-in-container.sh defines pkg_version,
# pkg_revision and, on openSUSE, dist.

Name:           creative-live-motion
Version:        %{pkg_version}
Release:        %{pkg_revision}%{?dist}
Summary:        Creative WebCam Live! Motion as a normal webcam, with pan and tilt
License:        GPL-3.0-or-later
URL:            https://github.com/WunderWungiel/creative-live-motion
Source0:        %{url}/releases/download/v%{version}/%{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  make
BuildRequires:  python3
# For the test suite
BuildRequires:  python3-gobject

Requires:       python3
Requires:       python3-gobject
%if 0%{?suse_version}
BuildRequires:  dbus-1-daemon
BuildRequires:  gstreamer-plugins-bad
BuildRequires:  gstreamer-plugins-base
BuildRequires:  gstreamer-plugins-good
BuildRequires:  python3-PyQt6
BuildRequires:  typelib(Gst) = 1.0
Requires:       gstreamer-plugins-bad
Requires:       gstreamer-plugins-base
Requires:       gstreamer-plugins-good
Requires:       python3-PyQt6
Requires:       typelib(Gst) = 1.0
Requires:       v4l2loopback-kmp
Requires:       v4l2loopback-utils
%if 0%{?suse_version} == 1600
# Leap has the camera's kernel driver, gspca_sq930x, only in here.
Requires:       kernel-default-extra
%endif
%else
BuildRequires:  /usr/bin/dbus-run-session
BuildRequires:  gstreamer1-plugins-bad-free
BuildRequires:  gstreamer1-plugins-base
BuildRequires:  gstreamer1-plugins-good
BuildRequires:  python3-pyqt6
Requires:       gstreamer1-plugins-bad-free
Requires:       gstreamer1-plugins-base
Requires:       gstreamer1-plugins-good
Requires:       python3-pyqt6
# In RPM Fusion
Requires:       v4l2loopback
%endif

%description
The kernel driver for this camera (USB 041e:4041) only delivers raw Bayer
video, which browsers cannot use. This package converts it and offers it as
a virtual camera, and controls the pan and tilt motor.

%prep
%autosetup
for script in post preun postun; do
  cp packaging/scriptlets.sh $script.sh
done
echo 'if [ "$1" -eq 1 ]; then post_install; else post_upgrade; fi' >>post.sh
echo 'if [ "$1" -eq 0 ]; then pre_remove; fi' >>preun.sh
echo 'if [ "$1" -eq 0 ]; then post_remove; fi' >>postun.sh

%build

%check
make check

%install
make install DESTDIR=%{buildroot}

%post -f post.sh

%preun -f preun.sh

%postun -f postun.sh

%files
%license LICENSE
%{_bindir}/creative-live-motion
%{_bindir}/creative-live-motion-ptz
/usr/lib/creative-live-motion
/usr/lib/systemd/system/creative-live-motion@.service
/usr/lib/systemd/user/creative-live-motion@.service
/usr/lib/udev/rules.d/70-creative-live-motion-uaccess.rules
/usr/lib/udev/rules.d/80-creative-live-motion.rules
%{_datadir}/applications/creative-live-motion.desktop
