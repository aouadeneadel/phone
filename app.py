# -*- coding: utf-8 -*-
"""
ADB Essentiel – v3 (PyQt5 + CLI + Banque du Numérique)

Nouveautés :
- Export JSON/CSV des informations essentielles
- Mode CLI (sans UI) qui imprime les 8 lignes essentielles
- Bouton « Copier dans le presse‑papier »
- Indicateur batterie graphique (icône dessinée + couleur selon %)
- Fenêtre "Appeler Banque du Numérique" :
  * Changer le fond d'écran
  * Changer le lanceur (launcher) par défaut

Prérequis :
- ADB dans le PATH (adb devices)
- Débogage USB activé sur l'appareil Android
- pip install PyQt5

Lancer UI :
    python adb_essentiel.py
Mode CLI :
    python adb_essentiel.py --cli
"""

import sys
import re
import json
import csv
import subprocess
import math
from pathlib import Path
from datetime import datetime
from typing import Dict, List

from PyQt5 import QtCore, QtGui, QtWidgets




# Conversion "1K/1M/1G/1T" -> octets (insensible à la casse)
def parse_size_to_bytes(s: str) -> float:
    if not s:
        return 0.0
    s = s.strip().upper().replace(',', '')
    m = re.match(r'^([0-9]*\.?[0-9]+)\s*([KMGT]?B?)?$', s)
    if not m:
        return 0.0
    val = float(m.group(1))
    unit = (m.group(2) or '').replace('B', '')
    factor = {
        '': 1,
        'K': 1024,
        'M': 1024**2,
        'G': 1024**3,
        'T': 1024**4,
    }.get(unit, 1)
    return val * factor

def format_gb(bytes_val: float) -> str:
    gb = bytes_val / (1024**3)
    return f'{gb:.2f} GB'


# ------------------------------ ADB helpers ------------------------------
def run(cmd, timeout=10):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()


def adb_ok():
    p = subprocess.run(["adb", "version"], capture_output=True, text=True)
    return p.returncode == 0


def device_ok():
    out = run(["adb", "devices"]) or ""
    return any("\tdevice" in line for line in out.splitlines())


# ------------------------------ Parsers (Device Info) ------------------------------
ESSENTIAL_KEYS = (
    "Modèle", "Marque", "Version Android", "Numéro de série",
    "Batterie", "Résolution écran", "Stockage", "RAM"
)


def get_props() -> Dict[str, str]:
    model = run(["adb", "shell", "getprop", "ro.product.model"])
    brand = run(["adb", "shell", "getprop", "ro.product.brand"])
    android = run(["adb", "shell", "getprop", "ro.build.version.release"])
    serial = run(["adb", "get-serialno"])
    return dict(model=model, brand=brand, android=android, serial=serial)


def get_battery() -> Dict[str, str]:
    raw = run(["adb", "shell", "dumpsys", "battery"]) or ""
    def find(field):
        for l in raw.splitlines():
            if l.strip().lower().startswith(field):
                return l.split(":")[-1].strip()
        return ""
    level = find("level")
    ac = find("ac powered")
    usb = find("usb powered")
    status = find("status")
    charging = "Oui" if (ac.lower() == "true" or usb.lower() == "true" or status == "2") else "Non"
    return {"level": level or "", "charging": charging}


def get_screen() -> str:
    size = run(["adb", "shell", "wm", "size"])
    m = re.search(r"Physical size:\s*(\d+)\s*x\s*(\d+)", size)
    if m:
        return f"{m.group(1)} x {m.group(2)} px"
    return size or ""


def parse_df_table(raw):
    lines = [l for l in (raw or "").splitlines() if l.strip()]
    rows = []
    for l in lines:
        toks = l.split()
        if len(toks) >= 6 and toks[-1].startswith("/"):
            rows.append({
                "fs": toks[0], "size": toks[1], "used": toks[2], "avail": toks[3], "usep": toks[4], "mount": toks[5]
            })
    return rows


