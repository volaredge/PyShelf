"""A bounded, session-local queue. Qt widgets and SQLite stay on the GUI thread."""

from dataclasses import dataclass, field
from datetime import datetime
from time import monotonic

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QPlainTextEdit

from pyshelf.services.core import sanitize
from pyshelf.ui.style import BLUE, GREEN, MUTED, ORANGE, box, label
from pyshelf.ui.widgets import Page, action, card, put, table


@dataclass(eq=False)
class Entry:
    name: str
    exe: str
    work: object = None
    done: object = None
    cancel: object = None
    group: str = ""
    requires: tuple[str, ...] = ()
    state: str = "等待中"
    logs: list = field(default_factory=list)
    folder: str = ""
    started: float = 0
    elapsed: float = 0
    worker: object = None
    time: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))

    def log(self, text):
        self.logs.append(sanitize(str(text))[-4000:])
        if len(self.logs) > 350:
            del self.logs[:50]


ACTIVE = {"等待中", "运行中", "取消中"}


class Worker(QThread):
    line = Signal(str)

    def __init__(self, owner, entry):
        super().__init__(owner)
        self.entry = entry
        self.error = ""
        self.result = None

    def run(self):
        try:
            self.result = self.entry.work(self.line.emit, self.isInterruptionRequested)
        except InterruptedError:
            self.error = "已取消"
        except Exception as exc:
            self.error = sanitize(str(exc)) or type(exc).__name__


