"""Trusted public keys and bundled signed ecosystem examples.

The private halves of these example keys were generated ephemerally and
discarded. Production distributors MUST replace these anchors with keys they
control. No secret material is stored in this module.
"""

from __future__ import annotations

TRUSTED_PLUGIN_KEYS = {'whatsduo-example-plugins': '-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEAV8f+j8OM8fzI+2TqKhmxgsuluX0ivfwqYG/orlsr7zM=\n-----END PUBLIC KEY-----\n'}
TRUSTED_RELEASE_KEYS = {"whatsduo-example-release": '-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEAfUmiU+lWt5Pp5dDrn/XhDBfJ9H0aTNzZmzej4K4VrEU=\n-----END PUBLIC KEY-----\n'}
RELEASE_PUBLIC_KEY = '-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEAfUmiU+lWt5Pp5dDrn/XhDBfJ9H0aTNzZmzej4K4VrEU=\n-----END PUBLIC KEY-----\n'

# base64-encoded .wdplugin ZIPs; decode with
# whatsduo.core.ecosystem.decode_bundled_package().
EXAMPLE_PANEL_PACKAGE_B64 = 'UEsDBBQAAAAIAFe9i13jZWMSGQEAALsBAAANAAAAbWFuaWZlc3QuanNvbmWQwW7DIAyGXwVxTiJomjbktsNuu+04TZEBp2FNAAHZWk1795FM3Srt6P+zP2w+KXjTv2OIxlna8YLCkkYXaEefYQ7wBDLSgipnE9rUxxF2zSHD9jjUsm7YcOCSNUxyJbEFrer2wPcD40wg6mbfoBhqLZQajlILUe+OrazVAG12aowqGJ+2h+kDieZkURckIOjS2emaE40SAvFgcSJgNbEumcEoWIdK5RabyOjcucq6vF64emdsyrZtonqLWV1Qo3OCF5j9hOVGcnjGa7+BjxFS1Isrfzum5WTsevXZWH2T5XKGSw/e//0W5ZUQFVuRsf8Q323Iwoy5fvyxk5vMY5hNXJsj7V7oYqobub8xVtuR9LWg92qWzV/fUEsDBBQAAAAIAFe9i10pDO1GhwAAALQAAAAKAAAAcGFuZWwuanNvbiWOUQrDMAxDr2Ly3fUAu8G+uwsYR1tN07jEprSM3X1h/dJDCEmfFDgi3dNzVqcGzjer5aSNKwqJrXB6NVuJyfVdkSlDCjcO3dFTsvAbIz2ChGu1+FeQzBw+kMNdrXYSs0XRYYI0RJe2q4AWnE7WqJsZNZSLj2lIoVHQT03XJA5et4LrVPr+AFBLAwQUAAAACABXvYtdVrKW31oAAABYAAAADQAAAHNpZ25hdHVyZS5zaWcL8yxPSYzwKapyc3NPz9XPyEhK1nYJq0gNKTGsLPDLCjTKdDN3MTT0MXQ0Ncx0j0ouKijz94gKyTbNCQjIjSy3LHL2LPV2LwnODQww9ix2r8wp1HZxKre1BQBQSwECFAMUAAAACABXvYtd42VjEhkBAAC7AQAADQAAAAAAAAAAAAAAgAEAAAAAbWFuaWZlc3QuanNvblBLAQIUAxQAAAAIAFe9i10pDO1GhwAAALQAAAAKAAAAAAAAAAAAAACAAUQBAABwYW5lbC5qc29uUEsBAhQDFAAAAAgAV72LXVaylt9aAAAAWAAAAA0AAAAAAAAAAAAAAIAB8wEAAHNpZ25hdHVyZS5zaWdQSwUGAAAAAAMAAwCuAAAAeAIAAAAA'
EXAMPLE_THEME_PACKAGE_B64 = 'UEsDBBQAAAAIAFe9i13+nXRAEwEAAKkBAAANAAAAbWFuaWZlc3QuanNvbmWQQW/DIAyF/wrinEYkTUPJbYfddttxmiIDVsuaAAKytZr23+emqzZpFyT7+X1+5pNDdOM7puyC50NTcVjKMSQ+8GeYEzyBzrziJviCvoz5CO2uJ7EXzbbpwHYoZd/3qJWx2BrYtVbqBq0WplMClN5LabbK7KETW7HTUmlUEoCYFrNJLpZ1MX9g2R08WlaOOCO9UFigXMnRHJUJkZkwhSWxEk7oMwt+utTEoVzpEoPzhTCru37LxKy4s9TBM8xxws2qUPOEl3EVPmhFtkvY3CfitBycv557ct7eYVTOcB4hxt9v4k2tVC2ukvP/pKZdJQ9kHvjjjc7AGErK7syIaXb56sl8ePnJfbuMv1b8L08Q7usbUEsDBBQAAAAIAFe9i13Gozf1MgAAAD8AAAAKAAAAdGhlbWUuanNvbqtWSkxOTs0rUbJSUjZPNk1OS1PSgQrFl6RWgMXTwAAonpRflJJaBBIySTJOMzdSqgUAUEsDBBQAAAAIAFe9i10REc9BWgAAAFgAAAANAAAAc2lnbmF0dXJlLnNpZyuvyistS69yyzAuDzV1CzRMtswKLcyIyjfJDM7Pcs8oz3Z0yyryLsisCDbTDvVxdEkNT3VONHfxycx08/AyNMw30A/IM/IKyPFxMQoLD/MOSXHV93Qut7UFAFBLAQIUAxQAAAAIAFe9i13+nXRAEwEAAKkBAAANAAAAAAAAAAAAAACAAQAAAABtYW5pZmVzdC5qc29uUEsBAhQDFAAAAAgAV72LXcajN/UyAAAAPwAAAAoAAAAAAAAAAAAAAIABPgEAAHRoZW1lLmpzb25QSwECFAMUAAAACABXvYtdERHPQVoAAABYAAAADQAAAAAAAAAAAAAAgAGYAQAAc2lnbmF0dXJlLnNpZ1BLBQYAAAAAAwADAK4AAAAdAgAAAAA='
EXAMPLE_PLUGIN_PACKAGES = (EXAMPLE_PANEL_PACKAGE_B64, EXAMPLE_THEME_PACKAGE_B64)

EXAMPLE_SIGNED_RELEASE = {'format': 'whatsduo-release-v1', 'manifest': {'date': '2026-12-11', 'key_id': 'whatsduo-example-release', 'min_supported_version': '1.7.0', 'notes': 'Phase 8 adds user-initiated, local-only data lifecycle and bounded history retention controls, a standalone no-Qt CLI, a tenth Command Center tab, JSON/Markdown audit reports, D-Bus/shortcut/Preferences integration and privacy-invariant checks. Dry-run is the default; applying retention rewrites only known local JSON histories atomically. No network request, telemetry, chat content, credentials, cookies, account identifiers or session data are touched. No new runtime dependency is added.', 'url': 'https://github.com/mchkhawarshahzad/WhatsDuo/releases/tag/v1.15.0', 'version': '1.15.0'}, 'signature': '1LlHbrrEWjjEodaDv2eEVAq6N8YFRocSfLtsBBv2GLRe2c/NpHbKqdq0/T+sZj4u0hg+J/QtxeDFEulOEIZQCQ=='}