def get_storage() -> str:
    raw = run(["adb", "shell", "df", "-h", "/data", "/sdcard"]) or ""
    rows = parse_df_table(raw)
    out_lines = []
    for r in rows:
        total_b = parse_size_to_bytes(r['size'])
        avail_b = parse_size_to_bytes(r['avail'])
        used_pct = r['usep']
        out_lines.append(
            f"{r['mount']}: Libre {format_gb(avail_b)} / Total {format_gb(total_b)} ({used_pct} utilisé)"
        )
    return "\n".join(out_lines) if out_lines else ""


def get_ram() -> str:
    mem = run(["adb", "shell", "dumpsys", "meminfo"]) or ""
    total_line = ""; free_line = ""

    for l in mem.splitlines():
        if "Total RAM" in l:
            total_line = l.split(":")[-1].strip()
        elif "Free RAM" in l:
            free_line = l.split(":")[-1].strip()

    def any_to_bytes(s):
        s = s.strip()
        if re.search(r'\bMB\b', s, re.I):
            num = float(re.findall(r'([0-9]*\.?[0-9]+)', s)[0])
            return num * 1024**2
        if re.search(r'\bGB\b', s, re.I):
            num = float(re.findall(r'([0-9]*\.?[0-9]+)', s)[0])
            return num * 1024**3
        if re.search(r'\bK\s*B?\b', s, re.I) or re.search(r'\bkB\b', s):
            num = float(re.findall(r'([0-9]*\.?[0-9]+)', s)[0])
            return num * 1024
        return parse_size_to_bytes(s)

    total_b = any_to_bytes(total_line) if total_line else 0.0
    free_b  = any_to_bytes(free_line)  if free_line  else 0.0

    return f"Libre {format_gb(free_b)} / Total {format_gb(total_b)}"


def get_essentials() -> Dict[str, str]:
    props = get_props()
    batt = get_battery()
    scr = get_screen()
    stor = get_storage()
    ram = get_ram()
    return {
        "Modèle": props.get("model", ""),
        "Marque": props.get("brand", ""),
        "Version Android": props.get("android", ""),
        "Numéro de série": props.get("serial", ""),
        "Batterie": f"{batt['level']}% (En charge: {batt['charging']})",
        "Résolution écran": scr,
        "Stockage": stor,
        "RAM": ram,
    }


# ------------------------------ Banque du Numérique helpers ------------------------------
def get_installed_launchers() -> List[str]:
    """Récupère la liste des launchers installés"""
    raw = run(["adb", "shell", "pm", "list", "packages"]) or ""
    launchers = []
    launcher_keywords = ["launcher", "home", "trebuchet", "action", "adw", "nova", "apex"]
    
    for pkg in raw.splitlines():
        pkg = pkg.replace("package:", "").strip()
        if any(kw in pkg.lower() for kw in launcher_keywords):
            launchers.append(pkg)
    
    return sorted(launchers)


def set_wallpaper(image_path: str) -> bool:
    """Change le fond d'écran via un fichier local"""
    try:
        # Pousse l'image sur l'appareil
        tmp_path = "/sdcard/temp_wallpaper.jpg"
        run(["adb", "push", image_path, tmp_path])
        
        # Applique comme fond d'écran
        run(["adb", "shell", "am", "start", "-a", "android.intent.action.SET_WALLPAPER", 
             f"--es", "mimeType", "image/jpeg"])
        
        return True
    except Exception as e:
        return False


def set_default_launcher(package_name: str) -> bool:
    """Change le launcher par défaut"""
    try:
        # Alternative : forcer via pm command (nécessite des droits)
        run(["adb", "shell", "cmd", "package", "set-default-home", package_name])
        return True
    except Exception as e:
        return False


def install_apk(apk_path: str) -> tuple[bool, str]:
    """Installe un APK sur l'appareil"""
    try:
        result = subprocess.run(
            ["adb", "install", apk_path],
            capture_output=True, text=True, timeout=60
        )
        if result.returncode == 0:
            return True, "APK installé avec succès"
        else:
            error = result.stderr or result.stdout
            return False, error
    except subprocess.TimeoutExpired:
        return False, "Timeout lors de l'installation"
    except Exception as e:
        return False, str(e)


