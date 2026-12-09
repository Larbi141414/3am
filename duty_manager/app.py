# -*- coding: utf-8 -*-
"""
برنامج خفارة الكتيبة الثالثةV1.0.0
Open-source daily duty, task and laundry rotation manager.
Python 3.10+ | PySide6 | SQLite | OpenPyXL
"""
from __future__ import annotations

import sys
import sqlite3
import os
from pathlib import Path
from datetime import date, datetime, timedelta
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QIcon,
    QTabWidget, QTableWidget, QTableWidgetItem, QPushButton, QLabel, QLineEdit,
    QDateEdit, QSpinBox, QComboBox, QMessageBox, QFileDialog, QDialog,
    QDialogButtonBox, QCheckBox, QGroupBox, QHeaderView, QTextEdit, QInputDialog, QListWidget, QListWidgetItem
)

APP_NAME = "برنامج خفارة الأشبال الكتيبة الثالثة"

def resource_path(relative_path: str) -> str:
    """Resolve bundled assets in development and PyInstaller one-file builds."""
    base_path = getattr(sys, "_MEIPASS", str(Path(__file__).resolve().parent.parent))
    return str(Path(base_path) / relative_path)
DB_PATH = Path.home() / "برنامج خفارة الأشبال الكتيبة الثالثة" / "duty_manager.db"


def today_iso() -> str:
    return date.today().isoformat()


