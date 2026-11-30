"""Dialogs: batch progress, batch completion and the About window."""

import html
import os
import sys
from typing import override

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QDesktopServices,
    QFont,
    QKeyEvent,
    QPalette,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from ._i18n import _
from ._logging import LOG_LEVELS, configure_logging
from .batch_summary import BatchSummary
from .format import savings_percent, sizeof_fmt
from .icons import imslim_icon, shield_alert_icon
from .result_item import ResultItem, ResultState
from .settings_manager import SettingsManager, config_file_path, log_file_path
from .system_info import static_about_pairs, system_info_pairs
from .theme import apply_muted_palette, combo_stylesheet, form_stylesheet
from .widgets import plain_tooltip
from .workers import VersionProbeTask, start_task

_GITHUB_URL = "https://github.com/dcog989/ImSlim"
_ABOUT_LOGO_PX = 112
# Vertical breathing room around each horizontal rule in the facts table.
_ABOUT_RULE_PADDING = 8
# The completion list is for failures and a sample; a huge batch must not
# build one widget per file on the UI thread.
_MAX_LISTED = 200
_COPY_RESET_MS = 2000

# Log level labels match the values in _logging.LOG_LEVELS, in that order.
_LOG_LEVEL_LABELS: dict[str, str] = {
    "NONE": _("None"),
    "DEBUG": _("Debug"),
    "INFO": _("Info"),
    "WARNING": _("Warning"),
    "ERROR": _("Error"),
}


class ProgressDialog(QDialog):
    """Busy dialog with a running counter and a cancel button."""

    cancel_requested: Signal = Signal()

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setMinimumWidth(320)
        self._closable: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        self.label: QLabel = QLabel(_("Processing…"))
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.label)
        self.bar: QProgressBar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        layout.addWidget(self.bar)
        cancel = QPushButton(_("Cancel"))
        _res = cancel.clicked.connect(self.cancel_requested.emit)
        layout.addWidget(cancel, alignment=Qt.AlignmentFlag.AlignCenter)

    def set_progress(self, done: int, total: int) -> None:
        if total <= 0:
            self.bar.setRange(0, 0)
            return
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        # A figure space is digit-width, so the centred counter keeps its place
        # when the done count gains a digit.
        done_text = str(done).rjust(len(str(total)), "\u2007")
        self.label.setText(_("{done} of {total} images").format(done=done_text, total=total))

    def finish(self) -> None:
        """Close from code; a window-manager close is ignored while running."""
        self._closable = True
        _res = self.close()

    @override
    def closeEvent(self, event: QCloseEvent) -> None:
        # Alt+F4 and the window menu bypass keyPressEvent; Cancel is the way out.
        if self._closable:
            super().closeEvent(event)
            return
        _res = event.ignore()

    @override
    def keyPressEvent(self, event: QKeyEvent) -> None:
        # Escape must not hide a batch that is still running; Cancel is the way out.
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)


def batch_size_totals(result_items: list[ResultItem]) -> tuple[int, int]:
    """Total bytes before and after for the non-failed items.

    Skipped, cancelled and not-yet-processed items keep their source file, so
    their after-size is the original. A finished item reports its real output,
    which may be larger than the source.
    """
    original = 0
    after = 0
    for item in result_items:
        if item.state is ResultState.ERROR:
            continue
        original += item.size
        after += item.new_size if item.state is ResultState.DONE else item.size
    return original, after


