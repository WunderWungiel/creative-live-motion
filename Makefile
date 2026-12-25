VERSION = 0.1.0
PREFIX ?= /usr
LIBDIR = $(DESTDIR)$(PREFIX)/lib/creative-live-motion
PACKAGE = $(wildcard libexec/creative_live_motion/*.py libexec/creative_live_motion/gui/*.py)

.PHONY: check install uninstall

check:
	QT_QPA_PLATFORM=offscreen dbus-run-session -- python3 -m unittest discover -s tests -t .

install:
	install -d $(LIBDIR)
	install -m755 libexec/creative-live-motion-device libexec/creative-live-motion-daemon \
		libexec/creative-live-motion-ptz libexec/creative-live-motion-gui $(LIBDIR)/
	for f in $(PACKAGE); do install -Dm644 $$f $(LIBDIR)/$${f#libexec/}; done
	python3 -m compileall -q -f --invalidation-mode checked-hash -d $(PREFIX)/lib/creative-live-motion $(LIBDIR)/creative_live_motion
	install -Dm644 systemd/creative-live-motion@.service $(DESTDIR)$(PREFIX)/lib/systemd/system/creative-live-motion@.service
	install -Dm644 systemd/user/creative-live-motion@.service $(DESTDIR)$(PREFIX)/lib/systemd/user/creative-live-motion@.service
	install -Dm644 -t $(DESTDIR)$(PREFIX)/lib/udev/rules.d udev/70-creative-live-motion-uaccess.rules udev/80-creative-live-motion.rules
	install -d $(DESTDIR)$(PREFIX)/bin
	ln -sf ../lib/creative-live-motion/creative-live-motion-ptz $(DESTDIR)$(PREFIX)/bin/creative-live-motion-ptz
	ln -sf ../lib/creative-live-motion/creative-live-motion-gui $(DESTDIR)$(PREFIX)/bin/creative-live-motion
	install -Dm644 data/creative-live-motion.desktop $(DESTDIR)$(PREFIX)/share/applications/creative-live-motion.desktop

uninstall:
	rm -rf $(LIBDIR)
	rm -f $(DESTDIR)$(PREFIX)/lib/systemd/system/creative-live-motion@.service \
		$(DESTDIR)$(PREFIX)/lib/systemd/user/creative-live-motion@.service \
		$(DESTDIR)$(PREFIX)/lib/udev/rules.d/70-creative-live-motion-uaccess.rules \
		$(DESTDIR)$(PREFIX)/lib/udev/rules.d/80-creative-live-motion.rules \
		$(DESTDIR)$(PREFIX)/bin/creative-live-motion-ptz \
		$(DESTDIR)$(PREFIX)/bin/creative-live-motion \
		$(DESTDIR)$(PREFIX)/share/applications/creative-live-motion.desktop