def uninstall_package(package_name: str) -> tuple[bool, str]:
    """Désinstalle un package"""
    try:
        result = subprocess.run(
            ["adb", "uninstall", package_name],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode == 0:
            return True, "Package désinstallé"
        else:
            return False, result.stderr or result.stdout
    except Exception as e:
        return False, str(e)


def get_default_launcher() -> str:
    """Récupère le launcher par défaut actuel"""
    try:
        result = run(["adb", "shell", "getprop", "ro.com.google.clientidbase"]) or ""
        # Essai alternatif
        home = run(["adb", "shell", "dumpsys", "package", "preferred-activities"]) or ""
        for line in home.splitlines():
            if "android.intent.category.HOME" in line:
                return line
        return "Inconnu"
    except:
        return "Inconnu"


# ------------------------------ Battery Widget ------------------------------
class BatteryWidget(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._percent = 0
        self._charging = False
        self.setMinimumHeight(28)

    def setState(self, percent: int, charging: bool):
        try:
            self._percent = max(0, min(100, int(percent)))
        except Exception:
            self._percent = 0
        self._charging = bool(charging)
        self.update()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        rect = self.rect().adjusted(6, 6, -6, -6)
        
        if self._percent >= 80:
            fill = QtGui.QColor("#2ECC71")
        elif self._percent >= 30:
            fill = QtGui.QColor("#F39C12")
        else:
            fill = QtGui.QColor("#E74C3C")
        
        body = QtCore.QRectF(rect.left(), rect.top(), rect.width()*0.9, rect.height())
        tip = QtCore.QRectF(body.right()+2, rect.top()+rect.height()*0.3, rect.width()*0.05, rect.height()*0.4)
        
        p.setPen(QtGui.QPen(QtGui.QColor("#444"), 2))
        p.setBrush(QtGui.QBrush(QtGui.QColor("#FFFFFF")))
        p.drawRoundedRect(body, 6, 6)
        p.drawRoundedRect(tip, 2, 2)
        
        fill_rect = QtCore.QRectF(body.left()+3, body.top()+3, (body.width()-6)*self._percent/100.0, body.height()-6)
        p.setBrush(fill)
        p.setPen(QtCore.Qt.NoPen)
        p.drawRoundedRect(fill_rect, 4, 4)
        
        p.setPen(QtGui.QColor("#222"))
        font = p.font(); font.setBold(True); p.setFont(font)
        txt = f"{self._percent}%" + (" ⚡" if self._charging else "")
        p.drawText(body, QtCore.Qt.AlignCenter, txt)


# ------------------------------ Banque du Numérique Window ------------------------------
class BanqueNumeriquWindow(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Appeler Banque du Numérique")
        self.resize(700, 650)
        self.setStyleSheet("""
        QDialog { background: linear-gradient(135deg, #fff5f0 0%, #ffe8d6 100%); }
        QWidget { font-size: 14px; }
        QGroupBox { 
            font-weight: bold; 
            border: 2px solid #FF8C00; 
            border-radius: 8px; 
            margin-top: 12px; 
            background: #FFF8F0;
            color: #CC5200;
        }
        QGroupBox::title { 
            subcontrol-origin: margin; 
            left: 10px; 
            padding: 0 6px; 
            background: linear-gradient(90deg, #FF8C00, #FFA500);
            color: white;
            font-weight: bold;
            border-radius: 4px;
        }
        QPushButton { 
            background: linear-gradient(135deg, #FF8C00, #FFA500); 
            color: white; 
            border-radius: 6px; 
            padding: 10px 14px;
            border: none;
            font-weight: bold;
        }
        QPushButton:hover { 
            background: linear-gradient(135deg, #E67E00, #FF9500);
        }
        QPushButton:pressed {
            background: linear-gradient(135deg, #CC6600, #E67E00);
        }
        QPushButton#btnInstall { 
            background: linear-gradient(135deg, #27AE60, #2ECC71); 
        }
        QPushButton#btnInstall:hover { 
            background: linear-gradient(135deg, #1E8449, #27AE60);
        }
        QComboBox { 
            padding: 8px; 
            border: 2px solid #FFB366; 
            border-radius: 4px;
            background: white;
            color: #333;
        }
        QComboBox::drop-down {
            border: none;
            background: #FF8C00;
        }
        QLineEdit {
            border: 2px solid #FFB366;
            border-radius: 4px;
            padding: 6px;
            background: white;
        }
        """)
        
        layout = QtWidgets.QVBoxLayout(self)
        
        # Section Installation APK
        gb_install = QtWidgets.QGroupBox("Installer un APK (Launcher)")
        vb_install = QtWidgets.QVBoxLayout(gb_install)
        
        hb_install = QtWidgets.QHBoxLayout()
        self.lbl_apk = QtWidgets.QLabel("Aucun fichier sélectionné")
        self.btn_browse_apk = QtWidgets.QPushButton("Parcourir…")
        self.btn_browse_apk.clicked.connect(self.browse_apk)
        self.btn_install_apk = QtWidgets.QPushButton("📦 Installer APK")
        self.btn_install_apk.setObjectName("btnInstall")
        self.btn_install_apk.clicked.connect(self.install_apk_file)
        
        hb_install.addWidget(self.lbl_apk, stretch=1)
        hb_install.addWidget(self.btn_browse_apk)
        hb_install.addWidget(self.btn_install_apk)
        vb_install.addLayout(hb_install)
        
        self.apk_path = None
        layout.addWidget(gb_install)
        
        # Section Fond d'écran
        gb_wallpaper = QtWidgets.QGroupBox("Changer le fond d'écran")
        vb_wall = QtWidgets.QVBoxLayout(gb_wallpaper)
        
        hb_wall = QtWidgets.QHBoxLayout()
        self.lbl_wallpaper = QtWidgets.QLabel("Aucun fichier sélectionné")
        self.btn_browse_wall = QtWidgets.QPushButton("Parcourir…")
        self.btn_browse_wall.clicked.connect(self.browse_wallpaper)
        self.btn_apply_wall = QtWidgets.QPushButton("🖼 Appliquer le fond d'écran")
        self.btn_apply_wall.clicked.connect(self.apply_wallpaper)
        
        hb_wall.addWidget(self.lbl_wallpaper, stretch=1)
        hb_wall.addWidget(self.btn_browse_wall)
        hb_wall.addWidget(self.btn_apply_wall)
        vb_wall.addLayout(hb_wall)
        
        self.wallpaper_path = None
        layout.addWidget(gb_wallpaper)
        
        # Section Launcher
        gb_launcher = QtWidgets.QGroupBox("Changer le lanceur (Launcher)")
        vb_launch = QtWidgets.QVBoxLayout(gb_launcher)
        
        hb_current = QtWidgets.QHBoxLayout()
        lbl_current_title = QtWidgets.QLabel("Launcher actuel :")
        self.lbl_current_launcher = QtWidgets.QLabel("Chargement…")
        self.lbl_current_launcher.setStyleSheet("font-weight: bold; color: #FF8C00;")
        hb_current.addWidget(lbl_current_title)
        hb_current.addWidget(self.lbl_current_launcher)
        hb_current.addStretch()
        vb_launch.addLayout(hb_current)
        
        hb_select = QtWidgets.QHBoxLayout()
        lbl_select = QtWidgets.QLabel("Sélectionner un launcher :")
        self.combo_launcher = QtWidgets.QComboBox()
        self.combo_launcher.addItem("Chargement…")
        self.btn_refresh_launch = QtWidgets.QPushButton("Rafraîchir")
        self.btn_refresh_launch.clicked.connect(self.refresh_launchers)
        self.btn_set_launcher = QtWidgets.QPushButton("Appliquer")
        self.btn_set_launcher.clicked.connect(self.set_launcher)
        
        hb_select.addWidget(lbl_select)
        hb_select.addWidget(self.combo_launcher, stretch=1)
        hb_select.addWidget(self.btn_refresh_launch)
        hb_select.addWidget(self.btn_set_launcher)
        vb_launch.addLayout(hb_select)
        
        layout.addWidget(gb_launcher)
        
        # Statut
        self.lbl_status = QtWidgets.QLabel("Prêt")
        self.lbl_status.setStyleSheet("color: #FF8C00; font-weight: bold; padding: 8px; background: #FFF8F0; border-radius: 4px;")
        layout.addWidget(self.lbl_status)
        
        layout.addStretch()
        
        # Boutons inférieur
        hb_footer = QtWidgets.QHBoxLayout()
        btn_close = QtWidgets.QPushButton("Fermer")
        btn_close.clicked.connect(self.close)
        hb_footer.addStretch()
        hb_footer.addWidget(btn_close)
        layout.addLayout(hb_footer)
        
        self.refresh_launchers()
    
    def browse_wallpaper(self):
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Sélectionner une image", "",
            "Images (*.jpg *.jpeg *.png *.gif);;Tous les fichiers (*)"
        )
        if fn:
            self.wallpaper_path = fn
            self.lbl_wallpaper.setText(Path(fn).name)
        if not self.wallpaper_path:
            QtWidgets.QMessageBox.warning(self, "Erreur", "Veuillez d'abord sélectionner une image")
            return
        
        self.lbl_status.setText("Application du fond d'écran…")
        QtWidgets.QApplication.processEvents()
        
        if set_wallpaper(self.wallpaper_path):
            self.lbl_status.setText("✔ Fond d'écran appliqué avec succès")
        else:
            self.lbl_status.setText("✘ Erreur lors de l'application")
    
    def apply_wallpaper(self):
        if not self.wallpaper_path:
            QtWidgets.QMessageBox.warning(self, "Erreur", "Veuillez d'abord sélectionner une image")
            return
        
        self.lbl_status.setText("Application du fond d'écran…")
        QtWidgets.QApplication.processEvents()
        
        if set_wallpaper(self.wallpaper_path):
            self.lbl_status.setText("✔ Fond d'écran appliqué avec succès")
        else:
            self.lbl_status.setText("✘ Erreur lors de l'application")
    
    def refresh_launchers(self):
        self.lbl_status.setText("Chargement des launchers…")
        QtWidgets.QApplication.processEvents()
        
        launchers = get_installed_launchers()
        self.combo_launcher.clear()
        
        if launchers:
            self.combo_launcher.addItems(launchers)
            self.lbl_status.setText(f"✔ {len(launchers)} launcher(s) trouvé(s)")
        else:
            self.combo_launcher.addItem("Aucun launcher trouvé")
            self.lbl_status.setText("Aucun launcher détecté")
        
        current = get_default_launcher()
        self.lbl_current_launcher.setText(current if current != "Inconnu" else "Inconnu")
    
    def set_launcher(self):
        selected = self.combo_launcher.currentText()
        if not selected or "trouvé" in selected:
            QtWidgets.QMessageBox.warning(self, "Erreur", "Sélectionnez un launcher valide")
            return
        
        self.lbl_status.setText(f"Application de {selected}…")
        QtWidgets.QApplication.processEvents()
        
        if set_default_launcher(selected):
            self.lbl_status.setText(f"✔ Launcher changé en {selected}")
            self.lbl_current_launcher.setText(selected)
        else:
            self.lbl_status.setText("✘ Erreur lors du changement de launcher")


# ------------------------------ UI Principale ------------------------------
class EssentielWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ADB – Informations essentielles")
        self.resize(800, 650)
        self.setStyleSheet("""
        QMainWindow { background: linear-gradient(135deg, #fff5f0 0%, #ffe8d6 100%); }
        QWidget { font-size: 16px; }
        QGroupBox { 
            font-weight: bold; 
            border: 2px solid #FF8C00; 
            border-radius: 8px; 
            margin-top: 12px; 
            background: #FFF8F0;
            color: #CC5200;
        }
        QGroupBox::title { 
            subcontrol-origin: margin; 
            left: 10px; 
            padding: 0 6px; 
            background: linear-gradient(90deg, #FF8C00, #FFA500);
            color: white;
            font-weight: bold;
            border-radius: 4px;
        }
        QLabel { color: #333; }
        QPlainTextEdit { 
            background: #FFFAF7; 
            border: 2px solid #FFB366; 
            border-radius: 6px; 
            padding: 8px;
            color: #333;
        }
        QPushButton { 
            background: linear-gradient(135deg, #FF8C00, #FFA500); 
            color: white; 
            border-radius: 6px; 
            padding: 10px 16px;
            border: none;
            font-weight: bold;
        }
        QPushButton:hover { 
            background: linear-gradient(135deg, #E67E00, #FF9500);
        }
        QPushButton:pressed {
            background: linear-gradient(135deg, #CC6600, #E67E00);
        }
        QPushButton#btnBanque { 
            background: linear-gradient(135deg, #27AE60, #2ECC71); 
        }
        QPushButton#btnBanque:hover { 
            background: linear-gradient(135deg, #1E8449, #27AE60);
        }
        """)
        
        # Palette pour la fenêtre
        palette = self.palette()
        palette.setColor(QtGui.QPalette.Window, QtGui.QColor("#FFF5F0"))
        self.setPalette(palette)

        central = QtWidgets.QWidget(); self.setCentralWidget(central)
        v = QtWidgets.QVBoxLayout(central)

        # Barre supérieure
        top_widget = QtWidgets.QWidget()
        top_widget.setStyleSheet("background: #1a1a1a; border-radius: 8px; padding: 8px;")
        top = QtWidgets.QHBoxLayout(top_widget)
        
        self.btn_refresh = QtWidgets.QPushButton("Actualiser")
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_copy = QtWidgets.QPushButton("Copier dans le presse‑papier")
        self.btn_copy.clicked.connect(self.copy_to_clipboard)
        self.btn_json = QtWidgets.QPushButton("Exporter JSON…")
        self.btn_json.clicked.connect(self.export_json)
        self.btn_csv = QtWidgets.QPushButton("Exporter CSV…")
        self.btn_csv.clicked.connect(self.export_csv)
        self.btn_banque = QtWidgets.QPushButton("🏦 Banque du Numérique")
        self.btn_banque.setObjectName("btnBanque")
        self.btn_banque.clicked.connect(self.open_banque)
        self.lbl_status = QtWidgets.QLabel("Prêt")
        self.lbl_status.setStyleSheet("color: #FFA500; font-weight: bold;")
        
        top.addWidget(self.btn_refresh)
        top.addWidget(self.btn_copy)
        top.addWidget(self.btn_json)
        top.addWidget(self.btn_csv)
        top.addWidget(self.btn_banque)
        top.addStretch(1)
        top.addWidget(self.lbl_status)
        v.addWidget(top_widget)

        grid = QtWidgets.QGridLayout(); grid.setHorizontalSpacing(16); grid.setVerticalSpacing(10)
        
        self.lbl_model = self._pair(grid, 0, "Modèle")
        self.lbl_brand = self._pair(grid, 1, "Marque")
        self.lbl_android = self._pair(grid, 2, "Version Android")
        self.lbl_serial = self._pair(grid, 3, "Numéro de série")

        gb_batt = QtWidgets.QGroupBox("Batterie")
        batt_l = QtWidgets.QHBoxLayout(gb_batt)
        self.lbl_battery = QtWidgets.QLabel("—")
        self.batt_widget = BatteryWidget()
        batt_l.addWidget(self.lbl_battery, stretch=1)
        batt_l.addWidget(self.batt_widget, stretch=2)
        grid.addWidget(gb_batt, 4, 0, 1, 2)

        self.lbl_screen = self._pair(grid, 5, "Résolution écran")
        self.txt_storage = self._block(grid, 6, "Stockage (libre/total)")
        self.lbl_ram = self._pair(grid, 7, "RAM (libre/total)")

        v.addLayout(grid)
        self.statusBar().showMessage(" ")
        self.refresh()

    def _pair(self, grid, row, title):
        gb = QtWidgets.QGroupBox(title)
        gl = QtWidgets.QHBoxLayout(gb)
        val = QtWidgets.QLabel("—"); val.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        gl.addWidget(val)
        grid.addWidget(gb, row, 0, 1, 2)
        return val

    def _block(self, grid, row, title):
        gb = QtWidgets.QGroupBox(title)
        gl = QtWidgets.QVBoxLayout(gb)
        txt = QtWidgets.QPlainTextEdit(); txt.setReadOnly(True)
        font = QtGui.QFont(); font.setPointSize(16); txt.setFont(font)
        gl.addWidget(txt)
        grid.addWidget(gb, row, 0, 1, 2)
        return txt

    def refresh(self):
        if not adb_ok():
            self.lbl_status.setText("ADB introuvable (ajoutez ADB au PATH)")
            return
        if not device_ok():
            self.lbl_status.setText("Aucun appareil détecté (vérifiez câble + débogage USB)")
            return
        self.lbl_status.setText("Lecture en cours…")
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            info = get_essentials()
            self.lbl_model.setText(info["Modèle"] or "—")
            self.lbl_brand.setText(info["Marque"] or "—")
            self.lbl_android.setText(info["Version Android"] or "—")
            self.lbl_serial.setText(info["Numéro de série"] or "—")
            self.lbl_battery.setText(info["Batterie"] or "—")
            
            percent_match = re.search(r"(\d+)%", info["Batterie"]) if info["Batterie"] else None
            percent = int(percent_match.group(1)) if percent_match else 0
            charging = "En charge: Oui" in info["Batterie"]
            self.batt_widget.setState(percent, charging)

            self.lbl_screen.setText(info["Résolution écran"] or "—")
            self.txt_storage.setPlainText(info["Stockage"] or "—")
            self.lbl_ram.setText(info["RAM"] or "—")
            self.lbl_status.setText("Mis à jour ✔")
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    def copy_to_clipboard(self):
        info = get_essentials()
        lines = [f"{k}: {info[k]}" for k in ESSENTIAL_KEYS]
        txt = "\n".join(lines)
        QtGui.QGuiApplication.clipboard().setText(txt)
        self.statusBar().showMessage("Copié dans le presse‑papier", 3000)

    def export_json(self):
        info = get_essentials()
        default_name = f"adb_essentiel_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Exporter JSON", default_name, "JSON (*.json)")
        if not fn:
            return
        try:
            with open(fn, "w", encoding="utf-8") as f:
                json.dump(info, f, ensure_ascii=False, indent=2)
            self.statusBar().showMessage(f"Enregistré: {fn}", 5000)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Erreur", str(e))

    def export_csv(self):
        info = get_essentials()
        default_name = f"adb_essentiel_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Exporter CSV", default_name, "CSV (*.csv)")
        if not fn:
            return
        try:
            with open(fn, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["Champ", "Valeur"])
                for k in ESSENTIAL_KEYS:
                    w.writerow([k, info.get(k, "")])
            self.statusBar().showMessage(f"Enregistré: {fn}", 5000)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Erreur", str(e))

    def open_banque(self):
        dlg = BanqueNumeriquWindow(self)
        dlg.exec_()


# ------------------------------ CLI mode ------------------------------
def print_cli():
    if not adb_ok():
        print("ADB introuvable (ajoutez ADB au PATH)")
        sys.exit(1)
    if not device_ok():
        print("Aucun appareil détecté (vérifiez câble + débogage USB)")
        sys.exit(2)
    info = get_essentials()
    for k in ESSENTIAL_KEYS:
        print(f"{k}: {info.get(k, '')}")


def main():
    if "--cli" in sys.argv:
        print_cli()
        return
    app = QtWidgets.QApplication(sys.argv)
    w = EssentielWindow(); w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