class Tasks(Page):
    def __init__(self, host):
        super().__init__(
            host, "任务中心", "本次会话的进度和日志。写入环境的操作需在确认窗口中完成。"
        )
        self.entries = []
        self.paused = False
        self.pause = action(self.heading, "暂停队列", "pause", self.toggle)
        action(self.heading, "清除已结束", "broom", self.clear)
        v = card(self.v, weight=1)
        self.count = label("", 14, BLUE, True)
        v.addWidget(self.count)
        self.t = table(["任务", "提交时间", "状态", "耗时", "最近消息"], [160, 90, 82, 76, 0])
        self.t.currentCellChanged.connect(self.details)
        v.addWidget(self.t, 3)
        bar = box(gap=8)
        bar.addWidget(label("任务日志", 14, MUTED, True))
        bar.addStretch()
        self.open = action(bar, "打开目录", "folder-open-outline", self.reveal, "flat")
        self.retry = action(bar, "重新执行", "refresh", self.repeat)
        self.stop = action(bar, "取消任务", "close-circle-outline", self.abort, "soft")
        v.addLayout(bar)
        self.logs = QPlainTextEdit(readOnly=True)
        self.logs.setMinimumHeight(90)
        v.addWidget(self.logs, 2)
        self.timer = QTimer(self, interval=600)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    def tick(self):
        if self.isVisible() and self.active():
            self.refresh()

    def active(self):
        return [e for e in self.entries if e.state in ACTIVE]

    def begin(self, name, cancel=None, exe=None):
        entry = Entry(
            name,
            exe or self.host.env.currentData() or "",
            cancel=cancel,
            started=monotonic(),
            state="运行中",
        )
        self.entries.insert(0, entry)
        self.changed()
        return entry

    def submission_note(self, name):
        if self.host.shown("tasks") and self.host.enabled("tasks"):
            return name + "已提交，进度与错误见任务中心"
        return name + "已提交，结果见底部状态栏"

    def submit(self, name, work, done=None, group="", exe=None, requires=()):
        if not all(self.host.permit(k) for k in requires):
            return None
        entry = Entry(
            name,
            exe or self.host.env.currentData() or "",
            work,
            done,
            group=group,
            requires=requires,
        )
        self.entries.insert(0, entry)
        self.host.tell(
            "已提交 · "
            + name
            + (
                "，可在任务中心查看"
                if self.host.enabled("tasks") and self.host.shown("tasks")
                else ""
            )
        )
        self.schedule()
        return entry

    def apply_features(self):
        for entry in self.entries:
            if entry.state == "等待中" and not all(self.host.enabled(k) for k in entry.requires):
                self.finish(entry, "已取消", "相关功能已停用")
        self.details()

    def schedule(self):
        running = [e for e in self.active() if e.worker]
        for entry in reversed(self.entries):
            if self.paused or len(running) >= self.host.prefs.values["workers"]:
                break
            if entry.state != "等待中" or (
                entry.group and any(e.group == entry.group for e in running)
            ):
                continue
            if not all(self.host.enabled(k) for k in entry.requires):
                self.finish(entry, "已取消", "当前模式不允许此任务")
                continue
            entry.state = "运行中"
            entry.started = monotonic()
            worker = entry.worker = Worker(self, entry)
            worker.line.connect(self.receive, Qt.QueuedConnection)
            worker.finished.connect(self.complete, Qt.QueuedConnection)
            running.append(entry)
            worker.start()
        self.changed()

    def receive(self, text):
        self.sender().entry.log(text)

    def complete(self):
        worker = self.sender()
        entry = worker.entry
        entry.worker = None
        try:
            if entry.state == "取消中" or worker.error == "已取消":
                self.finish(entry, "已取消")
            elif worker.error:
                self.finish(entry, "失败", worker.error)
            else:
                note = entry.done(worker.result, entry) if entry.done else ""
                self.finish(entry, "完成", note or "处理完成")
        except Exception as exc:
            self.finish(entry, "失败", str(exc))
        finally:
            worker.deleteLater()
            self.schedule()

    def finish(self, entry, state, note=""):
        entry.state = state
        entry.elapsed = monotonic() - entry.started if entry.started else 0
        entry.cancel = None
        if note:
            entry.log(note)
        if entry.work:
            self.host.store.record(entry.exe, entry.name, state, "\n".join(entry.logs[-5:]))
            if self.host.stack.currentWidget() is self.host.dashboard:
                self.host.dashboard.load_history()
            self.host.tell(f"{entry.name} · {state}  " + (note or "")[:90])
            if state == "完成":
                entry.work = entry.done = None
        self.changed()

    def changed(self):
        self.host.task_button.setText(
            f"任务  {len(self.active())}" if self.active() else "任务中心"
        )
        if self.isVisible():
            self.refresh()

    def selected(self):
        cell = self.t.item(self.t.currentRow(), 0)
        return cell.data(Qt.UserRole) if cell else None

    def refresh(self):
        chosen = self.selected()
        self.t.blockSignals(True)
        self.t.setRowCount(len(self.entries))
        idx = 0
        for i, e in enumerate(self.entries):
            if e is chosen:
                idx = i
            elapsed = monotonic() - e.started if e.started and e.state in ACTIVE else e.elapsed
            put(self.t, i, 0, e.name).setData(Qt.UserRole, e)
            put(self.t, i, 1, e.time, MUTED)
            put(
                self.t,
                i,
                2,
                e.state,
                {"完成": GREEN, "失败": ORANGE, "运行中": BLUE}.get(e.state, MUTED),
            )
            put(self.t, i, 3, f"{elapsed:.1f} s", MUTED)
            put(self.t, i, 4, (e.logs[-1].splitlines() or [""])[-1] if e.logs else e.exe, MUTED)
        if self.entries:
            self.t.setCurrentCell(idx, 0)
        self.t.blockSignals(False)
        self.count.setText(
            "     ".join(
                f"{s}  {sum(e.state == s for e in self.entries)}"
                for s in ("运行中", "等待中", "完成", "失败", "已取消")
            )
        )
        self.details()

    def details(self, *_):
        e = self.selected()
        self.stop.setEnabled(bool(e and e.state in {"运行中", "等待中"} and (e.cancel or e.work)))
        self.retry.setEnabled(
            bool(
                e
                and e.work
                and e.state in {"失败", "已取消"}
                and all(self.host.enabled(k) for k in e.requires)
            )
        )
        self.open.setEnabled(bool(e and e.folder))
        text = (
            "\n".join([e.exe, *e.logs])
            if e
            else "暂无任务。分析项目、下载依赖或检查更新后在此查看。"
        )
        if self.logs.toPlainText() != text:
            self.logs.setPlainText(text)
            self.logs.verticalScrollBar().setValue(self.logs.verticalScrollBar().maximum())

    def abort(self):
        e = self.selected()
        if not e:
            return
        if e.state == "等待中":
            self.finish(e, "已取消")
        elif e.state == "运行中":
            e.state = "取消中"
            if e.worker:
                e.worker.requestInterruption()
            elif e.cancel:
                e.cancel()
        self.changed()

    def repeat(self):
        e = self.selected()
        if e and e.work and e.state not in ACTIVE:
            self.submit(e.name, e.work, e.done, e.group, e.exe, requires=e.requires)

    def toggle(self):
        self.paused = not self.paused
        self.pause.setText("继续队列" if self.paused else "暂停队列")
        self.schedule()

    def clear(self):
        self.entries = self.active()
        self.changed()

    def reveal(self):
        if self.selected():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.selected().folder))
