import json, os, re, shutil, subprocess, sys, time
def resource_path(rel):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), rel)

def set_windows_autostart(enable=True):
    if sys.platform != "win32":
        return
    import winreg
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    exe_path = f'"{sys.executable}"' if getattr(sys, "frozen", False) else f'"{sys.executable}" "{os.path.abspath(__file__)}"'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS) as key:
            if enable:
                winreg.SetValueEx(key, "WhatsDuo", 0, winreg.REG_SZ, exe_path)
            else:
                winreg.DeleteValue(key, "WhatsDuo")
    except Exception:
        pass


os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--process-per-site --renderer-process-limit=2 --disable-dev-shm-usage "
    "--disable-breakpad --disable-crash-reporter "
    "--js-flags=--max-old-space-size=256"
)

from PyQt6.QtCore import QUrl, Qt, QEvent, QTimer
from PyQt6.QtGui import QAction, QIcon, QKeySequence, QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QPushButton, QStackedWidget, QSystemTrayIcon, QMenu, QFileDialog,
    QLabel, QInputDialog, QMessageBox
)
from PyQt6.QtWebEngineCore import QWebEngineProfile, QWebEnginePage, QWebEngineDownloadRequest, QWebEngineScript
from PyQt6.QtWebEngineWidgets import QWebEngineView

CHROME_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
WA_URL = "https://" + "web." + "whatsapp.com"
STUDIO_URL = "https://" + "samralabs.com"

def get_icon():
    for p in (resource_path("whatsduo.ico"), os.path.expanduser("~/WhatsDuo/whatsduo.svg")):
        if os.path.exists(p):
            return QIcon(p)
    return QIcon.fromTheme("internet-chat")

class ExternalLinkPage(QWebEnginePage):
    def __init__(self, profile, parent=None):
        super().__init__(profile, parent)
        self._popup_helper = None

    def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID):
        if message.startswith("__WHATSDUO_NOTIFY__:"):
            parts = message.split(":", 3)
            if len(parts) == 4:
                _, acc_label, title, body = parts
                full_title = f"[{acc_label}] {title}"
                body_text = body or "New message"
                sent = False
                if sys.platform.startswith("linux") and shutil.which("notify-send"):
                    try:
                        subprocess.Popen(["notify-send", "-a", "WhatsDuo", "-i", "whatsduo", "-u", "normal", full_title, body_text])
                        sent = True
                    except Exception:
                        pass
                if not sent:
                    tray = QApplication.instance().property("tray")
                    if tray:
                        tray.showMessage(full_title, body_text, get_icon(), 5000)
            return
        super().javaScriptConsoleMessage(level, message, lineNumber, sourceID)

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        host = url.host().lower()
        if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked and host and not host.endswith("whatsapp.com"):
            QDesktopServices.openUrl(url)
            return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def createWindow(self, win_type):
        # Catch target="_blank" external links and open them in the user's default browser
        helper = QWebEnginePage(self.profile(), self)
        def _open_and_cleanup(url):
            if url.isValid() and url.scheme() in ("http", "https"):
                QDesktopServices.openUrl(url)
            helper.deleteLater()
        helper.urlChanged.connect(_open_and_cleanup)
        self._popup_helper = helper
        return helper

