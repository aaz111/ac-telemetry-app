# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller 打包配置 —— AC 遥测分析（PySide6 版）。

两个必须显式处理的点
--------------------
1) pyqtgraph 的 colormap 是**数据文件**（colors/maps/*.csv），不是代码。
   PyInstaller 不会自动收集，漏掉的话 G-G 图和赛道俯视图的 turbo 着色
   会在打包后抛 FileNotFoundError。用 collect_data_files 收进来。

2) PySide6 的 WebEngine / Qt3D / QtCharts 等模块本项目完全没用到，
   默认会被收进去让体积翻好几倍。用 excludes 排除。

打包命令：
    python build_exe.py            # 一键打包（推荐）
    pyinstaller ac_telemetry.spec  # 或直接用它
"""
from PyInstaller.utils.hooks import collect_data_files

datas = []
# pyqtgraph 的 colormap 数据（turbo.csv 等）
datas += collect_data_files("pyqtgraph")

# 应用图标（运行时用 QIcon 设窗口/任务栏图标）。
# PyInstaller 的 EXE(icon=...) 只改 **exe 文件本身**的图标，
# 程序跑起来后任务栏显示的图标要由代码 QApplication.setWindowIcon()
# 指定 —— 所以图标文件必须作为 datas 打进包里，运行时用
# session.resource_path("assets/app.ico") 定位。
datas += [("assets/app.ico", "assets")]

# 把 data/ 下的遥测 json 一起打进去，exe 开箱即用。
# 注意：data/ 会被放在 exe 同级目录（见 build_exe.py 的拷贝步骤），
# 这里不打进去 —— 因为程序是往 exe 同级的 data/ 读写，
# 打进 _internal 里反而会被当成只读资源。

block_cipher = None

a = Analysis(
    ["app.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "pyqtgraph",
        "PySide6.QtCore",
        "PySide6.QtGui",
        "PySide6.QtWidgets",
        # ⚠ core.corners 目前**只在 --selftest 的函数体内被 import**
        # （app.py 的 `_corners()`），PyInstaller 的静态分析不一定能追到
        # 函数作用域里的延迟导入。不显式声明的话，可能出现
        # "源码能自检通过、exe 里 SELFTEST corners FAIL" 的情况
        # —— 正是 6.23b 那类"改了源码没进包"的坑。
        # 等弯道识别接进 UI 后（顶层 import）这行仍可保留，无害。
        "core.corners",
        "core.ai_line",
        "core.updater",
        "ui.update_controller",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 这些模块本项目一律不用，排除后体积小很多
    excludes=[
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtWebChannel",
        "PySide6.QtWebSockets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.Qt3DInput",
        "PySide6.Qt3DLogic",
        "PySide6.Qt3DAnimation",
        "PySide6.Qt3DExtras",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtQuick",
        "PySide6.QtQuick3D",
        "PySide6.QtQml",
        "PySide6.QtQuickWidgets",
        "PySide6.QtBluetooth",
        "PySide6.QtNfc",
        "PySide6.QtPositioning",
        "PySide6.QtLocation",
        "PySide6.QtSerialPort",
        "PySide6.QtSql",
        "PySide6.QtTest",
        "PySide6.QtDesigner",
        "PySide6.QtHelp",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtSpatialAudio",
        "PySide6.QtRemoteObjects",
        "PySide6.QtScxml",
        "PySide6.QtStateMachine",
        "PySide6.QtTextToSpeech",
        "PySide6.QtUiTools",
        "PySide6.QtSensors",
        # 注意：PySide6.QtOpenGL / QtOpenGLWidgets **不能排除** ——
        # pyqtgraph 的 PlotCurveItem → Qt.OpenGLHelpers 会 import 它，
        # 排除后打包版启动即崩：ModuleNotFoundError: No module named 'PySide6.QtOpenGL'
        "tkinter",
        "matplotlib",
        "_tkinter",
        "PIL",
        "scipy",
        "pandas",
        "IPython",
        "pytest",
        "PyInstaller",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AC遥测分析",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # 应用图标（assets/app.ico，由 make_icon.py 生成，含 16~256 共 7 个尺寸）
    icon="assets/app.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AC遥测分析",
)