class CompletionDialog(QDialog):
    """Batch summary: counts, elapsed time, savings and the files that need attention."""

    def __init__(
        self,
        summary: BatchSummary,
        result_items: list[ResultItem],
        elapsed_seconds: float,
        output_folder: str,
        parent: QWidget | None = None,
        *,
        settings: SettingsManager | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings: SettingsManager | None = settings
        self.setWindowTitle(_("Finished"))
        self.setMinimumWidth(460)
        if settings is not None and settings.completion_geometry:
            # The user's size and position must survive the next batch.
            _res = self.restoreGeometry(settings.completion_geometry)
        self._rows: list[ResultItem] = list(result_items)
        self._summary_rows: list[tuple[str, str]] = []
        self._output_folders: list[str] = (
            [output_folder] if output_folder else self._result_folders()
        )
        cancelled = sum(1 for item in self._rows if item.state is ResultState.CANCELLED)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        self.headline: QLabel = QLabel(
            _("Compression cancelled") if cancelled else _("Compression finished")
        )
        headline_font = self.headline.font()
        headline_font.setPointSize(14)
        headline_font.setBold(True)
        self.headline.setFont(headline_font)
        layout.addWidget(self.headline)

        original, after = batch_size_totals(result_items)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(4)
        row = 0
        _res = self._grid_row(grid, row, _("Images"), str(summary.total))
        row += 1
        _res = self._grid_row(grid, row, _("Time"), _elapsed_text(elapsed_seconds))
        row += 1
        if original:
            _res = self._grid_row(
                grid, row, _("Size"), f"{sizeof_fmt(original)} → {sizeof_fmt(after)}"
            )
            row += 1
        _res = self._grid_row(grid, row, _("Skipped"), str(summary.skipped))
        row += 1
        if cancelled:
            _res = self._grid_row(grid, row, _("Cancelled"), str(cancelled))
            row += 1
        self.failed_label: QLabel = self._grid_row(grid, row, _("Failed"), str(summary.failed))
        if summary.failed:
            self.failed_label.setStyleSheet(f"color: {QColor(Qt.GlobalColor.red).name()};")
        layout.addLayout(grid)

        self.list: QListWidget = QListWidget()
        self.list.setMinimumHeight(120)
        self._populate_list()
        layout.addWidget(self.list, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(_("Close"))
        self.copy_button: QPushButton = QPushButton(_("Copy Results"))
        _res = self.copy_button.clicked.connect(self._copy_results)
        buttons.addButton(self.copy_button, QDialogButtonBox.ButtonRole.ActionRole)
        if len(self._output_folders) == 1:
            open_folder = QPushButton(_("Open Output Folder"))
            _res = open_folder.clicked.connect(self._open_output_folder)
            buttons.addButton(open_folder, QDialogButtonBox.ButtonRole.ActionRole)
        _res = buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

        self._copy_reset: QTimer = QTimer(self)
        self._copy_reset.setSingleShot(True)
        self._copy_reset.setInterval(_COPY_RESET_MS)
        _res = self._copy_reset.timeout.connect(self._reset_copy_button)

    def _grid_row(self, grid: QGridLayout, row: int, label: str, value: str) -> QLabel:
        key = QLabel(label)
        key.setWordWrap(False)
        grid.addWidget(key, row, 0)
        value_label = QLabel(value)
        value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(value_label, row, 1)
        self._summary_rows.append((label, value))
        return value_label

    def _copy_results(self) -> None:
        lines = [self.headline.text()]
        lines += [f"{label}: {value}" for label, value in self._summary_rows]
        lines.append("")
        lines += [self._row_text(item) for item in self._rows]
        QApplication.clipboard().setText("\n".join(lines))
        self.copy_button.setText(_("Copied"))
        self._copy_reset.start()

    def _reset_copy_button(self) -> None:
        self.copy_button.setText(_("Copy Results"))

    @override
    def closeEvent(self, event: QCloseEvent) -> None:
        if self._settings is not None:
            self._settings.completion_geometry = bytes(self.saveGeometry().data())
        super().closeEvent(event)

    def _populate_list(self) -> None:
        failures = [item for item in self._rows if item.state is ResultState.ERROR]
        others = [item for item in self._rows if item.state is not ResultState.ERROR]
        shown = failures[:_MAX_LISTED]
        shown += others[: max(0, _MAX_LISTED - len(shown))]
        error_icon = shield_alert_icon(QColor(Qt.GlobalColor.red), 16) if failures else None
        for item in shown:
            entry = QListWidgetItem(self._row_text(item))
            entry.setToolTip(plain_tooltip(item.error_details_message or item.error_message))
            if item.state is ResultState.ERROR:
                entry.setForeground(QColor(Qt.GlobalColor.red))
                if error_icon is not None:
                    entry.setIcon(error_icon)
            self.list.addItem(entry)
        remaining = len(self._rows) - len(shown)
        if remaining:
            self.list.addItem(
                QListWidgetItem(_("… and {count} more files").format(count=remaining))
            )
        if not self._rows:
            self.list.hide()

    @staticmethod
    def _row_text(item: ResultItem) -> str:
        name = os.path.basename(item.filename)
        match item.state:
            case ResultState.ERROR:
                text = _("Failed: {name}").format(name=name)
                return f"{text} — {item.error_message}" if item.error_message else text
            case ResultState.SKIPPED:
                return _("{name} — Skipped").format(name=name)
            case ResultState.CANCELLED:
                return _("Cancelled: {name}").format(name=name)
            case _:
                percent = savings_percent(item.size, item.new_size)
                return _("{name} — {percent}%").format(name=name, percent=percent)

    def _result_folders(self) -> list[str]:
        """The folders the batch wrote to, when it did not use one output folder."""
        folders: list[str] = []
        for item in self._rows:
            folder = os.path.dirname(item.new_filename)
            # Membership first: a large batch must not stat once per row.
            if folder and folder not in folders and os.path.isdir(folder):
                folders.append(folder)
        return folders

    def _open_output_folder(self) -> None:
        if not self._output_folders:
            return
        folder = self._output_folders[0]
        if os.path.isdir(folder):
            _res = QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


def _elapsed_text(seconds: float) -> str:
    if seconds < 60:
        return _("{seconds:.1f} s").format(seconds=seconds)
    total = round(seconds)
    minutes, secs = divmod(total, 60)
    return _("{minutes} min {seconds:.0f} s").format(minutes=minutes, seconds=secs)


def _install_directory() -> str:
    """Where the running app lives: the AppImage, the frozen bundle, or the package."""
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        return os.path.dirname(appimage)
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


class AboutView(QWidget):
    """Logo, tagline, facts table with clickable paths, log level, links and copyright."""

    def __init__(self, settings: SettingsManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings: SettingsManager = settings
        self._tool_pairs: list[tuple[str, str]] = []
        self._populated: bool = False
        self._probe_worker: VersionProbeTask | None = None
        self._muted: list[tuple[QWidget, float, QPalette.ColorRole, QPalette.ColorRole]] = []
        self._log_level_combo: QComboBox | None = None
        self._refreshing_theme: bool = False
        self._build()

    def _mute(
        self,
        widget: QWidget,
        factor: float = 0.5,
        *,
        fg_role: QPalette.ColorRole = QPalette.ColorRole.Text,
        bg_role: QPalette.ColorRole = QPalette.ColorRole.Base,
    ) -> None:
        apply_muted_palette(widget, factor, fg_role=fg_role, bg_role=bg_role)
        self._muted.append((widget, factor, fg_role, bg_role))

    @override
    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.PaletteChange:
            self.refresh_theme()
        super().changeEvent(event)

    def refresh_theme(self) -> None:
        """Re-apply the colors baked into stylesheets after a palette change."""
        if self._refreshing_theme:
            return
        self._refreshing_theme = True
        try:
            for widget, factor, fg_role, bg_role in self._muted:
                apply_muted_palette(widget, factor, fg_role=fg_role, bg_role=bg_role)
            self.setStyleSheet(form_stylesheet())
            if self._log_level_combo is not None:
                self._log_level_combo.setStyleSheet(combo_stylesheet())
        finally:
            self._refreshing_theme = False

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.setStyleSheet(form_stylesheet())

        icon = QLabel()
        icon.setPixmap(imslim_icon().pixmap(_ABOUT_LOGO_PX))
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(icon)
        layout.addSpacing(8)

        title = QLabel("ImSlim")
        title_font = QFont("DejaVu Sans Mono")
        title_font.setPixelSize(28)
        title_font.setWeight(QFont.Weight.Bold)
        title.setFont(title_font)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        layout.addSpacing(8)

        tagline = QLabel(_("Compress common image formats, lossless or lossy."))
        self._mute(tagline)
        tagline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(tagline)

        table = QGridLayout()
        table.setHorizontalSpacing(32)
        table.setVerticalSpacing(8)
        table.setColumnMinimumWidth(0, 64)
        table.setColumnStretch(1, 1)

        row = 0
        self._add_separator(table, row)
        row += 1
        self._add_row(table, row, _("Version"), QLabel(__version__))
        row += 1
        self._add_row(table, row, _("Install"), self._path_link(_install_directory()))
        row += 1
        self._add_row(
            table,
            row,
            _("Config"),
            self._path_link(os.path.dirname(config_file_path())),
        )
        row += 1
        self._add_row(
            table,
            row,
            _("Logs"),
            self._path_link(os.path.dirname(log_file_path())),
        )
        row += 1
        self._add_row(table, row, _("Log level"), self._build_log_level())
        row += 1
        self._add_separator(table, row)
        row += 1

        self.copy_button: QPushButton = QPushButton(_("Copy system information"))
        self.copy_button.setMinimumWidth(180)
        # The probe runs off the UI thread; wait for it so the copied text
        # always carries the tool versions.
        self.copy_button.setEnabled(False)
        _res = self.copy_button.clicked.connect(self._copy_environment)
        table.addWidget(
            self.copy_button,
            row,
            0,
            1,
            2,
            alignment=Qt.AlignmentFlag.AlignHCenter,
        )
        layout.addLayout(table)
        self._copy_reset: QTimer = QTimer(self)
        self._copy_reset.setSingleShot(True)
        self._copy_reset.setInterval(_COPY_RESET_MS)
        _res = self._copy_reset.timeout.connect(self._reset_copy_button)

        layout.addSpacing(8)
        links = QHBoxLayout()
        links.setSpacing(16)
        links.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        for text, url in (
            (_("Website"), _GITHUB_URL),
            (_("Releases"), f"{_GITHUB_URL}/releases"),
            (_("Report a bug"), f"{_GITHUB_URL}/issues/new"),
        ):
            links.addWidget(self._link(text, QUrl(url)))
        layout.addLayout(links)

        footer = QLabel(_("ImSlim © since 2026. GPL-3.0 License."))
        self._mute(footer, factor=0.6)
        footer_font = footer.font()
        footer_font.setPointSizeF(max(1.0, footer_font.pointSizeF() - 2))
        footer.setFont(footer_font)
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(footer)
        layout.addStretch(1)

    def _build_log_level(self) -> QComboBox:
        combo = QComboBox()
        combo.addItems([_LOG_LEVEL_LABELS[level] for level in LOG_LEVELS])
        combo.setStyleSheet(combo_stylesheet())
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        level = self._settings.log_level
        combo.setCurrentIndex(LOG_LEVELS.index(level) if level in LOG_LEVELS else 1)
        _res = combo.currentIndexChanged.connect(self._on_log_level)
        self._log_level_combo = combo
        return combo

    def _on_log_level(self, index: int) -> None:
        self._settings.log_level = LOG_LEVELS[index]
        configure_logging(self._settings)

    def _add_row(self, grid: QGridLayout, row: int, label: str, value: QWidget) -> None:
        key = QLabel(label)
        self._mute(key)
        key.setMinimumWidth(64)
        key.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(key, row, 0)
        if isinstance(value, QLabel):
            value.setMaximumWidth(420)
        grid.addWidget(
            value,
            row,
            1,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        )

    def _add_separator(self, grid: QGridLayout, row: int) -> None:
        holder = QWidget()
        holder_layout = QVBoxLayout(holder)
        holder_layout.setContentsMargins(0, _ABOUT_RULE_PADDING, 0, _ABOUT_RULE_PADDING)
        holder_layout.setSpacing(0)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        self._mute(
            line,
            factor=0.6,
            fg_role=QPalette.ColorRole.WindowText,
            bg_role=QPalette.ColorRole.Window,
        )
        holder_layout.addWidget(line)
        grid.addWidget(holder, row, 0, 1, 2)

    @staticmethod
    def _link(text: str, url: QUrl) -> QLabel:
        label = QLabel(f'<a href="{html.escape(url.toString(), quote=True)}">{text}</a>')
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setOpenExternalLinks(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        return label

    def _path_link(self, path: str) -> QLabel:
        label = self._link(html.escape(path), QUrl.fromLocalFile(path))
        label.setToolTip(plain_tooltip(path))
        return label

    def populate(self) -> None:
        if self._populated:
            return
        self._populated = True
        # Only the tool versions need work; they spawn subprocesses, so probe
        # them off the UI thread for the environment copied into bug reports.
        worker = VersionProbeTask()
        _res = worker.versions_ready.connect(self._on_versions)
        _res = worker.finished.connect(self._on_probe_finished)
        self._probe_worker = worker
        start_task(worker)

    def _env_text(self) -> str:
        lines: list[str] = [f"ImSlim: {__version__}"]
        lines += [f"{key}: {value}" for key, value in static_about_pairs()]
        lines += [f"{key}: {value}" for key, value in system_info_pairs()]
        qt_platform = QApplication.platformName()
        if qt_platform:
            lines.append(f"Qt Platform: {qt_platform}")
        lines += [f"{key}: {value}" for key, value in self._tool_pairs]
        return "\n".join(lines)

    def _on_versions(self, tool_pairs: list[tuple[str, str]]) -> None:
        self._tool_pairs = tool_pairs
        self.copy_button.setEnabled(True)

    def _on_probe_finished(self) -> None:
        self._probe_worker = None
        self.copy_button.setEnabled(True)

    def cancel_probe(self, _result: int = 0) -> None:
        """Stop the probe when the About window closes or the app quits."""
        if self._probe_worker is not None:
            self._probe_worker.cancel()

    def _reset_copy_button(self) -> None:
        self.copy_button.setText(_("Copy system information"))

    def _copy_environment(self) -> None:
        QApplication.clipboard().setText(self._env_text())
        self.copy_button.setText(_("Copied"))
        self._copy_reset.start()


class AboutDialog(QDialog):
    """The About tab content in its own window, opened from column 2."""

    def __init__(self, settings: SettingsManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("About ImSlim"))
        self.tab: AboutView = AboutView(settings)
        _res = self.finished.connect(self.tab.cancel_probe)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tab)
        self.resize(620, self.sizeHint().height())
        self.tab.populate()