class ChatSession(QWebEngineView):
    def __init__(self, account_label, profile_id, storage_dir):
        super().__init__()
        self.account_label = account_label
        self.profile_id = profile_id
        self.storage_dir = storage_dir
        self.is_loaded = False
        self.last_active = time.time()
        os.makedirs(storage_dir, exist_ok=True)

        self.profile = QWebEngineProfile(profile_id, self)
        self.profile.setPersistentStoragePath(storage_dir)
        self.profile.setCachePath(os.path.join(storage_dir, "cache"))
        self.profile.setHttpCacheMaximumSize(40 * 1024 * 1024)
        self.profile.setHttpUserAgent(CHROME_UA)
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
        self.profile.setNotificationPresenter(self.show_notification)
        self.profile.downloadRequested.connect(self.handle_download)

        self.web_page = ExternalLinkPage(self.profile, self)
        self.web_page.featurePermissionRequested.connect(self.on_permission)
        script = QWebEngineScript()
        script.setName("WhatsDuoSmartNotify")
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setRunsOnSubFrames(False)
        safe_label = json.dumps(account_label)
        js_body = r'''(function() {
            const acc = __ACC_LABEL__;
            const alertedKeys = new Set();
            const bootTime = Date.now();

            function sendAlertOnce(title, body, uniqueId) {
                if ((Date.now() - bootTime) < 6000) return;
                const t = String(title || "WhatsApp").split(":").join(" ").trim();
                const b = String(body || "New message").split("\n").join(" ").trim();
                const key = uniqueId || (t + "|" + b);
                if (alertedKeys.has(key)) return;
                alertedKeys.add(key);
                console.log("__WHATSDUO_NOTIFY__:" + acc + ":" + t + ":" + b);
            }

            function WhatsDuoNotification(title, options) {
                options = options || {};
                this.title = title || "WhatsApp";
                this.body = options.body || "";
                // Skip archived group media spam and generic "X unread message(s)" summaries
                if (this.title === "Photo" || this.title === "Sticker" || this.title === "GIF") return;
                if (/^\d+\s+unread\s+messages?$/i.test(this.body.trim())) return;
                sendAlertOnce(this.title, this.body, "NAT|" + this.title + "|" + this.body + "|" + Math.floor(Date.now() / 60000));
            }
            WhatsDuoNotification.permission = "granted";
            WhatsDuoNotification.requestPermission = function(cb) {
                if (cb) cb("granted");
                return Promise.resolve("granted");
            };
            WhatsDuoNotification.prototype.close = function() {};
            WhatsDuoNotification.prototype.addEventListener = function() {};
            WhatsDuoNotification.prototype.removeEventListener = function() {};
            window.Notification = WhatsDuoNotification;

            function isBrandNewClockTime(timeStr) {
                const m = timeStr.match(/^(\d{1,2}):(\d{2})\s*(AM|PM)?$/i);
                if (!m) return false;
                let hh = parseInt(m[1], 10);
                const mm = parseInt(m[2], 10);
                const ampm = (m[3] || "").toUpperCase();
                if (ampm === "PM" && hh < 12) hh += 12;
                if (ampm === "AM" && hh === 12) hh = 0;
                const now = new Date();
                const msgMins = hh * 60 + mm;
                const nowMins = now.getHours() * 60 + now.getMinutes();
                return Math.abs(nowMins - msgMins) <= 1;
            }

            setInterval(() => {
                const pane = document.getElementById("pane-side");
                if (!pane) return;
                const isWarmup = (Date.now() - bootTime) < 7000;

                const nameSpans = pane.querySelectorAll("span[dir='auto'][title]");
                nameSpans.forEach((nameSpan) => {
                    const sender = (nameSpan.getAttribute("title") || "").trim();
                    if (!sender || ["Archived", "Photo", "Sticker", "GIF", "Video", "Audio"].includes(sender)) return;

                    // Stop at the exact single chat row (the smallest ancestor containing a clock/date timestamp)
                    let row = nameSpan.parentElement;
                    while (row && row !== pane) {
                        const txt = row.innerText || "";
                        if (/\b(\d{1,2}:\d{2}|Yesterday|Today|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|\d{1,2}\/\d{1,2}\/\d{2,4})\b/i.test(txt)) {
                            break;
                        }
                        row = row.parentElement;
                    }
                    if (!row || row === pane) return;
                    if (row.querySelector("[data-icon='muted']")) return;

                    const isOutgoing = !!row.querySelector("[data-icon='msg-check'], [data-icon='msg-dblcheck'], [data-icon='msg-time']");
                    const lines = (row.innerText || "").split("\n").map(s => s.trim()).filter(Boolean);
                    const timeStr = lines.find(t => /^\d{1,2}:\d{2}(\s*(AM|PM))?$/i.test(t)) || "";
                    const filtered = lines.filter(t =>
                        t !== sender &&
                        t !== timeStr &&
                        !/^\d+$/.test(t) &&
                        !/^(yesterday|today|typing\.\.\.|recording audio\.\.\.|\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4}|monday|tuesday|wednesday|thursday|friday|saturday|sunday)$/i.test(t)
                    );
                    const preview = filtered.length ? filtered.join(" ") : "";
                    if (!preview || !timeStr) return;

                    const uniqueKey = "DOM|" + sender + "|" + timeStr + "|" + preview;
                    if (isWarmup || isOutgoing || !isBrandNewClockTime(timeStr)) {
                        alertedKeys.add(uniqueKey);
                        return;
                    }
                    sendAlertOnce(sender, preview, uniqueKey);
                });
            }, 900);
        })();'''.replace("__ACC_LABEL__", safe_label)
        script.setSourceCode(js_body)
        self.profile.scripts().insert(script)
        self.unread_count = 0
        self.titleChanged.connect(self.on_title_changed)
        self.setPage(self.web_page)

    def ensure_loaded(self):
        self.last_active = time.time()
        if not self.is_loaded:
            self.load(QUrl(WA_URL))
            self.is_loaded = True

    def on_title_changed(self, title):
        m = re.match(r"^\((\d+)\)", title.strip())
        count = int(m.group(1)) if m else 0
        if not getattr(self, "_title_primed", False):
            self.unread_count = count
            if count > 0:
                self._title_primed = True
            return
        win = self.window()
        is_focused = (win.isActiveWindow() and (win.stack.currentWidget() is self)) if win else False
        if False and count > self.unread_count and not is_focused:
            alert_title = f"[{self.account_label}] WhatsApp"
            alert_body = "You have 1 new message" if count == 1 else f"You have {count} unread chats"
            if hasattr(self, "_dispatch_os_banner"):
                self._dispatch_os_banner(alert_title, alert_body)
            elif sys.platform.startswith("linux") and shutil.which("notify-send"):
                subprocess.Popen(["notify-send", "-a", "WhatsDuo", "-i", "whatsduo", "-u", "normal", "-t", "6000", alert_title, alert_body])
        self.unread_count = count

    def suspend_session(self):
        if self.is_loaded:
            self.setUrl(QUrl("about:blank"))
            self.profile.clearHttpCache()
            self.is_loaded = False

    def on_permission(self, origin, feature):
        self.web_page.setFeaturePermission(origin, feature, QWebEnginePage.PermissionPolicy.PermissionGrantedByUser)

    def show_notification(self, notification):
        title = f"[{self.account_label}] {notification.title()}"
        body = notification.message() or "New message"
        self._dispatch_os_banner(title, body)
        notification.show()

    def _dispatch_os_banner(self, title, body):
        sent = False
        if sys.platform.startswith("linux"):
            if shutil.which("gdbus"):
                try:
                    subprocess.Popen([
                        "gdbus", "call", "--session",
                        "--dest=org.freedesktop.Notifications",
                        "--object-path=/org/freedesktop/Notifications",
                        "--method=org.freedesktop.Notifications.Notify",
                        "WhatsDuo", "0", "whatsduo", title, body, "[]", "{}", "6000"
                    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    sent = True
                except Exception:
                    pass
            if not sent and shutil.which("notify-send"):
                try:
                    subprocess.Popen(["notify-send", "-a", "WhatsDuo", "-i", "whatsduo", "-u", "critical", "-t", "6000", title, body])
                    sent = True
                except Exception:
                    pass
        if not sent:
            tray = QApplication.instance().property("tray")
            if tray:
                tray.showMessage(title, body, get_icon(), 6000)

    def handle_download(self, download: QWebEngineDownloadRequest):
        default_path = os.path.join(os.path.expanduser("~/Downloads"), download.downloadFileName())
        save_path, _ = QFileDialog.getSaveFileName(self, "Save File", default_path)
        if save_path:
            download.setDownloadDirectory(os.path.dirname(save_path))
            download.setDownloadFileName(os.path.basename(save_path))
            download.accept()
class WhatsDuoWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WhatsDuo")
        self.setWindowIcon(get_icon())
        self.resize(1240, 780)
        self.base_dir = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~/.local/share")), "WhatsDuo")
        os.makedirs(self.base_dir, exist_ok=True)
        if not os.path.exists(os.path.join(self.base_dir, ".autostart_init")):
            set_windows_autostart(True)
            open(os.path.join(self.base_dir, ".autostart_init"), "w").close()
        os.makedirs(self.base_dir, exist_ok=True)
        self.config_path = os.path.join(self.base_dir, "accounts.json")
        self.accounts = self.load_accounts()

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.sidebar = QWidget()
        self.sidebar.setFixedWidth(155)
        self.sidebar.setStyleSheet("background-color: #111b21;")
        side_layout = QVBoxLayout(self.sidebar)
        side_layout.setContentsMargins(10, 14, 10, 12)
        side_layout.setSpacing(8)

        brand = QLabel("WhatsDuo")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.setStyleSheet("color: #00a884; font-size: 16px; font-weight: bold; padding-bottom: 6px;")
        side_layout.addWidget(brand)

        self.account_btn_layout = QVBoxLayout()
        self.account_btn_layout.setSpacing(8)
        side_layout.addLayout(self.account_btn_layout)

        add_btn = QPushButton("+ Add Account")
        add_btn.setStyleSheet("QPushButton { color: #00a884; background-color: transparent; border: 1px dashed #00a884; border-radius: 8px; padding: 9px; font-weight: bold; } QPushButton:hover { background-color: #1d2b32; }")
        add_btn.clicked.connect(self.add_account)
        side_layout.addWidget(add_btn)

        side_layout.addStretch()

        hint = QLabel("Alt+1..9  Switch\nAlt+S  Hide Bar")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: #8696a0; font-size: 11px; padding-bottom: 4px;")
        side_layout.addWidget(hint)

        free_ram_btn = QPushButton("Free RAM")
        free_ram_btn.setStyleSheet("color: #53bdeb; background: #202c33; border-radius: 6px; padding: 8px; font-weight: bold;")
        free_ram_btn.clicked.connect(self.free_inactive_memory)
        side_layout.addWidget(free_ram_btn)

        reload_btn = QPushButton("Reload (F5)")
        reload_btn.setShortcut(QKeySequence("F5"))
        reload_btn.setStyleSheet("color: #e9edef; background: #202c33; border-radius: 6px; padding: 8px;")
        reload_btn.clicked.connect(self.reload_active)
        side_layout.addWidget(reload_btn)

        remove_btn = QPushButton("Remove Active")
        remove_btn.setStyleSheet("color: #f15c6d; background: #202c33; border-radius: 6px; padding: 8px;")
        remove_btn.clicked.connect(self.remove_current_account)
        side_layout.addWidget(remove_btn)

        dev_btn = QPushButton("Developed by\nSamraLabs")
        dev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        dev_btn.setToolTip("Visit SamraLabs.com (v1.8.5)")
        dev_btn.setStyleSheet("QPushButton { color: #8696a0; background: #182229; border: 1px solid #202c33; border-radius: 6px; padding: 6px; font-size: 11px; } QPushButton:hover { color: #00a884; border-color: #00a884; }")
        dev_btn.clicked.connect(self.show_about)
        side_layout.addWidget(dev_btn)

        self.toggle_btn = QPushButton("◀")
        self.toggle_btn.setFixedWidth(26)
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.setToolTip("Hide / Show Sidebar (Alt+S or Ctrl+B)")
        self.toggle_btn.setStyleSheet("QPushButton { background-color: #182229; color: #00a884; border: none; border-left: 1px solid #2a3942; border-right: 2px solid #00a884; font-weight: bold; font-size: 15px; } QPushButton:hover { background-color: #00a884; color: #111b21; }")
        self.toggle_btn.clicked.connect(self.toggle_sidebar)

        self.stack = QStackedWidget()
        self.buttons = []
        for acc in self.accounts:
            self._create_tab(acc["name"], acc["id"])

        main_layout.addWidget(self.sidebar)
        main_layout.addWidget(self.toggle_btn)
        main_layout.addWidget(self.stack)

        self._refresh_button_labels()
        if self.buttons:
            self.switch_account(0)
        QApplication.instance().installEventFilter(self)

        self.idle_timer = QTimer(self)
        self.idle_timer.timeout.connect(self.auto_sleep_idle)
        self.idle_timer.start(180_000)

    def show_about(self):
        box = QMessageBox(self)
        box.setWindowTitle("About WhatsDuo")
        box.setIconPixmap(get_icon().pixmap(64, 64))
        box.setText("<b>WhatsDuo v1.8.5</b><br>Lightweight Multi-Account Desktop Client")
        box.setInformativeText("Developed by <b>SamraLabs</b><br>Website: <a href='https://samralabs.com'>samralabs.com</a>")
        visit_btn = box.addButton("Visit SamraLabs.com", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == visit_btn:
            QDesktopServices.openUrl(QUrl(STUDIO_URL))

    def _wake_second_account(self):
        if self.stack.count() > 1:
            w = self.stack.widget(1)
            if w and not w.is_loaded:
                w.ensure_loaded()
                self._refresh_button_labels()

    def reload_active(self):
        w = self.stack.currentWidget()
        if w:
            w.is_loaded = True
            w.load(QUrl(WA_URL))

    def free_inactive_memory(self):
        active_idx = self.stack.currentIndex()
        slept = 0
        for i in range(self.stack.count()):
            w = self.stack.widget(i)
            if i != active_idx and w.is_loaded:
                w.suspend_session()
                slept += 1
            else:
                w.profile.clearHttpCache()
        self._refresh_button_labels()
        QMessageBox.information(self, "Memory Freed", f"Suspended {slept} inactive account(s) and cleared browser caches.")

    def auto_sleep_idle(self):
        active_idx = self.stack.currentIndex()
        now = time.time()
        changed = False
        for i in range(self.stack.count()):
            w = self.stack.widget(i)
            if i != active_idx and w.is_loaded and (now - w.last_active) > 900:
                w.suspend_session()
                changed = True
        if changed:
            self._refresh_button_labels()

    def toggle_sidebar(self):
        visible = not self.sidebar.isVisible()
        self.sidebar.setVisible(visible)
        self.toggle_btn.setText("◀" if visible else "▶")

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and self.isActiveWindow():
            mods = event.modifiers()
            key = event.key()
            if (mods & Qt.KeyboardModifier.AltModifier) or (mods & Qt.KeyboardModifier.ControlModifier):
                if Qt.Key.Key_1 <= key <= Qt.Key.Key_9:
                    idx = key - Qt.Key.Key_1
                    if idx < len(self.buttons):
                        self.switch_account(idx)
                        return True
                elif key in (Qt.Key.Key_Tab, Qt.Key.Key_Right):
                    self.next_account()
                    return True
                elif key in (Qt.Key.Key_Backtab, Qt.Key.Key_Left):
                    self.prev_account()
                    return True
                elif (mods & Qt.KeyboardModifier.AltModifier) and key == Qt.Key.Key_S:
                    self.toggle_sidebar()
                    return True
                elif (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_B:
                    self.toggle_sidebar()
                    return True
        return super().eventFilter(obj, event)

    def _refresh_button_labels(self):
        for i, btn in enumerate(self.buttons):
            name = self.accounts[i]["name"]
            w = self.stack.widget(i)
            sleep_tag = " 💤" if (w and not w.is_loaded) else ""
            if i < 9:
                btn.setText(f"{i + 1}. {name}{sleep_tag}")
                btn.setShortcut(QKeySequence(f"Alt+{i + 1}"))
                btn.setToolTip(f"Switch to {name} (Alt+{i + 1})")
            else:
                btn.setText(f"{name}{sleep_tag}")
                btn.setToolTip(name)

    def next_account(self):
        if len(self.buttons) > 1:
            self.switch_account((self.stack.currentIndex() + 1) % len(self.buttons))

    def prev_account(self):
        if len(self.buttons) > 1:
            self.switch_account((self.stack.currentIndex() - 1) % len(self.buttons))

    def load_accounts(self):
        if os.path.exists(self.config_path):
            with open(self.config_path, "r") as f:
                data = json.load(f)
                if data:
                    return data
        defaults = [{"id": "profile_1", "name": "Personal"}, {"id": "profile_2", "name": "Work"}]
        self.save_accounts(defaults)
        return defaults

    def save_accounts(self, data=None):
        with open(self.config_path, "w") as f:
            json.dump(data if data is not None else self.accounts, f, indent=2)

    def _create_tab(self, name, profile_id):
        btn = QPushButton(name)
        btn.setCheckable(True)
        btn.setStyleSheet("QPushButton { color: #e9edef; background-color: #202c33; border: none; border-radius: 8px; padding: 10px; font-weight: bold; text-align: left; } QPushButton:checked { background-color: #00a884; color: #111b21; } QPushButton:hover { background-color: #2a3942; }")
        btn.clicked.connect(lambda checked, b=btn: self.switch_account(self.buttons.index(b)))
        self.account_btn_layout.addWidget(btn)
        self.buttons.append(btn)
        view = ChatSession(name, profile_id, os.path.join(self.base_dir, profile_id))
        self.stack.addWidget(view)

    def add_account(self):
        name, ok = QInputDialog.getText(self, "Add Account", "Account name (e.g., Business, Support):")
        if ok and name.strip():
            clean_name = name.strip()
            slug = re.sub(r"[^a-zA-Z0-9_-]", "_", clean_name.lower())
            profile_id = f"profile_{slug}_{os.urandom(2).hex()}"
            self.accounts.append({"id": profile_id, "name": clean_name})
            self.save_accounts()
            self._create_tab(clean_name, profile_id)
            self._refresh_button_labels()
            self.switch_account(len(self.buttons) - 1)

    def remove_current_account(self):
        if len(self.accounts) <= 1:
            QMessageBox.warning(self, "Cannot Remove", "You must keep at least one account.")
            return
        idx = self.stack.currentIndex()
        acc = self.accounts[idx]
        reply = QMessageBox.question(self, "Remove Account", f"Remove '{acc['name']}' and log out its saved session?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            btn = self.buttons.pop(idx)
            self.account_btn_layout.removeWidget(btn)
            btn.deleteLater()
            widget = self.stack.widget(idx)
            self.stack.removeWidget(widget)
            widget.deleteLater()
            self.accounts.pop(idx)
            self.save_accounts()
            shutil.rmtree(os.path.join(self.base_dir, acc["id"]), ignore_errors=True)
            self._refresh_button_labels()
            self.switch_account(max(0, idx - 1))

    def switch_account(self, index):
        self.stack.setCurrentIndex(index)
        w = self.stack.widget(index)
        if w:
            w.ensure_loaded()
        for i, btn in enumerate(self.buttons):
            btn.setChecked(i == index)
        self._refresh_button_labels()

    def closeEvent(self, event):
        event.ignore()
        self.hide()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(get_icon())
    window = WhatsDuoWindow()
    tray = QSystemTrayIcon(get_icon(), app)
    menu = QMenu()
    show_action = QAction("Open WhatsDuo", window)
    show_action.triggered.connect(window.showNormal)
    quit_action = QAction("Quit", window)
    quit_action.triggered.connect(app.quit)
    menu.addAction(show_action)
    menu.addAction(quit_action)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: window.showNormal() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.show()
    app.setProperty("tray", tray)
    window.show()
    sys.exit(app.exec())