class Database:
    def __init__(self, path: Path = DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.create_schema()

    def create_schema(self):
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS people(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            seniority_date TEXT NOT NULL DEFAULT '',
            priority_order INTEGER NOT NULL DEFAULT 1000,
            active INTEGER NOT NULL DEFAULT 1,
            notes TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS tasks(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            default_count INTEGER NOT NULL DEFAULT 1,
            active INTEGER NOT NULL DEFAULT 1,
            notes TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS assignments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            assign_date TEXT NOT NULL,
            pool_key TEXT NOT NULL,
            category TEXT NOT NULL,
            label TEXT NOT NULL,
            person_id INTEGER NOT NULL REFERENCES people(id),
            cycle_no INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS settings(
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        -- Laundry week end date; empty for daily duty/task assignments.
        
        CREATE INDEX IF NOT EXISTS idx_assign_date ON assignments(assign_date);
        CREATE INDEX IF NOT EXISTS idx_assign_pool_cycle ON assignments(pool_key, cycle_no);
        """)
        defaults = {
            "seniority_mode": "both",
            "wash_active_weeks": "1",
            "wash_rest_weeks": "2",
            "wash_anchor_date": today_iso(),
            "wash_types": "غسيل ملابس,غسيل أفرشة,غسيل أغطية,غسيل مناشف",
            "theme_mode": "light",
        }
        for k, v in defaults.items():
            self.conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        columns = {r["name"] for r in self.conn.execute("PRAGMA table_info(assignments)").fetchall()}
        if "period_end" not in columns:
            self.conn.execute("ALTER TABLE assignments ADD COLUMN period_end TEXT NOT NULL DEFAULT ''")
        self.conn.commit()

    def setting(self, key, default=""):
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key, value):
        self.conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
        self.conn.commit()

    def people(self, active_only=False):
        sql = "SELECT * FROM people"
        if active_only:
            sql += " WHERE active=1"
        # Manual priority is an editable override; seniority date breaks ties.
        sql += " ORDER BY priority_order ASC, CASE WHEN seniority_date='' THEN '9999-12-31' ELSE seniority_date END ASC, name COLLATE NOCASE"
        return self.conn.execute(sql).fetchall()

    def add_person(self, name, seniority, priority, notes=""):
        self.conn.execute("INSERT INTO people(name,seniority_date,priority_order,notes) VALUES(?,?,?,?)",
                          (name.strip(), seniority, priority, notes))
        self.conn.commit()

    def update_person(self, pid, name, seniority, priority, active, notes):
        self.conn.execute("""UPDATE people SET name=?,seniority_date=?,priority_order=?,active=?,notes=? WHERE id=?""",
                          (name.strip(), seniority, priority, int(active), notes, pid))
        self.conn.commit()

    def delete_person(self, pid):
        count = self.conn.execute("SELECT COUNT(*) n FROM assignments WHERE person_id=?", (pid,)).fetchone()["n"]
        if count:
            raise ValueError("لا يمكن حذف شخص لديه سجلات توزيع. يمكنك تعطيل حسابه بدلاً من ذلك.")
        self.conn.execute("DELETE FROM people WHERE id=?", (pid,))
        self.conn.commit()

    def add_task(self, name, count):
        self.conn.execute("INSERT INTO tasks(name,default_count) VALUES(?,?)", (name.strip(), count))
        self.conn.commit()

    def tasks(self, active_only=False):
        sql = "SELECT * FROM tasks" + (" WHERE active=1" if active_only else "") + " ORDER BY name COLLATE NOCASE"
        return self.conn.execute(sql).fetchall()

    def assignments(self, start=None, end=None, category=None):
        sql = """SELECT a.*, p.name person_name FROM assignments a JOIN people p ON p.id=a.person_id WHERE 1=1"""
        args = []
        if start:
            sql += " AND assign_date>=?"; args.append(start)
        if end:
            sql += " AND assign_date<=?"; args.append(end)
        if category:
            sql += " AND category=?"; args.append(category)
        sql += " ORDER BY assign_date, category, label, cycle_no, p.name"
        return self.conn.execute(sql, args).fetchall()

    def remove_day(self, day):
        self.conn.execute("DELETE FROM assignments WHERE assign_date=?", (day,))
        self.conn.commit()

    def next_cycle_and_candidates(self, pool_key: str, available_ids: list[int]):
        if not available_ids:
            return 1, []
        row = self.conn.execute("SELECT COALESCE(MAX(cycle_no),1) c FROM assignments WHERE pool_key=?", (pool_key,)).fetchone()
        cycle = int(row["c"])
        used = {r["person_id"] for r in self.conn.execute(
            "SELECT DISTINCT person_id FROM assignments WHERE pool_key=? AND cycle_no=?", (pool_key, cycle)
        ).fetchall()}
        remaining = [pid for pid in available_ids if pid not in used]
        if not remaining:
            cycle += 1
            remaining = list(available_ids)
        return cycle, remaining

    def generate_pool(self, day: str, pool_key: str, category: str, label: str,
                      count: int, available_people: list[sqlite3.Row], already_today: set[int]):
        ordered_ids = [p["id"] for p in available_people if p["id"] not in already_today]
        selected = []
        cycle, remaining = self.next_cycle_and_candidates(pool_key, ordered_ids)
        selected_with_cycles = []
        while len(selected) < count and remaining:
            chosen_id = remaining[0]
            selected.append(chosen_id)
            selected_with_cycles.append((chosen_id, cycle))
            already_today.add(chosen_id)
            remaining = remaining[1:]
            if len(selected) < count and not remaining:
                # If more people are required than remain in the current round,
                # start the next round, but never select the same person twice today.
                cycle += 1
                remaining = [pid for pid in ordered_ids if pid not in already_today]
        person_by_id = {p["id"]: p for p in available_people}
        for pid, assigned_cycle in selected_with_cycles:
            self.conn.execute(
                "INSERT INTO assignments(assign_date,pool_key,category,label,person_id,cycle_no) VALUES(?,?,?,?,?,?)",
                (day, pool_key, category, label, pid, assigned_cycle)
            )
        self.conn.commit()
        return [person_by_id[x]["name"] for x in selected], max(0, count-len(selected))

    def generate_day(self, day: str, duty_count: int, task_requests: list[tuple[int, int]]):
        people = self.people(active_only=True)
        if not people:
            raise ValueError("أضف الأشخاص أولاً قبل إنشاء التوزيع.")
        self.conn.execute("BEGIN")
        try:
            task_assigned_ids = set()
            task_results = []
            # Each task has its own rotation. A person may perform two different
            # tasks on the same day, but anyone assigned to any task is excluded
            # from that day's duty selection.
            for task_id, count in task_requests:
                task = self.conn.execute("SELECT name FROM tasks WHERE id=?", (task_id,)).fetchone()
                if not task:
                    continue
                label = task["name"]
                task_local_today = set()
                names, missing = self.generate_pool(
                    day, f"task:{task_id}", "مهمة", label, count, people, task_local_today
                )
                ids = self.conn.execute(
                    "SELECT person_id FROM assignments WHERE assign_date=? AND pool_key=?",
                    (day, f"task:{task_id}")
                ).fetchall()
                task_assigned_ids.update(x["person_id"] for x in ids)
                task_results.append((label, names, missing))
            duty_names, duty_missing = self.generate_pool(
                day, "duty", "خفارة", "الخفارة اليومية", duty_count, people, task_assigned_ids
            )
            self.conn.commit()
            return task_results, duty_names, duty_missing
        except Exception:
            self.conn.rollback()
            raise

    def generate_wash(self, day: str, period_end: str, wash_type: str,
                      count: int, already_today: set[int], pool_key: str | None = None):
        """Assign laundry for one working day, excluding duty and task assignees."""
        people = self.people(active_only=True)
        if not people:
            raise ValueError("أضف الأشخاص أولاً قبل إنشاء التوزيع.")
        unavailable = self.conn.execute(
            "SELECT DISTINCT person_id FROM assignments "
            "WHERE assign_date=? AND category IN ('خفارة','مهمة')",
            (day,)
        ).fetchall()
        already_today.update(row["person_id"] for row in unavailable)
        pool_key = pool_key or f"wash:{wash_type}"
        names, missing = self.generate_pool(
            day, pool_key, "غسيل", wash_type, count, people, already_today
        )
        self.conn.execute(
            "UPDATE assignments SET period_end=? "
            "WHERE assign_date=? AND pool_key=? AND period_end=''",
            (period_end, day, pool_key)
        )
        self.conn.commit()
        return names, missing


class PersonDialog(QDialog):
    def __init__(self, parent=None, person=None, default_priority=1000):
        super().__init__(parent)
        self.setWindowTitle("بيانات الشخص")
        self.setLayoutDirection(Qt.RightToLeft)
        form = QFormLayout(self)
        self.name = QLineEdit(person["name"] if person else "")
        self.seniority = QDateEdit()
        self.seniority.setCalendarPopup(True)
        self.seniority.setDisplayFormat("yyyy-MM-dd")
        self.seniority.setDate(date.fromisoformat(person["seniority_date"]) if person and person["seniority_date"] else date.today())
        self.priority = QSpinBox(); self.priority.setRange(1, 99999); self.priority.setValue(person["priority_order"] if person else default_priority)
        self.active = QCheckBox("نشط"); self.active.setChecked(bool(person["active"]) if person else True)
        self.notes = QLineEdit(person["notes"] if person else "")
        form.addRow("الاسم الكامل:", self.name)
        form.addRow("تاريخ الأقدمية:", self.seniority)
        form.addRow("ترتيب الأولوية اليدوي:", self.priority)
        form.addRow("", self.active)
        form.addRow("ملاحظات:", self.notes)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self):
        return (self.name.text().strip(), self.seniority.date().toString("yyyy-MM-dd"),
                self.priority.value(), self.active.isChecked(), self.notes.text())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.db = Database()
        self.setWindowTitle(f"{APP_NAME} | الإصدار 1.0.0")
        self.resize(1180, 760)
        self.setMinimumSize(900, 600)
        self.setLayoutDirection(Qt.RightToLeft)

        root = QWidget(); layout = QVBoxLayout(root)
        header = QHBoxLayout()
        title = QLabel("برنامج خفارة الأشبال الكتيبة الثالثة")
        title.setObjectName("appTitle")
        subtitle = QLabel("نظام ذكي وعادل لإدارة الخفارة والمهام والغسيل")
        subtitle.setObjectName("appSubtitle")
        header.addWidget(title); header.addStretch(); header.addWidget(subtitle)
        layout.addLayout(header)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.dashboard_tab(), "لوحة التحكم")
        self.tabs.addTab(self.people_tab(), "الأشخاص")
        self.tabs.addTab(self.tasks_tab(), "المهام")
        self.tabs.addTab(self.duty_tab(), "إنشاء التوزيع")
        self.tabs.addTab(self.wash_tab(), "أسبوع الغسيل")
        self.tabs.addTab(self.reports_tab(), "التقارير و Excel")
        self.tabs.addTab(self.settings_tab(), "الإعدادات")
        layout.addWidget(self.tabs)
        self.setCentralWidget(root)
        self.apply_theme(self.db.setting("theme_mode", "light"))
        self.refresh_all()
        self.update_duty_date_fields()
        self.update_task_date_fields()

    def change_theme(self, _index=None):
        mode = self.theme_mode_combo.currentData() if hasattr(self, "theme_mode_combo") else "light"
        self.db.set_setting("theme_mode", mode)
        self.apply_theme(mode)

    def apply_theme(self, mode="light"):
        # Royal Navy palette: deep navy, restrained gold accents, and readable contrast.
        dark = mode == "dark"
        c = ({"bg":"#101a2b", "surface":"#17243a", "surface2":"#202f49", "text":"#edf2fa",
              "muted":"#b4c0d2", "border":"#34445f", "navy":"#dce7f7", "gold":"#d6b56d",
              "gold_hover":"#e5c987", "input":"#111e32", "alternate":"#1b2a42", "selection":"#344766",
              "scroll":"#263650", "handle":"#62738e"} if dark else
             {"bg":"#f3f5f9", "surface":"#ffffff", "surface2":"#e9eef5", "text":"#1b2940",
              "muted":"#64748b", "border":"#d5deea", "navy":"#142744", "gold":"#b58a3b",
              "gold_hover":"#9b742e", "input":"#ffffff", "alternate":"#f4f6fa", "selection":"#e8dfca",
              "scroll":"#e7ebf1", "handle":"#aebbd0"})
        # Remove legacy per-widget color overrides so the selected theme is consistent everywhere.
        for widget in self.findChildren(QWidget):
            if widget.styleSheet():
                widget.setStyleSheet("")
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background:{c['bg']}; color:{c['text']}; font-family:'Arial'; font-size:13px; }}
            QTabWidget::pane {{ border:1px solid {c['border']}; background:{c['surface']}; border-radius:13px; top:-1px; }}
            QTabBar::tab {{ background:{c['surface2']}; color:{c['muted']}; padding:12px 18px; margin:3px; border-radius:8px; min-width:88px; font-weight:600; }}
            QTabBar::tab:selected {{ background:{c['navy']}; color:{'#142744' if dark else '#ffffff'}; border-bottom:3px solid {c['gold']}; }}
            QTabBar::tab:hover:!selected {{ background:{c['selection']}; color:{c['text']}; }}
            QPushButton {{ background:{c['navy']}; color:{'#142744' if dark else '#ffffff'}; border:1px solid {c['gold']}; border-radius:8px; padding:9px 15px; font-weight:600; }}
            QPushButton:hover {{ background:{c['gold']}; color:#142744; }}
            QPushButton:pressed {{ background:{c['gold_hover']}; color:#142744; }}
            QPushButton[secondary="true"] {{ background:{c['surface2']}; color:{c['text']}; border:1px solid {c['border']}; }}
            QLineEdit, QSpinBox, QDateEdit, QComboBox, QTextEdit, QListWidget {{ background:{c['input']}; color:{c['text']}; border:1px solid {c['border']}; border-radius:7px; padding:7px; selection-background-color:{c['selection']}; }}
            QLineEdit:focus, QSpinBox:focus, QDateEdit:focus, QComboBox:focus, QTextEdit:focus, QListWidget:focus {{ border:2px solid {c['gold']}; }}
            QTableWidget {{ background:{c['surface']}; alternate-background-color:{c['alternate']}; color:{c['text']}; border:1px solid {c['border']}; border-radius:8px; gridline-color:{c['border']}; selection-background-color:{c['selection']}; selection-color:{c['text']}; }}
            QHeaderView::section {{ background:{c['surface2']}; color:{c['navy']}; padding:9px; border:0; border-bottom:2px solid {c['gold']}; font-weight:bold; }}
            QGroupBox {{ background:{c['surface']}; border:1px solid {c['border']}; border-radius:11px; margin-top:13px; padding:13px; font-weight:bold; }}
            QGroupBox::title {{ subcontrol-origin:margin; right:13px; padding:0 7px; color:{c['gold']}; }}
            QCheckBox {{ spacing:8px; padding:4px; }} QCheckBox::indicator {{ width:17px; height:17px; }}
            QScrollBar:vertical {{ background:{c['scroll']}; width:10px; margin:2px; border-radius:5px; }}
            QScrollBar::handle:vertical {{ background:{c['handle']}; min-height:24px; border-radius:5px; }}
            QLabel#appTitle {{ color:{c['gold']}; font-size:24px; font-weight:700; padding:10px; }}
            QLabel#appSubtitle {{ color:{c['muted']}; padding:10px; }}
        """)

    def page(self):
        w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(18,18,18,18); l.setSpacing(12)
        return w, l

    def table(self, headers):
        t = QTableWidget(0, len(headers)); t.setHorizontalHeaderLabels(headers)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        t.setSelectionBehavior(QTableWidget.SelectRows); t.setEditTriggers(QTableWidget.NoEditTriggers)
        return t

    def dashboard_tab(self):
        w,l = self.page()
        h = QLabel("مرحباً بك في نظام إدارة التوزيع العادل")
        h.setStyleSheet("font-size:21px;font-weight:bold;color:#18345b")
        l.addWidget(h)
        self.dashboard_info = QLabel()
        self.dashboard_info.setStyleSheet("background:white;border:1px solid #dce3ef;border-radius:10px;padding:22px;font-size:16px")
        self.dashboard_info.setWordWrap(True); l.addWidget(self.dashboard_info)
        quick = QHBoxLayout()
        for text, idx in [("إدارة الأشخاص",1),("إنشاء توزيع يومي",3),("التقارير",5)]:
            b=QPushButton(text); b.clicked.connect(lambda checked=False, i=idx:self.tabs.setCurrentIndex(i)); quick.addWidget(b)
        l.addLayout(quick); l.addStretch()
        return w

    def people_tab(self):
        w,l=self.page()
        bar=QHBoxLayout()
        add=QPushButton("إضافة شخص"); add.clicked.connect(self.add_person)
        edit=QPushButton("تعديل المحدد"); edit.clicked.connect(self.edit_person)
        delete=QPushButton("حذف المحدد"); delete.clicked.connect(self.delete_person)
        imp=QPushButton("استيراد من Excel"); imp.clicked.connect(self.import_people)
        exp=QPushButton("تصدير القائمة"); exp.clicked.connect(self.export_people)
        for b in (add,edit,delete,imp,exp): bar.addWidget(b)
        l.addLayout(bar)
        self.people_table=self.table(["الرقم","الاسم","تاريخ الأقدمية","الأولوية اليدوية","الحالة","ملاحظات"])
        l.addWidget(self.people_table)
        note=QLabel("ملاحظة: رقم الأولوية الأصغر يعني أولوية أعلى. عند تساوي الأولوية يُستخدم تاريخ الأقدمية الأقدم أولاً.")
        note.setStyleSheet("color:#64748b"); l.addWidget(note)
        return w

    def tasks_tab(self):
        w,l=self.page()
        box=QGroupBox("إضافة مهمة"); form=QFormLayout(box)
        self.task_name=QLineEdit(); self.task_count=QSpinBox(); self.task_count.setRange(1,100); self.task_count.setValue(1)
        form.addRow("اسم المهمة:",self.task_name); form.addRow("العدد الافتراضي للأشخاص:",self.task_count)
        add=QPushButton("حفظ المهمة"); add.clicked.connect(self.add_task)
        form.addRow(add); l.addWidget(box)
        delete_task=QPushButton("حذف المهمة المحددة"); delete_task.clicked.connect(self.delete_task); l.addWidget(delete_task)
        self.tasks_table=self.table(["الرقم","اسم المهمة","العدد الافتراضي","الحالة"])
        l.addWidget(self.tasks_table)
        range_box=QGroupBox("توزيع المهام حسب التاريخ")
        rf=QFormLayout(range_box)
        self.task_mode=QComboBox(); self.task_mode.addItems(["يوم محدد","فترة من تاريخ إلى تاريخ"])
        self.task_day=QDateEdit(); self.task_day.setCalendarPopup(True); self.task_day.setDate(date.today()); self.task_day.setDisplayFormat("yyyy-MM-dd")
        self.task_from=QDateEdit(); self.task_from.setCalendarPopup(True); self.task_from.setDate(date.today()); self.task_from.setDisplayFormat("yyyy-MM-dd")
        self.task_to=QDateEdit(); self.task_to.setCalendarPopup(True); self.task_to.setDate(date.today()); self.task_to.setDisplayFormat("yyyy-MM-dd")
        rf.addRow("نطاق التوزيع:",self.task_mode); rf.addRow("التاريخ المحدد:",self.task_day); rf.addRow("من تاريخ:",self.task_from); rf.addRow("إلى تاريخ:",self.task_to)
        self.task_mode.currentIndexChanged.connect(self.update_task_date_fields)
        self.task_checks_layout=QVBoxLayout(); rf.addRow("اختر المهام:",self.task_checks_layout)
        run=QPushButton("توزيع المهام حسب التاريخ"); run.clicked.connect(self.generate_tasks_only); rf.addRow(run)
        l.addWidget(range_box); self.task_check_widgets=[]; self.refresh_task_check_widgets()
        tip=QLabel("كل مهمة لها دورة عدالة مستقلة. في التوزيع اليومي المشترك تُوزع المهام أولاً ثم يستبعد المكلفون بها من الخفارة.")
        tip.setWordWrap(True); tip.setStyleSheet("color:#64748b"); l.addWidget(tip)
        return w

    def duty_tab(self):
        w,l=self.page()
        box=QGroupBox("إعداد توزيع يوم محدد"); form=QFormLayout(box)
        self.duty_mode=QComboBox(); self.duty_mode.addItems(["يوم محدد","فترة من تاريخ إلى تاريخ"])
        self.duty_date=QDateEdit(); self.duty_date.setCalendarPopup(True); self.duty_date.setDate(date.today()); self.duty_date.setDisplayFormat("yyyy-MM-dd")
        self.duty_from=QDateEdit(); self.duty_from.setCalendarPopup(True); self.duty_from.setDate(date.today()); self.duty_from.setDisplayFormat("yyyy-MM-dd")
        self.duty_to=QDateEdit(); self.duty_to.setCalendarPopup(True); self.duty_to.setDate(date.today()); self.duty_to.setDisplayFormat("yyyy-MM-dd")
        self.duty_count=QSpinBox(); self.duty_count.setRange(1,100); self.duty_count.setValue(2)
        form.addRow("نطاق التوزيع:",self.duty_mode); form.addRow("التاريخ المحدد:",self.duty_date)
        form.addRow("من تاريخ:",self.duty_from); form.addRow("إلى تاريخ:",self.duty_to)
        self.duty_mode.currentIndexChanged.connect(self.update_duty_date_fields)
        form.addRow("عدد أفراد خفارة الأشبال:",self.duty_count)
        l.addWidget(box)
        self.task_request_widgets=[]
        self.task_request_area=QGroupBox("المهام المطلوبة (فعّل المهمة وحدد تاريخها وعدد الأشخاص)")
        self.task_request_layout=QVBoxLayout(self.task_request_area)
        l.addWidget(self.task_request_area)
        row=QHBoxLayout()
        gen=QPushButton("إنشاء التوزيع العادل"); gen.clicked.connect(self.generate_day)
        refresh=QPushButton("تحديث قائمة المهام"); refresh.setProperty("secondary",True); refresh.clicked.connect(self.refresh_task_requests)
        row.addWidget(gen); row.addWidget(refresh); l.addLayout(row)
        self.day_result=QTextEdit(); self.day_result.setReadOnly(True); self.day_result.setMinimumHeight(190)
        l.addWidget(self.day_result)
        self.refresh_task_requests()
        return w

    def wash_tab(self):
        w,l=self.page()
        intro=QLabel("توزيع أسبوعي تلقائي: نوع واحد لكل يوم، والأشخاص يُختارون حسب دورة العدالة.")
        intro.setWordWrap(True)
        intro.setStyleSheet("background:#e4f3f0;color:#155b57;border:1px solid #c5e5df;border-radius:10px;padding:12px;font-weight:600")
        l.addWidget(intro)

        box=QGroupBox("إعداد أسبوع الغسيل")
        form=QFormLayout(box)
        self.wash_mode=QComboBox()
        self.wash_mode.addItems(["تاريخ حر (دون التقيد بالدورة)","حسب دورة الغسيل التلقائية"])
        self.wash_mode.setCurrentIndex(0 if self.db.setting("wash_mode","free")=="free" else 1)
        self.wash_from=QDateEdit(); self.wash_from.setCalendarPopup(True)
        self.wash_from.setDate(date.today()); self.wash_from.setDisplayFormat("yyyy-MM-dd")
        self.wash_to=QDateEdit(); self.wash_to.setCalendarPopup(True)
        self.wash_to.setDate(date.today()+timedelta(days=6)); self.wash_to.setDisplayFormat("yyyy-MM-dd")

        self.wash_types_list=QListWidget(); self.wash_types_list.setMaximumHeight(145)
        for nm in [x.strip() for x in self.db.setting("wash_types").split(",") if x.strip()]:
            it=QListWidgetItem("  "+nm); it.setData(Qt.UserRole,nm)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked); self.wash_types_list.addItem(it)
        self.wash_types_list.setToolTip("يمكنك تحديد أنواع معينة. إذا لم تحدد أي نوع فسيتم استخدام جميع الأنواع المسجلة.")

        self.wash_count=QSpinBox(); self.wash_count.setRange(1,100); self.wash_count.setValue(2)
        self.wash_active=QSpinBox(); self.wash_active.setRange(1,52)
        self.wash_active.setValue(int(self.db.setting("wash_active_weeks","1")))
        self.wash_rest=QSpinBox(); self.wash_rest.setRange(0,52)
        self.wash_rest.setValue(int(self.db.setting("wash_rest_weeks","2")))
        self.wash_anchor=QDateEdit(); self.wash_anchor.setCalendarPopup(True)
        self.wash_anchor.setDisplayFormat("yyyy-MM-dd")
        try:self.wash_anchor.setDate(date.fromisoformat(self.db.setting("wash_anchor_date")))
        except:self.wash_anchor.setDate(date.today())

        form.addRow("نظام الغسيل:",self.wash_mode)
        form.addRow("من تاريخ:",self.wash_from)
        form.addRow("إلى تاريخ:",self.wash_to)
        form.addRow("تاريخ بداية الدورة المرجعي:",self.wash_anchor)
        form.addRow("أنواع الغسيل (اختياري):",self.wash_types_list)
        form.addRow("عدد الأشخاص المكلفين في اليوم:",self.wash_count)
        form.addRow("أسابيع الغسيل المتتالية:",self.wash_active)
        form.addRow("أسابيع التوقف:",self.wash_rest)
        self.wash_mode.currentIndexChanged.connect(self.update_wash_mode_fields)
        l.addWidget(box)

        add_box=QGroupBox("إضافة نوع غسيل جديد")
        add_row=QHBoxLayout(add_box)
        self.new_wash_type=QLineEdit(); self.new_wash_type.setPlaceholderText("مثال: غسيل البطانيات")
        add_type=QPushButton("إضافة نوع الغسيل"); add_type.clicked.connect(self.add_wash_type)
        delete_type=QPushButton("حذف النوع المحدد"); delete_type.setProperty("secondary",True)
        delete_type.clicked.connect(self.delete_wash_type)
        add_row.addWidget(self.new_wash_type); add_row.addWidget(add_type); add_row.addWidget(delete_type)
        l.addWidget(add_box)
        manage_note=QLabel("للحذف: حدّد النوع من قائمة الأنواع أعلاه ثم اضغط «حذف النوع المحدد». الحذف يزيله من الأنواع المتاحة فقط ولا يمسّ سجلات الغسيل السابقة.")
        manage_note.setWordWrap(True)
        manage_note.setStyleSheet("color:#64748b;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:9px")
        l.addWidget(manage_note)

        row=QHBoxLayout()
        save=QPushButton("حفظ إعدادات الدورة"); save.clicked.connect(self.save_wash_settings)
        gen=QPushButton("إنشاء التوزيع اليومي للأسبوع"); gen.clicked.connect(self.generate_wash)
        export=QPushButton("تصدير التقرير إلى Excel"); export.setProperty("secondary",True); export.clicked.connect(self.export_wash_report)
        row.addWidget(save); row.addWidget(gen); row.addWidget(export); l.addLayout(row)

        self.wash_result=QTextEdit(); self.wash_result.setReadOnly(True); self.wash_result.setMinimumHeight(210)
        self.wash_result.setPlaceholderText("سيظهر هنا جدول الغسيل اليومي بعد إنشاء التوزيع...")
        l.addWidget(self.wash_result)
        tip=QLabel("يُخصص البرنامج نوعاً واحداً لكل يوم بالتتابع (الأحد إلى الخميس)، ويختار الأشخاص تلقائياً وفق دورة عدالة موحدة للغسيل. الجمعة والسبت مستبعدان، كما يُستبعد المكلفون بالخفارة والمهام.")
        tip.setWordWrap(True); tip.setStyleSheet("color:#64748b;background:#f8fafc;border-radius:8px;padding:10px")
        l.addWidget(tip)
        self.update_wash_mode_fields()
        return w

    def reports_tab(self):
        w,l=self.page()
        filters=QHBoxLayout()
        self.report_start=QDateEdit(); self.report_start.setCalendarPopup(True); self.report_start.setDate(date.today().replace(day=1)); self.report_start.setDisplayFormat("yyyy-MM-dd")
        self.report_end=QDateEdit(); self.report_end.setCalendarPopup(True); self.report_end.setDate(date.today()); self.report_end.setDisplayFormat("yyyy-MM-dd")
        filters.addWidget(QLabel("من:")); filters.addWidget(self.report_start); filters.addWidget(QLabel("إلى:")); filters.addWidget(self.report_end)
        refresh=QPushButton("عرض التقرير"); refresh.clicked.connect(self.refresh_report)
        export=QPushButton("تصدير التقرير إلى Excel"); export.clicked.connect(self.export_report)
        delete_one=QPushButton("حذف السجل المحدد"); delete_one.clicked.connect(self.delete_selected_report)
        delete_period=QPushButton("حذف تقارير الفترة"); delete_period.clicked.connect(self.delete_period_reports)
        filters.addWidget(refresh); filters.addWidget(export); filters.addWidget(delete_one); filters.addWidget(delete_period); l.addLayout(filters)
        self.report_table=self.table(["التاريخ","القسم","التوزيع","الشخص","الدورة"])
        l.addWidget(self.report_table)
        return w

    def settings_tab(self):
        w,l=self.page()
        box=QGroupBox("المظهر والتخصيص"); form=QFormLayout(box)
        self.theme_mode_combo=QComboBox(); self.theme_mode_combo.addItem("الوضع الفاتح", "light"); self.theme_mode_combo.addItem("الوضع الداكن", "dark")
        current_theme=self.db.setting("theme_mode", "light")
        self.theme_mode_combo.setCurrentIndex(1 if current_theme == "dark" else 0)
        self.theme_mode_combo.currentIndexChanged.connect(self.change_theme)
        form.addRow("نمط الألوان Royal Navy:", self.theme_mode_combo)
        l.addWidget(box)
        box=QGroupBox("إعدادات البرنامج"); form=QFormLayout(box)
        self.wash_types_edit=QLineEdit(self.db.setting("wash_types"))
        form.addRow("أنواع الغسيل (افصل بينها بفاصلة):",self.wash_types_edit)
        save=QPushButton("حفظ أنواع الغسيل"); save.clicked.connect(self.save_wash_types)
        form.addRow(save); l.addWidget(box)
        backup=QPushButton("نسخ احتياطي لقاعدة البيانات"); backup.clicked.connect(self.backup_db)
        l.addWidget(backup)
        delete_box=QGroupBox("حذف البيانات"); dl=QVBoxLayout(delete_box)
        dl.addWidget(QLabel("تنبيه: الحذف نهائي. أنشئ نسخة احتياطية قبل المتابعة."))
        for caption, slot in [("حذف التقارير وسجلات التوزيع فقط",self.delete_all_reports), ("حذف الأشخاص وسجلاتهم المرتبطة",self.delete_all_people), ("حذف جميع المهام وسجلاتها",self.delete_all_tasks), ("حذف جميع البيانات وإعادة ضبط البرنامج",self.delete_all_data)]:
            btn=QPushButton(caption); btn.clicked.connect(slot); dl.addWidget(btn)
        l.addWidget(delete_box)
        info=QLabel("البيانات محفوظة محلياً في مجلد المستخدم داخل . برنامج خفارة الأشبال الكتيبة الثالثة. لا يحتاج البرنامج إلى اتصال بالإنترنت.")
        info.setWordWrap(True); info.setStyleSheet("background:white;border:1px solid #dce3ef;border-radius:8px;padding:15px")
        l.addWidget(info); l.addStretch()
        return w

    def refresh_all(self):
        self.refresh_people(); self.refresh_tasks(); self.refresh_report(); self.refresh_dashboard()
        if hasattr(self,"task_check_widgets"): self.refresh_task_check_widgets()

    def update_duty_date_fields(self):
        ranged=self.duty_mode.currentIndex()==1
        self.duty_date.setEnabled(not ranged); self.duty_from.setEnabled(ranged); self.duty_to.setEnabled(ranged)

    def update_task_date_fields(self):
        ranged=self.task_mode.currentIndex()==1
        self.task_day.setEnabled(not ranged); self.task_from.setEnabled(ranged); self.task_to.setEnabled(ranged)

    def dates_for(self, mode, one, start, end):
        if mode.currentIndex()==0: return [one.date().toString("yyyy-MM-dd")]
        a=start.date().toPython(); b=end.date().toPython()
        if b<a: raise ValueError("تاريخ النهاية يجب ألا يسبق تاريخ البداية.")
        if (b-a).days>3660: raise ValueError("الفترة لا يمكن أن تتجاوز عشر سنوات.")
        return [(a+timedelta(days=i)).isoformat() for i in range((b-a).days+1)]

    def delete_task(self):
        r=self.tasks_table.currentRow()
        if r<0: QMessageBox.information(self,"تنبيه","حدد المهمة المراد حذفها."); return
        tid=int(self.tasks_table.item(r,0).text()); name=self.tasks_table.item(r,1).text()
        if QMessageBox.question(self,"تأكيد",f"حذف المهمة {name} وسجلات توزيعها؟")!=QMessageBox.Yes:return
        self.db.conn.execute("DELETE FROM assignments WHERE pool_key=?",(f"task:{tid}",))
        self.db.conn.execute("DELETE FROM tasks WHERE id=?",(tid,)); self.db.conn.commit()
        self.refresh_all(); self.refresh_task_requests(); self.refresh_task_check_widgets()

    def refresh_task_check_widgets(self):
        if not hasattr(self,"task_checks_layout"): return
        while self.task_checks_layout.count():
            it=self.task_checks_layout.takeAt(0)
            if it.widget(): it.widget().deleteLater()
        self.task_check_widgets=[]
        for t in self.db.tasks(active_only=True):
            cb=QCheckBox(t["name"]); count=QSpinBox(); count.setRange(1,100); count.setValue(t["default_count"])
            row=QHBoxLayout(); row.addWidget(cb); row.addStretch(); row.addWidget(QLabel("العدد:")); row.addWidget(count)
            holder=QWidget(); holder.setLayout(row); self.task_checks_layout.addWidget(holder)
            self.task_check_widgets.append((t["id"],cb,count))

    def generate_tasks_only(self):
        try:
            days=self.dates_for(self.task_mode,self.task_day,self.task_from,self.task_to)
            selected=[(tid,n.value()) for tid,cb,n in self.task_check_widgets if cb.isChecked()]
            if not selected: QMessageBox.warning(self,"تنبيه","حدد مهمة واحدة على الأقل."); return
            if len(days)>1 and QMessageBox.question(self,"تأكيد",f"توزيع المهام على {len(days)} يوماً؟")!=QMessageBox.Yes:return
            out=[]
            for day in days:
                occupied=set()
                for tid,count in selected:
                    task=self.db.conn.execute("SELECT name FROM tasks WHERE id=?",(tid,)).fetchone()
                    if task:
                        names,missing=self.db.generate_pool(day,f"task:{tid}","مهمة",task["name"],count,self.db.people(active_only=True),occupied)
                        out.append(f"{day} | {task['name']}: {', '.join(names)}"+(f" (نقص {missing})" if missing else ""))
            QMessageBox.information(self,"نتيجة توزيع المهام","\n".join(out[:150])); self.refresh_all()
        except Exception as e: QMessageBox.critical(self,"خطأ",str(e))

    def delete_selected_report(self):
        r=self.report_table.currentRow()
        if r<0: QMessageBox.information(self,"تنبيه","حدد سجلاً أولاً."); return
        vals=[self.report_table.item(r,c).text() for c in range(4)]
        rec=self.db.conn.execute("SELECT a.id FROM assignments a JOIN people p ON p.id=a.person_id WHERE a.assign_date=? AND a.category=? AND a.label=? AND p.name=? ORDER BY a.id LIMIT 1",tuple(vals)).fetchone()
        if rec and QMessageBox.question(self,"تأكيد","حذف سجل التوزيع المحدد؟")==QMessageBox.Yes:
            self.db.conn.execute("DELETE FROM assignments WHERE id=?",(rec["id"],)); self.db.conn.commit(); self.refresh_all()

    def delete_period_reports(self):
        a=self.report_start.date().toString("yyyy-MM-dd"); b=self.report_end.date().toString("yyyy-MM-dd")
        if QMessageBox.question(self,"تأكيد",f"حذف سجلات التوزيع من {a} إلى {b}؟")==QMessageBox.Yes:
            self.db.conn.execute("DELETE FROM assignments WHERE assign_date BETWEEN ? AND ?",(a,b)); self.db.conn.commit(); self.refresh_all()

    def delete_all_reports(self):
        if QMessageBox.question(self,"تأكيد نهائي","حذف جميع سجلات الخفارة والمهام والغسيل؟")==QMessageBox.Yes:
            self.db.conn.execute("DELETE FROM assignments"); self.db.conn.commit(); self.refresh_all()

    def delete_all_people(self):
        if QMessageBox.question(self,"تأكيد نهائي","حذف جميع الأشخاص وسجلات توزيعهم؟")==QMessageBox.Yes:
            self.db.conn.execute("DELETE FROM assignments"); self.db.conn.execute("DELETE FROM people"); self.db.conn.commit(); self.refresh_all()

    def delete_all_tasks(self):
        if QMessageBox.question(self,"تأكيد نهائي","حذف جميع المهام وسجلات توزيع المهام؟")==QMessageBox.Yes:
            self.db.conn.execute("DELETE FROM assignments WHERE category='مهمة'"); self.db.conn.execute("DELETE FROM tasks"); self.db.conn.commit()
            self.refresh_all(); self.refresh_task_requests(); self.refresh_task_check_widgets()

    def delete_all_data(self):
        if QMessageBox.question(self,"تحذير — حذف كامل","حذف الأشخاص والمهام وجميع التوزيعات وإعادة الإعدادات الافتراضية؟")!=QMessageBox.Yes:return
        self.db.conn.execute("DELETE FROM assignments"); self.db.conn.execute("DELETE FROM people"); self.db.conn.execute("DELETE FROM tasks"); self.db.conn.execute("DELETE FROM settings"); self.db.conn.commit(); self.db.create_schema()
        self.refresh_all(); self.refresh_task_requests(); self.refresh_task_check_widgets()
        QMessageBox.information(self,"تم","تم حذف جميع البيانات وإعادة الضبط.")

    def refresh_dashboard(self):
        n=len(self.db.people()); t=len(self.db.tasks(active_only=True)); a=len(self.db.assignments())
        self.dashboard_info.setText(
            f"عدد الأشخاص المسجلين: {n}\\nالمهام النشطة: {t}\\nإجمالي سجلات التوزيع: {a}\\n\\n"
            "قواعد العدالة: دورة مستقلة للخفارة ولكل مهمة ولكل نوع غسيل، مع احترام ترتيب الأولوية والأقدمية ومنع تكرار الشخص داخل اليوم الواحد."
        )

    def refresh_people(self):
        rows=self.db.people()
        self.people_table.setRowCount(len(rows))
        for r,p in enumerate(rows):
            vals=[p["id"],p["name"],p["seniority_date"],p["priority_order"],"نشط" if p["active"] else "غير نشط",p["notes"] or ""]
            for c,v in enumerate(vals): self.people_table.setItem(r,c,QTableWidgetItem(str(v)))

    def selected_person(self):
        row=self.people_table.currentRow()
        if row<0:return None
        return self.db.conn.execute("SELECT * FROM people WHERE id=?",(int(self.people_table.item(row,0).text()),)).fetchone()

    def add_person(self):
        d=PersonDialog(self,default_priority=len(self.db.people())+1)
        if d.exec()==QDialog.Accepted:
            name,sen,pri,active,notes=d.values()
            if not name: QMessageBox.warning(self,"تنبيه","يرجى إدخال الاسم."); return
            try:self.db.add_person(name,sen,pri,notes); self.refresh_all()
            except sqlite3.IntegrityError: QMessageBox.warning(self,"تنبيه","هذا الاسم مسجل مسبقاً.")

    def edit_person(self):
        p=self.selected_person()
        if not p: QMessageBox.information(self,"تنبيه","حدد شخصاً أولاً."); return
        d=PersonDialog(self,p)
        if d.exec()==QDialog.Accepted:
            name,sen,pri,active,notes=d.values()
            try:self.db.update_person(p["id"],name,sen,pri,active,notes); self.refresh_all()
            except sqlite3.IntegrityError: QMessageBox.warning(self,"تنبيه","الاسم مستخدم لشخص آخر.")

    def delete_person(self):
        p=self.selected_person()
        if not p:return
        if QMessageBox.question(self,"تأكيد","هل تريد حذف الشخص المحدد؟")!=QMessageBox.Yes:return
        try:self.db.delete_person(p["id"]); self.refresh_all()
        except ValueError as e: QMessageBox.warning(self,"تعذر الحذف",str(e))

    def add_task(self):
        name=self.task_name.text().strip()
        if not name: QMessageBox.warning(self,"تنبيه","أدخل اسم المهمة."); return
        try:self.db.add_task(name,self.task_count.value()); self.task_name.clear(); self.refresh_tasks(); self.refresh_task_requests()
        except sqlite3.IntegrityError: QMessageBox.warning(self,"تنبيه","المهمة موجودة مسبقاً.")

    def refresh_tasks(self):
        rows=self.db.tasks()
        self.tasks_table.setRowCount(len(rows))
        for r,t in enumerate(rows):
            for c,v in enumerate([t["id"],t["name"],t["default_count"],"نشطة" if t["active"] else "غير نشطة"]):
                self.tasks_table.setItem(r,c,QTableWidgetItem(str(v)))

    def refresh_task_requests(self):
        while self.task_request_layout.count():
            item=self.task_request_layout.takeAt(0)
            if item.widget(): item.widget().deleteLater()
        self.task_request_widgets=[]
        tasks=self.db.tasks(active_only=True)
        if not tasks:
            self.task_request_layout.addWidget(QLabel("لا توجد مهام معرفة. أضف المهام من تبويب المهام."))
        for t in tasks:
            row=QHBoxLayout()
            check=QCheckBox(t["name"])
            task_date=QDateEdit(); task_date.setCalendarPopup(True); task_date.setDate(self.duty_date.date()); task_date.setDisplayFormat("yyyy-MM-dd")
            count=QSpinBox(); count.setRange(1,100); count.setValue(t["default_count"])
            row.addWidget(check)
            row.addWidget(QLabel("تاريخ المهمة:")); row.addWidget(task_date)
            row.addStretch(); row.addWidget(QLabel("العدد:")); row.addWidget(count)
            container=QWidget(); container.setLayout(row); self.task_request_layout.addWidget(container)
            self.task_request_widgets.append((t["id"],check,count,task_date))

    def generate_day(self):
        try:
            days=self.dates_for(self.duty_mode,self.duty_date,self.duty_from,self.duty_to)
            task_requests_by_date={}
            for tid,check,count,task_date in self.task_request_widgets:
                if check.isChecked():
                    task_day=task_date.date().toString("yyyy-MM-dd")
                    task_requests_by_date.setdefault(task_day,[]).append((tid,count.value()))
            outside=[d for d in task_requests_by_date if d not in days]
            if outside:
                QMessageBox.warning(self,"تاريخ مهمة خارج النطاق",
                    "تواريخ المهام التالية خارج نطاق الخفارة المحدد: "+", ".join(outside)+
                    "\\nوسّع نطاق الخفارة أو غيّر تاريخ المهمة.")
                return
            if len(days)>1 and QMessageBox.question(self,"تأكيد",f"إنشاء توزيع يومي للفترة المحددة ({len(days)} يوماً)؟ ستنفذ كل مهمة في تاريخها المختار فقط.")==QMessageBox.No:return
            output=[]
            for day in days:
                if self.db.conn.execute("SELECT COUNT(*) n FROM assignments WHERE assign_date=?",(day,)).fetchone()["n"]:
                    if QMessageBox.question(self,"توزيع موجود",f"يوجد توزيع سابق بتاريخ {day}. استبداله؟")!=QMessageBox.Yes:
                        output.append(f"{day}: تم التخطي لوجود توزيع سابق."); continue
                    self.db.remove_day(day)
                day_requests=task_requests_by_date.get(day,[])
                task_results,duty_names,missing=self.db.generate_day(day,self.duty_count.value(),day_requests)
                lines=[f"نتيجة يوم {day}"]
                for label,names,miss in task_results:
                    lines.append(f"المهمة {label}: {', '.join(names) if names else 'لا يوجد'}")
                    if miss: lines.append(f"نقص {miss} شخص/أشخاص")
                lines.append("الخفارة: "+(", ".join(duty_names) if duty_names else "لا يوجد"))
                if missing: lines.append(f"نقص {missing} شخص/أشخاص لخفارة")
                output.append("\n".join(lines))
            self.day_result.setPlainText("\n\n".join(output)); self.refresh_all()
        except Exception as e: QMessageBox.critical(self,"خطأ",str(e))

    def update_wash_mode_fields(self):
        cycle_mode = self.wash_mode.currentIndex() == 1
        self.wash_anchor.setEnabled(cycle_mode)
        self.wash_active.setEnabled(cycle_mode)
        self.wash_rest.setEnabled(cycle_mode)

    def save_wash_settings(self):
        self.db.set_setting("wash_mode","free" if self.wash_mode.currentIndex()==0 else "cycle")
        self.db.set_setting("wash_active_weeks",self.wash_active.value())
        self.db.set_setting("wash_rest_weeks",self.wash_rest.value())
        self.db.set_setting("wash_anchor_date",self.wash_anchor.date().toString("yyyy-MM-dd"))
        QMessageBox.information(self,"تم","تم حفظ نظام الغسيل وإعدادات الدورة.")

    def add_wash_type(self):
        name=self.new_wash_type.text().strip()
        if not name:
            QMessageBox.warning(self,"تنبيه","اكتب اسم نوع الغسيل أولاً."); return
        types=[x.strip() for x in self.db.setting("wash_types").split(",") if x.strip()]
        if name in types:
            QMessageBox.information(self,"موجود","نوع الغسيل موجود مسبقاً."); return
        types.append(name)
        self.db.set_setting("wash_types",",".join(types))
        self.refresh_wash_types_list(types)
        if hasattr(self,"wash_types_edit"):
            self.wash_types_edit.setText(",".join(types))
        self.new_wash_type.clear()
        QMessageBox.information(self,"تم","تمت إضافة نوع الغسيل وحفظه في الإعدادات.")

    def refresh_wash_types_list(self, types=None):
        """Rebuild the optional type-selection list from saved settings."""
        if types is None:
            types=[x.strip() for x in self.db.setting("wash_types").split(",") if x.strip()]
        self.wash_types_list.clear()
        for nm in types:
            item=QListWidgetItem("  "+nm)
            item.setData(Qt.UserRole,nm)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable | Qt.ItemIsEnabled)
            item.setCheckState(Qt.Unchecked)
            self.wash_types_list.addItem(item)

    def delete_wash_type(self):
        item=self.wash_types_list.currentItem()
        if item is None:
            QMessageBox.warning(self,"لم يتم تحديد نوع","اختر نوع الغسيل المراد حذفه من القائمة أولاً.")
            return
        name=item.data(Qt.UserRole)
        types=[x.strip() for x in self.db.setting("wash_types").split(",") if x.strip()]
        if name not in types:
            self.refresh_wash_types_list(types)
            return
        if len(types)<=1:
            QMessageBox.warning(self,"لا يمكن الحذف","يجب الاحتفاظ بنوع غسيل واحد على الأقل. أضف نوعاً آخر قبل حذف هذا النوع.")
            return
        answer=QMessageBox.question(
            self,"تأكيد حذف نوع الغسيل",
            f"هل تريد حذف النوع «{name}» من قائمة الأنواع المتاحة؟\n\nلن تُحذف سجلات التوزيع السابقة أو تقاريرها."
        )
        if answer!=QMessageBox.Yes:
            return
        types.remove(name)
        self.db.set_setting("wash_types",",".join(types))
        self.refresh_wash_types_list(types)
        if hasattr(self,"wash_types_edit"):
            self.wash_types_edit.setText(",".join(types))
        QMessageBox.information(self,"تم الحذف",f"تم حذف «{name}» من أنواع الغسيل المتاحة. السجلات السابقة محفوظة.")

    @staticmethod
    def wash_weekday_name(day_value):
        names={6:"الأحد",0:"الإثنين",1:"الثلاثاء",2:"الأربعاء",
               3:"الخميس",4:"الجمعة",5:"السبت"}
        return names[day_value.weekday()]

    @staticmethod
    def wash_week_sunday(day_value):
        return day_value - timedelta(days=(day_value.weekday()+1)%7)

    def generate_wash(self):
        start_day=self.wash_from.date().toString("yyyy-MM-dd")
        end_day=self.wash_to.date().toString("yyyy-MM-dd")
        if end_day < start_day:
            QMessageBox.warning(self,"تاريخ غير صحيح","تاريخ النهاية يجب ألا يسبق تاريخ البداية."); return

        all_types=[x.strip() for x in self.db.setting("wash_types").split(",") if x.strip()]
        selected=[self.wash_types_list.item(i).data(Qt.UserRole)
                  for i in range(self.wash_types_list.count())
                  if self.wash_types_list.item(i).checkState()==Qt.Checked]
        # Type selection is optional: an empty selection means use every configured type.
        types=selected or all_types
        if not types:
            QMessageBox.warning(self,"لا توجد أنواع غسيل","أضف نوع غسيل واحداً على الأقل من إعدادات البرنامج."); return

        start_date=date.fromisoformat(start_day); end_date=date.fromisoformat(end_day)
        working_days=[]; current=start_date
        while current<=end_date:
            if current.weekday() in (6,0,1,2,3):
                working_days.append(current)
            current += timedelta(days=1)
        if not working_days:
            QMessageBox.warning(self,"لا توجد أيام نشطة","الفترة المحددة لا تحتوي على أيام من الأحد إلى الخميس."); return

        if self.wash_mode.currentIndex()==1:
            active=self.wash_active.value(); rest=self.wash_rest.value(); cycle=active+rest
            if cycle<=0:
                QMessageBox.warning(self,"إعداد دورة غير صالح","يجب أن يكون عدد أسابيع الغسيل والتوقف أكبر من صفر."); return
            anchor=date.fromisoformat(self.wash_anchor.date().toString("yyyy-MM-dd"))
            anchor_sunday=self.wash_week_sunday(anchor); inactive_weeks=[]
            for day_value in working_days:
                week_start=self.wash_week_sunday(day_value)
                week_index=(week_start-anchor_sunday).days//7
                if week_index % cycle >= active: inactive_weeks.append(week_start.isoformat())
            if inactive_weeks:
                QMessageBox.warning(self,"الفترة تتضمن أسابيع توقف",
                    "النظام التلقائي لا يسمح بالتوزيع في أسابيع التوقف التالية:\n"+
                    ", ".join(sorted(set(inactive_weeks)))+
                    "\nغيّر الفترة أو اختر وضع التاريخ الحر.")
                return

        existing=self.db.conn.execute(
            "SELECT COUNT(*) n FROM assignments WHERE category='غسيل' AND assign_date BETWEEN ? AND ?",
            (start_day,end_day)
        ).fetchone()["n"]
        if existing:
            answer=QMessageBox.question(self,"توزيع سابق موجود",
                "توجد سجلات غسيل سابقة في هذه الفترة. هل تريد استبدال سجلات الغسيل داخل الفترة؟")
            if answer!=QMessageBox.Yes:return
            self.db.conn.execute(
                "DELETE FROM assignments WHERE category='غسيل' AND assign_date BETWEEN ? AND ?",
                (start_day,end_day)
            )
            self.db.conn.commit()

        try:
            output=[f"تقرير الغسيل من {start_day} إلى {end_day}",
                    "أيام التوزيع: الأحد، الإثنين، الثلاثاء، الأربعاء، الخميس",
                    "الجمعة والسبت: مستبعدان",
                    "طريقة الاختيار: تلقائي حسب دورة عدالة موحدة، مع استبعاد الخفارة والمهام",
                    "عدد الأشخاص المطلوب يومياً: "+str(self.wash_count.value()),
                    "الأنواع بالتتابع: "+" ← ".join(types)]
            for index,day_value in enumerate(working_days):
                day=day_value.isoformat(); typ=types[index % len(types)]
                shared_today=set()
                names,missing=self.db.generate_wash(
                    day,end_day,typ,self.wash_count.value(),shared_today,pool_key="wash:daily"
                )
                output.append("\n"+self.wash_weekday_name(day_value)+" — "+day)
                output.append(f"  نوع الغسيل: {typ}")
                output.append("  الأشخاص المكلفون: "+(", ".join(names) if names else "لم يتوفر أشخاص"))
                if missing: output.append(f"  تنبيه: تعذر توفير {missing} شخص/أشخاص.")
            self.wash_result.setPlainText("\n".join(output))
            self.refresh_all()
        except Exception as e:
            QMessageBox.critical(self,"خطأ في إنشاء التوزيع",str(e))

    def export_wash_report(self):
        start=self.wash_from.date().toString("yyyy-MM-dd")
        end=self.wash_to.date().toString("yyyy-MM-dd")
        path,_=QFileDialog.getSaveFileName(self,"تصدير تقرير الغسيل اليومي","wash_daily_report.xlsx","Excel (*.xlsx)")
        if not path:return
        try:
            from openpyxl import Workbook
            wb=Workbook(); ws=wb.active; ws.title="تقرير الغسيل اليومي"
            ws.append(["التاريخ","اليوم","من تاريخ الفترة","إلى تاريخ الفترة",
                       "نوع الغسيل","الشخص","رقم دورة العدالة"])
            rows=self.db.conn.execute("""
                SELECT a.assign_date,a.period_end,a.label,p.name person_name,a.cycle_no
                FROM assignments a JOIN people p ON p.id=a.person_id
                WHERE a.category='غسيل' AND a.assign_date BETWEEN ? AND ?
                ORDER BY a.assign_date,a.label,a.cycle_no,p.name
            """,(start,end)).fetchall()
            for a in rows:
                day_value=date.fromisoformat(a["assign_date"])
                ws.append([a["assign_date"],self.wash_weekday_name(day_value),
                           start,a["period_end"] or end,a["label"],a["person_name"],a["cycle_no"]])
            ws.freeze_panes="A2"
            ws.auto_filter.ref=ws.dimensions
            for col in ws.columns:
                letter=col[0].column_letter
                width=min(34,max(14,max(len(str(cell.value or "")) for cell in col)+2))
                ws.column_dimensions[letter].width=width
            wb.save(path)
            QMessageBox.information(self,"تم",f"تم تصدير {len(rows)} سجل/سجلات يومية إلى Excel.")
        except Exception as e:
            QMessageBox.critical(self,"خطأ في التصدير",str(e))

    def save_wash_types(self):
        types=[x.strip() for x in self.wash_types_edit.text().split(",") if x.strip()]
        if not types: QMessageBox.warning(self,"تنبيه","أدخل نوع غسيل واحداً على الأقل."); return
        # Remove duplicates while preserving the user's order.
        types=list(dict.fromkeys(types))
        self.db.set_setting("wash_types",",".join(types))
        self.refresh_wash_types_list(types)
        QMessageBox.information(self,"تم","تم حفظ أنواع الغسيل وتحديث قائمة أسبوع الغسيل.")

    def refresh_report(self):
        if not hasattr(self,"report_table"):return
        rows=self.db.assignments(self.report_start.date().toString("yyyy-MM-dd"),self.report_end.date().toString("yyyy-MM-dd"))
        self.report_table.setRowCount(len(rows))
        for r,a in enumerate(rows):
            vals=[a["assign_date"],a["category"],a["label"],a["person_name"],a["cycle_no"]]
            for c,v in enumerate(vals):self.report_table.setItem(r,c,QTableWidgetItem(str(v)))

    def import_people(self):
        path,_=QFileDialog.getOpenFileName(self,"استيراد قائمة الأشخاص","","Excel (*.xlsx)")
        if not path:return
        try:
            from openpyxl import load_workbook
            wb=load_workbook(path,data_only=True); ws=wb.active
            added=0
            for row in ws.iter_rows(min_row=2,values_only=True):
                name=row[0] if len(row)>0 else None
                if not name:continue
                seniority=str(row[1])[:10] if len(row)>1 and row[1] else ""
                priority=int(row[2]) if len(row)>2 and row[2] not in (None,"") else added+1
                notes=str(row[3]) if len(row)>3 and row[3] else ""
                try:self.db.add_person(str(name),seniority,priority,notes); added+=1
                except sqlite3.IntegrityError:pass
            self.refresh_all(); QMessageBox.information(self,"اكتمل الاستيراد",f"تم استيراد {added} شخص/أشخاص.\\nالأعمدة: الاسم، تاريخ الأقدمية، ترتيب الأولوية، ملاحظات.")
        except Exception as e:QMessageBox.critical(self,"خطأ في الاستيراد",str(e))

    def export_people(self):
        path,_=QFileDialog.getSaveFileName(self,"تصدير الأشخاص","people.xlsx","Excel (*.xlsx)")
        if not path:return
        try:
            from openpyxl import Workbook
            wb=Workbook(); ws=wb.active; ws.title="الأشخاص"
            ws.append(["الاسم","تاريخ الأقدمية","ترتيب الأولوية","ملاحظات","الحالة"])
            for p in self.db.people():ws.append([p["name"],p["seniority_date"],p["priority_order"],p["notes"],"نشط" if p["active"] else "غير نشط"])
            wb.save(path); QMessageBox.information(self,"تم","تم تصدير قائمة الأشخاص.")
        except Exception as e:QMessageBox.critical(self,"خطأ",str(e))

    def export_report(self):
        path,_=QFileDialog.getSaveFileName(self,"تصدير التقرير","duty_report.xlsx","Excel (*.xlsx)")
        if not path:return
        try:
            from openpyxl import Workbook
            wb=Workbook(); ws=wb.active; ws.title="التوزيع"
            ws.append(["التاريخ","القسم","التوزيع","الشخص","رقم الدورة"])
            for a in self.db.assignments(self.report_start.date().toString("yyyy-MM-dd"),self.report_end.date().toString("yyyy-MM-dd")):
                ws.append([a["assign_date"],a["category"],a["label"],a["person_name"],a["cycle_no"]])
            wb.save(path); QMessageBox.information(self,"تم","تم تصدير التقرير إلى Excel.")
        except Exception as e:QMessageBox.critical(self,"خطأ",str(e))

    def backup_db(self):
        path,_=QFileDialog.getSaveFileName(self,"حفظ نسخة احتياطية","duty_manager_backup.db","SQLite DB (*.db)")
        if not path:return
        try:
            target=sqlite3.connect(path); self.db.conn.backup(target); target.close()
            QMessageBox.information(self,"تم","تم إنشاء النسخة الاحتياطية بنجاح.")
        except Exception as e:QMessageBox.critical(self,"خطأ",str(e))


def main():
    app=QApplication(sys.argv)
    app.setWindowIcon(QIcon(resource_path("assets/app_icon.ico")))
    app.setApplicationName(APP_NAME)
    window=MainWindow(); window.show()
    sys.exit(app.exec())


if __name__=="__main__":
    main()
