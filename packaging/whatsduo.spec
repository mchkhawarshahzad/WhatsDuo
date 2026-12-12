# Fedora/RPM spec — STARTING POINT, not yet CI-tested.
Name:           whatsduo
Version:        1.12.0
Release:        1%{?dist}
Summary:        Lightweight multi-account WhatsApp Web workspace
License:        MIT
URL:            https://github.com/mchkhawarshahzad/WhatsDuo
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch
Requires:       python3 >= 3.9
Requires:       python3-pyqt6
Requires:       python3-pyqt6-webengine
Requires:       python3-cryptography
Recommends:     libnotify
Recommends:     libsecret

%description
WhatsDuo runs several isolated WhatsApp Web sessions in one Qt application
with native notifications, a system tray, per-account notification settings,
an application PIN lock, light/dark theme integration and consent-gated AI text
tools that operate only on explicitly pasted text. Phase 5a adds signed
declarative plugin/theme packages with explicit permission consent and
user-initiated signature-verified release checks; no plugin code is executed.

%prep
%autosetup

%build
# Pure Python; nothing to compile.

%install
mkdir -p %{buildroot}%{python3_sitelib}
cp -r whatsduo %{buildroot}%{python3_sitelib}/
install -Dm755 packaging/rpm/whatsduo-wrapper %{buildroot}%{_bindir}/whatsduo
install -Dm644 packaging/org.whatsduo.WhatsDuo.desktop %{buildroot}%{_datadir}/applications/org.whatsduo.WhatsDuo.desktop
install -Dm644 packaging/org.whatsduo.WhatsDuo.appdata.xml %{buildroot}%{_datadir}/metainfo/org.whatsduo.WhatsDuo.appdata.xml
install -Dm644 packaging/org.whatsduo.WhatsDuo.service %{buildroot}%{_datadir}/dbus-1/services/org.whatsduo.WhatsDuo.service
install -Dm644 whatsduo.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/whatsduo.svg
install -Dm644 README.md %{buildroot}%{_docdir}/whatsduo/README.md

%files
%license LICENSE
%{python3_sitelib}/whatsduo/
%{_bindir}/whatsduo
%{_datadir}/applications/org.whatsduo.WhatsDuo.desktop
%{_datadir}/metainfo/org.whatsduo.WhatsDuo.appdata.xml
%{_datadir}/dbus-1/services/org.whatsduo.WhatsDuo.service
%{_datadir}/icons/hicolor/scalable/apps/whatsduo.svg
%{_docdir}/whatsduo/README.md

%changelog
* Fri Dec 11 2026 SamraLabs - 1.12.0-1
- Phase 5a: signed declarative plugin/theme packages, capability-gated local
  plugin manager, signed release manifests with explicit update checks, D-Bus
  activation and packaging validation tooling. No new runtime dependencies.

* Fri Dec 11 2026 SamraLabs - 1.11.0-1
- Phase 4b: opt-in per-account worker processes with true proxy flags,
  capability negotiation, and a bounded Matrix official-API prototype. No new
  runtime dependencies; no WhatsApp message content is read.

* Fri Dec 11 2026 SamraLabs - 1.10.0-1
- Phase 4a advanced features: consent-gated AI text tools, per-request exact
  disclosure, Secret Service API keys, capability matrix, no new dependencies.

* Fri Dec 11 2026 SamraLabs - 1.9.0-1
- Phase 3 security release: encrypted configuration backups, best-effort secure
  session/cache wipe, permission audit, telemetry policy, cryptography dependency.

* Fri Dec 11 2026 SamraLabs - 1.8.0-1
- Phase 2 productivity release: clipboard-only templates, local account reminders,
  in-page find, notification-history filters, D-Bus actions and config schema v2.

* Fri Dec 11 2026 SamraLabs - 1.7.0-1
- Phase 1 foundation release: modular architecture, hardened multi-account isolation,
  D-Bus notifications, application lock, theme integration, Linux packaging metadata.
