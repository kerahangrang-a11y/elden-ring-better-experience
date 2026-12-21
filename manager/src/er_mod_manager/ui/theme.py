from __future__ import annotations

APP_STYLESHEET = """
QWidget {
    color: #d6dde7;
    font-family: "Segoe UI Variable Text", "Microsoft YaHei UI", "Segoe UI";
    font-size: 10pt;
}
QWidget#root, QMainWindow, QFrame#contentFrame {
    background-color: #101318;
}
QFrame#navRail {
    background-color: #151920;
    border-right: 1px solid #29313c;
}
QLabel#brand {
    color: #f3f7fb;
    font-size: 14pt;
    font-weight: 700;
}
QLabel#brandSub {
    color: #778596;
    font-size: 8pt;
    font-weight: 700;
}
QLabel#versionTag {
    color: #b6e7df;
    background-color: #1c2e2d;
    border: 1px solid #315451;
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 8pt;
    font-weight: 700;
}
QLabel#sectionLabel, QLabel#metricLabel, QLabel#inspectorMeta, QLabel#fieldLabel {
    color: #8f9cac;
    font-size: 8.5pt;
    font-weight: 700;
}
QLabel#sidebarFooter {
    color: #657283;
    font-size: 8pt;
}
QPushButton#navButton {
    background-color: transparent;
    color: #9aa7b7;
    border: 1px solid transparent;
    border-left: 3px solid transparent;
    border-radius: 6px;
    padding: 9px 10px 9px 12px;
    text-align: left;
    font-weight: 600;
}
QPushButton#navButton:hover {
    background-color: #1c222b;
    color: #e7edf4;
}
QPushButton#navButton:checked {
    background-color: #1b302f;
    border-color: #294b48;
    border-left: 3px solid #58d1bd;
    color: #f6fafc;
}
QPushButton#navButton:focus {
    border-color: #68d6c5;
}
QFrame#envRow {
    background-color: #1a1f27;
    border: 1px solid #252d38;
    border-radius: 6px;
}
QLabel#envText {
    color: #bcc7d4;
    font-size: 8.5pt;
}
QFrame#topBar {
    background-color: #13171d;
    border-bottom: 1px solid #29313c;
}
QLabel#pageTitle {
    color: #f3f7fb;
    font-size: 18pt;
    font-weight: 700;
}
QLabel#sectionHeader {
    color: #e6ecf3;
    font-size: 10.5pt;
    font-weight: 700;
}
QLabel#pageSubtitle, QLabel#muted, QLabel#selectionSummary {
    color: #8d9aaa;
}
QLabel#selectionSummary {
    padding: 0 4px;
    font-size: 9pt;
}
QLabel#jobStatus {
    color: #69d3c2;
    font-size: 9pt;
    font-weight: 600;
}
QFrame#metricItem, QFrame#pluginInspector, QFrame#pagePanel, QFrame#filePanel {
    background-color: #181d24;
    border: 1px solid #2a323d;
    border-radius: 7px;
}
QFrame#metricItem {
    border-top: 2px solid #2e4d4a;
}
QLabel#metricValue {
    color: #f3f7fb;
    font-size: 15pt;
    font-weight: 700;
}
QFrame#toolbar, QFrame#summaryBar {
    background-color: #181d24;
    border: 1px solid #2a323d;
    border-radius: 7px;
}
QFrame#rowActions {
    background-color: transparent;
    border: none;
}
QMessageBox {
    background-color: #151a21;
}
QMessageBox QLabel {
    color: #e6ecf3;
    background-color: transparent;
}
QMessageBox QPushButton {
    min-width: 72px;
}
QDialog#packFilesDialog {
    background-color: #101318;
    color: #d6dde7;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #0e1217;
    color: #e6ecf3;
    border: 1px solid #343e4b;
    border-radius: 6px;
    padding: 6px 10px;
    min-height: 20px;
    selection-background-color: #28645c;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus {
    border-color: #68d6c5;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
    color: #667281;
    background-color: #151a20;
    border-color: #252c36;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QPushButton {
    background-color: #202630;
    color: #e2e8f0;
    border: 1px solid #36414e;
    border-radius: 6px;
    padding: 6px 12px;
    min-height: 20px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #28313d;
    border-color: #4b5969;
    color: #f6f9fc;
}
QPushButton:pressed {
    background-color: #1a2028;
}
QPushButton:focus {
    border-color: #68d6c5;
}
QPushButton:disabled {
    background-color: #171b21;
    color: #5d6877;
    border-color: #252c35;
}
QPushButton#primaryButton {
    background-color: #1f8174;
    color: #f5fffc;
    border-color: #36a897;
}
QPushButton#primaryButton:hover {
    background-color: #26978a;
    border-color: #5ec9ba;
}
QPushButton#primaryButton:pressed {
    background-color: #186a60;
}
QPushButton#primaryButton:focus {
    border-color: #a3f1e7;
}
QPushButton#primaryButton:disabled {
    background-color: #182220;
    color: #61706e;
    border-color: #293633;
}
QPushButton#secondaryButton {
    background-color: #202630;
}
QPushButton#secondaryButton:disabled {
    background-color: #171b21;
    color: #5d6877;
    border-color: #252c35;
}
QPushButton#dangerButton {
    background-color: #211c22;
    color: #f0a1a7;
    border-color: #52333a;
}
QPushButton#dangerButton:hover {
    background-color: #35232a;
    color: #ffd4d7;
    border-color: #864650;
}
QPushButton#dangerButton:disabled {
    background-color: #171b21;
    color: #5d6877;
    border-color: #252c35;
}
QPushButton#iconButton,
QPushButton#iconDangerButton {
    padding: 0;
    min-height: 0;
    border-radius: 6px;
}
QPushButton#iconDangerButton {
    background-color: transparent;
    border-color: transparent;
}
QPushButton#iconDangerButton:hover {
    background-color: #35232a;
    border-color: #864650;
}
QPushButton#iconDangerButton:pressed {
    background-color: #291b21;
    border-color: #6d3a42;
}
QPushButton#iconDangerButton:focus {
    border-color: #c56b76;
}
QPushButton#iconDangerButton:disabled,
QPushButton#iconButton:disabled {
    background-color: transparent;
    border-color: transparent;
}
QPushButton#flatButton {
    background-color: transparent;
    border-color: transparent;
    color: #aeb9c6;
    padding: 5px 8px;
}
QPushButton#flatButton:hover {
    background-color: #222832;
    color: #f2f6fa;
}
QPushButton#flatButton:disabled {
    background-color: transparent;
    border-color: transparent;
    color: #5c6775;
}
QLabel#banner {
    border-radius: 6px;
    padding: 9px 12px;
    font-weight: 600;
}
QLabel#banner[severity="success"] {
    background-color: #1b332c;
    color: #8fdab8;
    border: 1px solid #315b4b;
}
QLabel#banner[severity="danger"] {
    background-color: #382226;
    color: #f0a0a5;
    border: 1px solid #6d3a42;
}
QLabel#banner[severity="warning"] {
    background-color: #342d20;
    color: #e8c27b;
    border: 1px solid #65522e;
}
QLabel#banner[severity="info"] {
    background-color: #1f3030;
    color: #a9d9d2;
    border: 1px solid #385a56;
}
QLabel#statusBadge {
    border-radius: 4px;
    padding: 3px 7px;
    font-size: 8.5pt;
    font-weight: 700;
}
QLabel#statusBadge[state="ok"] {
    background-color: #1c352d;
    color: #84d8b2;
    border: 1px solid #31594a;
}
QLabel#statusBadge[state="warn"] {
    background-color: #373020;
    color: #e6be73;
    border: 1px solid #65512d;
}
QLabel#statusBadge[state="danger"] {
    background-color: #3a2429;
    color: #f09aa0;
    border: 1px solid #6c3b43;
}
QLabel#statusBadge[state="muted"] {
    background-color: #222933;
    color: #9da9b8;
    border: 1px solid #37414f;
}
QLabel#inspectorTitle {
    color: #f3f7fb;
    font-size: 13pt;
    font-weight: 700;
}
QLabel#inspectorValue {
    color: #d9e1ea;
}
QListWidget#detailList, QListWidget#activityList, QListWidget#profileList {
    background-color: transparent;
    border: none;
    outline: 0;
}
QListWidget#detailList::item, QListWidget#activityList::item {
    color: #c4ceda;
    padding: 7px 4px;
    border-bottom: 1px solid #252c35;
}
QListWidget#activityList::item {
    padding: 9px 5px;
}
QListWidget#profileList::item {
    color: #c4ceda;
    padding: 9px 8px;
    border-radius: 6px;
}
QListWidget#profileList::item:selected {
    background-color: #20403d;
    color: #ffffff;
}
QTableView, QTableWidget {
    background-color: #13171d;
    alternate-background-color: #171c23;
    color: #d7dee8;
    border: 1px solid #2a323d;
    border-radius: 7px;
    gridline-color: #252c35;
    selection-background-color: #214a45;
    selection-color: #ffffff;
    outline: 0;
}
QTableView::item, QTableWidget::item {
    padding: 7px 10px;
    border-bottom: 1px solid #242b34;
}
QTableView::item:selected, QTableWidget::item:selected {
    background-color: #214a45;
    color: #ffffff;
}
QHeaderView::section {
    background-color: #1b2129;
    color: #9fadbd;
    border: none;
    border-right: 1px solid #2a323d;
    border-bottom: 1px solid #2d3641;
    padding: 8px 10px;
    font-weight: 700;
}
QTabWidget#configTabs::pane {
    border: 1px solid #2a323d;
    border-radius: 7px;
    background-color: #181d24;
}
QTabWidget#configTabs QTabBar::tab {
    background-color: #1b2129;
    color: #8f9cac;
    border: 1px solid #2a323d;
    padding: 7px 13px;
}
QTabWidget#configTabs QTabBar::tab:selected {
    background-color: #203b39;
    color: #f3f7fb;
    border-bottom-color: #203b39;
}
QPlainTextEdit#configEditor {
    background-color: #0e1217;
    color: #dce3ec;
    border: 1px solid #2a323d;
    border-radius: 7px;
    padding: 10px;
    selection-background-color: #28645c;
    selection-color: #ffffff;
}
QGroupBox#configGroup {
    background-color: #151a20;
    border: 1px solid #2a323d;
    border-radius: 7px;
    margin-top: 12px;
    padding-top: 10px;
    font-weight: 700;
    color: #edf2f7;
}
QGroupBox#configGroup::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: #d7dee8;
}
QFrame#configField {
    background-color: transparent;
    border-bottom: 1px solid #252c35;
}
QLabel#configFieldLabel {
    color: #e1e7ee;
    font-weight: 600;
}
QLabel#configHelp, QLabel#configSummary {
    color: #8996a6;
    font-size: 8.5pt;
}
QLabel#modifiedBadge {
    color: #e8c27b;
    background-color: #332c1f;
    border: 1px solid #62512e;
    border-radius: 4px;
    padding: 1px 5px;
    font-size: 8pt;
}
QCheckBox {
    color: #c7d0db;
    spacing: 7px;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #475362;
    border-radius: 4px;
    background-color: #0e1217;
}
QCheckBox::indicator:hover {
    border-color: #68d6c5;
}
QCheckBox::indicator:checked {
    border-color: #5ccfbd;
    background-color: #258d80;
}
QCheckBox::indicator:disabled {
    border-color: #2d3641;
    background-color: #171b21;
}
QScrollArea, QScrollArea#configScroll, QWidget#configContainer {
    background-color: transparent;
    border: none;
}
QSplitter::handle {
    background-color: #252c35;
}
QSplitter::handle:horizontal {
    width: 4px;
}
QScrollBar:vertical {
    background: #13171d;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #424e5d;
    min-height: 26px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #586779;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QToolTip {
    color: #f1f5f9;
    background-color: #222832;
    border: 1px solid #465362;
    padding: 6px;
}
QStatusBar {
    background-color: #151920;
    color: #929faf;
    border-top: 1px solid #29313c;
}
"""
