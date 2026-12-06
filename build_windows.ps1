param(
    [string]$PythonPath,
    [switch]$VerifyOpenGL
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$build = Join-Path $root 'build'
$stage = Join-Path $build 'portable-stage'
$generated = Join-Path $build 'entry'
$publish = Join-Path $root 'dist/FishListeningRoom'
$dist = Join-Path $build ('assembly-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $generated,$stage,$dist,(Split-Path -Parent $publish) | Out-Null

if (!$PythonPath) {
    $PythonPath = Join-Path $root '.venv/Scripts/python.exe'
    $hint = Join-Path $root '.runtime'
    if (!(Test-Path -LiteralPath $PythonPath) -and (Test-Path -LiteralPath $hint)) {
        $hintedPython = (Get-Content -LiteralPath $hint -Raw -Encoding utf8).Trim()
        $PythonPath = Join-Path (Split-Path -LiteralPath $hintedPython) 'python.exe'
    }
}
if (!(Test-Path -LiteralPath $PythonPath)) {
    throw 'Pass -PythonPath with an existing Python 3.11 interpreter containing requirements.txt and PyInstaller 6.'
}
& $PythonPath -c "import PyInstaller, PySide6.QtOpenGL, winsdk.windows.media.control, sys; assert sys.version_info[:2]==(3,11)"
if ($LASTEXITCODE -ne 0) { throw 'The build interpreter is missing a required component.' }
$site = (& $PythonPath -c "import sysconfig;print(sysconfig.get_path('purelib'))").Trim()
$pythonBase = (& $PythonPath -c 'import sys;print(sys.base_prefix)').Trim()

$wrapper = @'
# Created by build_windows.ps1. The normal entry is app.main.
import json
import hashlib
import os
from pathlib import Path
import sys
import time

MODEL_HASH = "4f26f5a910b25485a19eb29e03b9d943ee047a3fece34e2305c02f9003b70039"

def pixels(pixmap):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    image = pixmap.toImage().scaled(48,48,Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
    image = image.convertToFormat(QImage.Format_RGBA8888)
    return bytes(image.constBits())

def three_views(model):
    views = [pixels(model.frame(yaw)) for yaw in (0,90,180)]
    if any(len(view)!=48*48*4 or not 35<sum(a>48 for a in view[3::4])<48*48 for view in views):
        return False
    for i,a in enumerate(views):
        for b in views[i+1:]:
            if sum(abs(x-y)>16 for x,y in zip(a,b))<100:
                return False
    return True

def walking_views(model):
    # Verify that the loaded renderer changes the mesh or its bundled gait atlas.
    poses = []
    for phase in (0.0, 0.25, 0.5, 0.75):
        pixmap = model.frame(90, walk_phase=phase)
        if pixmap.isNull():
            return False
        image = pixmap.toImage()
        poses.append(hashlib.sha256(bytes(image.constBits())).digest())
    return len(set(poses)) == len(poses)

def fish_on_stage(surface):
    if surface.grab().isNull() or [actor["id"] for actor in surface.cast] != ["fish"]:
        return False
    shapes = surface._hit_shapes
    if len(shapes) != 1 or shapes[0][0] != 0 or shapes[0][3].isNull():
        return False
    return pixels(shapes[0][3]) == pixels(surface.model.frame(surface.display_yaw))

def check_listening(w, folder, app):
    import shutil
    from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent, QPixmap
    from postcards import CARD_KEY, read_card, write_card

    def wait(predicate, limit=5):
        deadline = time.monotonic()+limit
        while not predicate() and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.012)
        return bool(predicate())

    result = {}
    engine, room = w.engine, w.room
    old_path = engine.current_path
    sample = folder/"packaged-test.wav"
    shutil.copyfile(old_path,sample)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(sample))])
    enter = QDragEnterEvent(QPoint(7,7),Qt.CopyAction,mime,Qt.LeftButton,Qt.NoModifier)
    drop = QDropEvent(QPointF(7,7),Qt.CopyAction,mime,Qt.LeftButton,Qt.NoModifier)
    surface = room.queue.viewport()
    app.sendEvent(surface,enter)
    app.sendEvent(surface,drop)
    added = enter.isAccepted() and drop.isAccepted() and engine.track_paths[-1]==sample
    room.queue.setCurrentRow(room.queue.count()-1)
    w.queue_tools.up.click()
    moved = len(engine.track_paths)==3 and engine.track_paths[1]==sample
    w.queue_tools.remove.click()
    w.queue_tools.mode.setCurrentIndex(w.queue_tools.mode.findData("stop_after_track"))
    result["queue_drop_edit"] = (added and moved and len(engine.tracks)==2 and
        engine.current_path==old_path and engine.playing and engine.playback_mode=="stop_after_track")
    w.queue_tools.mode.setCurrentIndex(w.queue_tools.mode.findData("sequence"))

    reader = w.lyric_reader
    reader.open_button.click()
    populated = wait(lambda:reader.isVisible() and reader.model.rowCount()>3)
    target = reader.model.cues.times[2] if populated else -1
    reader.lines.clicked.emit(reader.model.index(2))
    result["lyrics_click_seek"] = (populated and wait(lambda:reader.model.active==2 and
        target<=engine.position_ms<target+1500 and engine.playing))
    reader.hide()

    w.performance.button.click()
    beats = w.stage.beats
    result["fish_song_dedication"] = bool(
        w.stage.performance == "dedication" and w.floating.beats == beats and
        [beat.speaker for beat in beats] == [0,0,0] and engine.title in beats[0].words and
        fish_on_stage(w.stage) and
        wait(lambda: w.stage.current_beat(time.monotonic()) == beats[1] and fish_on_stage(w.stage), 7))
    w.performance.button.click()

    w.float_btn.click()
    deck = w.desktop
    shown = wait(lambda:deck.panel.isVisible() and w.floating.isVisible())
    w.floating.set_view_yaw(90)
    result["desktop_model_view"] = (shown and w.stage.view_yaw==90 and fish_on_stage(w.floating))
    deck.next.click()
    playing = wait(lambda:engine.index==1 and engine.playing and engine.position_ms>180)
    deck.play.click()
    deck.seek.setValue(9000)
    positioned = wait(lambda:abs(engine.position_ms-9000)<180)
    old_count=len(w.keepsakes.moments)
    deck.mark.click()
    result["desktop_controls"] = (shown and fish_on_stage(w.floating) and playing and
        positioned and not engine.playing and len(w.keepsakes.moments)==old_count+1 and
        w.keepsakes.moments[-1].title==engine.title and w.keepsakes.moments[-1].yaw==90 and
        abs(w.keepsakes.moments[-1].position-9000)<180)
    w.restore_room()
    w.stage.set_view_yaw(180)
    result["room_model_view"] = (w.floating.view_yaw==180 and fish_on_stage(w.stage))

    room.scene.setCurrentIndex(room.scene.findData("room"))
    engine.seek(13100)
    positioned = wait(lambda:abs(engine.position_ms-13100)<100)
    w.card_button.click()
    w.stage.set_view_yaw(0)
    wait(lambda: w.stage.display_yaw==0)
    w.postcards.capture()
    front = pixels(QPixmap.fromImage(w.postcards.image.copy(100,110,900,430)))
    w.stage.set_view_yaw(180)
    wait(lambda: w.stage.display_yaw==180)
    w.postcards.capture()
    reverse = pixels(QPixmap.fromImage(w.postcards.image.copy(100,110,900,430)))
    result["postcard_model_view"] = sum(abs(a-b)>12 for a,b in zip(front,reverse))>50
    png=folder/"roundtrip.png"
    write_card(png,w.postcards.image)
    card,image=read_card(png)
    card_ok = (positioned and png.read_bytes()[:8]==b"\x89PNG\r\n\x1a\n"
        and card.scene=="room" and card.yaw==180 and abs(card.position-13100)<120 and card.title==engine.title
        and not image.isNull() and (image.width(), image.height())==(1100,766)
        and set(json.loads(image.text(CARD_KEY)))=={"scene","title","audio","position","yaw"}
        and str(engine.current_path) not in image.text(CARD_KEY))
    w.postcards.hide()
    engine.select(0)
    room.scene.setCurrentIndex(room.scene.findData("harbor"))
    w.stage.set_view_yaw(45)
    result["postcard_png_restore"] = bool(card_ok and w.postcards.load(png) and w.postcards.recall() and
        wait(lambda:engine.index==1 and card.position-150<=engine.position_ms<card.position+1800 and
             engine.playing and room.scene.currentData()=="room" and w.stage.view_yaw==180
             and w.floating.view_yaw==180) and fish_on_stage(w.stage))
    w.card_button.click()
    w.postcards.sample_button.click()
    sample = w.postcards.card
    w.postcards.recall_button.click()
    result["bundled_sample_postcard"] = bool(sample and sample.audio=="demo/0" and
        wait(lambda:engine.index==0 and engine.playing and 12310<=engine.position_ms<14310 and
             room.scene.currentData()=="harbor" and w.stage.view_yaw==30))
    from PySide6.QtTest import QTest
    from room_walk import marker_center
    w.explore_button.click()
    w.room.game_button.click()
    collected = []
    w.stage.room_note_collected.connect(collected.append)
    for number in (1, 2, 3):
        walk = w.stage.room_walk
        if not walk or walk.note is None:
            break
        point = marker_center(walk.note, w.stage._room_view()).toPoint()
        QTest.mouseClick(w.stage, Qt.LeftButton, pos=point)
        if not wait(lambda: walk.collected == number, 24):
            break
    result["room_walk_notes"] = bool(w.stage.room_game_complete and collected == [1, 2, 3]
                                     and w.room.game_button.text() == "再玩一次")
    w.room.melody_button.click()
    started = w.melody_timer.isActive() and w.melody == (1, 2, 3, 2, 3, 1)
    result["room_melody"] = bool(started and wait(lambda: not w.melody, 5)
                                  and w.room.melody_button.text() == "听小曲")
    result["walk_animation"] = walking_views(w.stage.model)
    w.explore_button.click()
    return result

def portable_check(destination):
    from tempfile import TemporaryDirectory
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from app import Window
    from appearance import style
    from upstream.system_media import WindowsSessions
    app = QApplication(["portable-check"])
    style(app)
    checks = {}
    with TemporaryDirectory() as directory:
        settings = QSettings(str(Path(directory)/"settings.ini"), QSettings.Format.IniFormat)
        w = Window(settings=settings)
        try:
            w.engine.output.setMuted(True)
            w.show()
            app.processEvents()
            checks["main_window"] = w.isVisible() and w.windowTitle()=="大肥鱼同听室 · 建模版"
            w.nav[1].click()
            works = ("fish","harness","live","interior","daily","studio","costumes","mobile")
            shown = []
            for index, record in enumerate(w.catalog):
                w.library.list.setCurrentRow(index)
                if w.library.name.text()==record["name"] and not w.library.original.isNull():
                    shown.append(record["id"])
            checks["fish_catalog"] = tuple(shown)==works and w.library.list.count()==len(works)
            w.nav[0].click()
            checks["audio_assets"] = len(w.engine.tracks)>=2 and Path(w.engine.current_path).is_file()
            model_path = Path(sys._MEIPASS)/"model"/"dafeiyu-002.glb"
            checks["original_glb"] = hashlib.sha256(model_path.read_bytes()).hexdigest() == MODEL_HASH
            checks["three_model_views"] = three_views(w.stage.model)
            checks["software_fallback"] = w.stage.model.backend == "fallback"
            checks["fish_solo_stage"] = fish_on_stage(w.stage)
            w.engine.toggle()
            deadline = time.monotonic()+6
            while time.monotonic() < deadline:
                app.processEvents()
                if w.engine.playing and w.engine.position_ms>240 and w.engine.energy>.012:
                    break
                time.sleep(.012)
            checks["qt_pcm_playback"] = w.engine.playing and w.engine.position_ms>240 and w.engine.energy>.012
            w.room.scene.setCurrentIndex(1)
            checks["room_scene"] = w.room.scene.currentData() == "room" and w.stage.scene == "room"
            w.stage.set_view_yaw(60)
            w.engine.seek(12500)
            app.processEvents()
            w.room.save_moment.click()
            w.room.next.click()
            w.stage.set_view_yaw(0)
            w.room.scene.setCurrentIndex(0)
            w.room.recall.click()
            deadline = time.monotonic()+5
            while time.monotonic()<deadline:
                app.processEvents()
                if w.engine.index==0 and 12000<=w.engine.position_ms<16000:
                    break
                time.sleep(.02)
            checks["bookmark_restores_session"] = (w.room.moments.count()==1 and w.engine.index==0 and
                12000<=w.engine.position_ms<16000 and fish_on_stage(w.stage) and
                w.room.scene.currentData()=="room" and w.stage.view_yaw==60 and w.engine.playing)
            checks.update(check_listening(w,Path(directory),app))
            # The probe asks for a nonexistent, private fixture ID so it can never read any other player's metadata.
            service = WindowsSessions(only_source="ListeningRoom.Package.NoSource")
            try:
                checks["windows_media"] = service.snapshot() == {}
            finally:
                service.close()
        finally:
            w.close()
            app.processEvents()
    Path(destination).write_text(json.dumps(checks,indent=2),encoding="utf-8")
    return 0 if all(checks.values()) else 1

def check_own_session(tag, destination):
    import re
    if not re.fullmatch(r"[a-f0-9]{12}",tag):
        return 2
    from PySide6.QtCore import QCoreApplication
    from music import MusicEngine
    from upstream.system_media import WindowsSessions
    app = QCoreApplication(["portable-system-check"])
    engine = MusicEngine(backend_factory=lambda: WindowsSessions(only_source="ListeningRoom.Fixture."+tag))
    try:
        engine.output.setMuted(True)
        engine.set_mode("system")
        deadline = time.monotonic()+10
        while time.monotonic() < deadline:
            app.processEvents()
            passed = (engine.system_available and engine.title == "试听回环-"+tag and engine.playing and
                      engine.timeline_known and engine.duration_ms == 51000 and engine.position_ms >= 1900)
            if passed:
                Path(destination).write_text('{"owned_session":true}',encoding="utf-8")
                return 0
            time.sleep(.012)
        return 1
    finally:
        engine.close()

def opengl_check(destination):
    from PySide6.QtWidgets import QApplication
    from stage import Stage
    from paths import ROOT
    app = QApplication(["opengl-check"])
    surface = Stage(ROOT)
    try:
        checks = {"three_angles":three_views(surface.model), "walk_animation":walking_views(surface.model),
                  "native_opengl":surface.model.backend=="opengl"}
        Path(destination).write_text(json.dumps(checks,indent=2),encoding="utf-8")
        return 0 if all(checks.values()) else 1
    finally:
        surface.close()
        surface.model.close()
        app.processEvents()

if __name__ == "__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--portable-check":
        # Keep the reproducible developer check off the user's desktop.
        os.environ["QT_QPA_PLATFORM"]="offscreen"
        os.environ["DAFEIYU_MODEL_BACKEND"]="fallback"
        try:
            exit_code = portable_check(sys.argv[2])
        except Exception as exc:
            import traceback
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            Path(sys.argv[2]).write_text(json.dumps({"diagnostic_error":type(exc).__name__,
                "source":Path(frame.filename).name,"line":frame.lineno}),encoding="utf-8")
            exit_code = 1
        sys.exit(exit_code)
    if len(sys.argv)==3 and sys.argv[1]=="--portable-opengl-check":
        # A native off-screen GL surface exercises the Windows driver without opening a window.
        os.environ["QT_QPA_PLATFORM"]="windows"
        os.environ.pop("DAFEIYU_MODEL_BACKEND",None)
        sys.exit(opengl_check(sys.argv[2]))
    if len(sys.argv)==4 and sys.argv[1]=="--portable-system-check":
        sys.exit(check_own_session(sys.argv[2],sys.argv[3]))
    from app import main
    sys.exit(main())
'@
$entry = Join-Path $generated 'launcher.py'
function Write-IfChanged([string]$File, [string]$Body) {
    if (!(Test-Path -LiteralPath $File) -or [IO.File]::ReadAllText($File) -cne $Body) {
        [IO.File]::WriteAllText($File,$Body,[Text.UTF8Encoding]::new($false))
    }
}
Write-IfChanged $entry $wrapper

$assetRoot = Join-Path $root 'assets'
$assetNames = @('room.jpg','room-plan.jpg','listening-room-preview.png','room-walk-preview.png')
$licenseNames = @('DeskPet-GPL-3.0.txt')
$expectedAssets = @($assetNames) + @($licenseNames | ForEach-Object { "licenses/$_" })
$actualAssets = @(Get-ChildItem -LiteralPath $assetRoot -File -Recurse -Force | ForEach-Object {
    $_.FullName.Substring($assetRoot.Length+1).Replace('\','/')
})
if (Compare-Object $expectedAssets $actualAssets) {
    throw 'The assets folder differs from the listening-room release manifest.'
}
$modelRoot = Join-Path $root 'model'
$glb = Join-Path $modelRoot 'dafeiyu-002.glb'
$glbHash = '4f26f5a910b25485a19eb29e03b9d943ee047a3fece34e2305c02f9003b70039'
if ((Get-FileHash -LiteralPath $glb -Algorithm SHA256).Hash -ne $glbHash) {
    throw 'The bundled GLB differs from the public 002 model.'
}
$fallbackRoot = Join-Path $modelRoot 'fallback'
$fallbackFrames = @(Get-ChildItem -LiteralPath $fallbackRoot -File | Select-Object -ExpandProperty Name)
$expectedFrames = @(0..23 | ForEach-Object { ('{0:000}.png' -f ($_ * 15)) })
if (Compare-Object $expectedFrames $fallbackFrames) { throw 'The 24 software fallback views are incomplete.' }
$walkRoot = Join-Path $modelRoot 'walk'
$gaitNames = @('weights.z') + @(foreach ($index in 0..23) {
    '{0:000}-mask.png' -f ($index * 15)
    foreach ($strength in 50,100) { '{0:000}-{1:000}.webp' -f ($index * 15), $strength }
})
$gaitFiles = @(Get-ChildItem -LiteralPath $walkRoot -File | Select-Object -ExpandProperty Name)
if (Compare-Object $gaitNames $gaitFiles) { throw 'The walk mesh weights and fallback atlases must be present.' }
if (!(Test-Path -LiteralPath (Join-Path $modelRoot '来源.md') -PathType Leaf)) { throw 'Missing model provenance.' }
$arguments = @('-m','PyInstaller','--noconfirm','--onedir','--windowed','--noupx',
    '--name','FishListeningRoom','--workpath',(Join-Path $build 'cache'),
    '--distpath',$stage,'--specpath',$generated,'--paths',$root,
    '--hidden-import','winsdk.windows.media.control','--hidden-import','winsdk._winrt',
    '--hidden-import','PySide6.QtOpenGL',
    '--add-data',((Join-Path $root 'catalog.json') + ';.'),
    '--add-data',((Join-Path $root '大肥鱼的海湾明信片.png') + ';.'),
    '--add-data',($glb + ';model'),
    '--add-data',((Join-Path $fallbackRoot '*.png') + ';model/fallback'),
    '--add-data',($walkRoot + ';model/walk'),
    '--add-data',((Join-Path $root 'assets') + ';assets'),
    '--add-data',((Join-Path $root 'audio/*.wav') + ';audio'),
    '--add-data',((Join-Path $root 'audio/*.lrc') + ';audio'),
    '--exclude-module','PySide6.QtQml','--exclude-module','PySide6.QtQuick',
    '--exclude-module','tkinter','--exclude-module','numpy',$entry)
& $PythonPath @arguments
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

$bundle = Join-Path $stage 'FishListeningRoom'
if (!(Test-Path -LiteralPath (Join-Path $bundle 'FishListeningRoom.exe'))) { throw 'Missing packaged executable.' }
foreach ($item in (Get-ChildItem -LiteralPath $bundle -Force)) {
    Copy-Item -LiteralPath $item.FullName -Destination $dist -Recurse -Force
}
$source = Join-Path $dist 'Source'
$licenses = Join-Path $dist 'licenses'
New-Item -Force -ItemType Directory -Path $source,$licenses | Out-Null
$documents = @('LICENSE','README.md','开发说明.md','角色素材来源.md','音乐来源.md','大肥鱼的海湾明信片.png')
foreach ($name in $documents) {
    $file = Join-Path $root $name
    Copy-Item -LiteralPath $file -Destination $dist -Force
    Copy-Item -LiteralPath $file -Destination $source -Force
}
$modelNotes = Join-Path $dist 'model'
New-Item -ItemType Directory -Force -Path $modelNotes | Out-Null
Copy-Item -LiteralPath (Join-Path $modelRoot '来源.md') -Destination $modelNotes -Force
$readmeAssets = Join-Path $dist 'assets'
New-Item -ItemType Directory -Path $readmeAssets -Force | Out-Null
foreach ($previewName in @('listening-room-preview.png','room-walk-preview.png')) {
    Copy-Item -LiteralPath (Join-Path $assetRoot $previewName) -Destination $readmeAssets -Force
}
$artLicenses = Join-Path $readmeAssets 'licenses'
New-Item -ItemType Directory -Force -Path $artLicenses | Out-Null
Get-ChildItem -LiteralPath (Join-Path $root 'assets/licenses') -File |
    ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $artLicenses -Force }
$production = @(Get-ChildItem -LiteralPath $root -File -Filter '*.py' | Select-Object -ExpandProperty Name)
$production += @('catalog.json','requirements.txt','launch.ps1','启动同听室.cmd','build_windows.ps1')
foreach ($name in $production) {
    Copy-Item -LiteralPath (Join-Path $root $name) -Destination $source -Force
}
foreach ($sub in @('audio','upstream','assets','model')) {
    $srcDir = Join-Path $root $sub
    $outDir = Join-Path $source $sub
    foreach ($file in (Get-ChildItem -LiteralPath $srcDir -File -Recurse)) {
        if ($file.Extension -eq '.pyc' -or $file.FullName -match '[\\/]__pycache__[\\/]') { continue }
        $relative = $file.FullName.Substring($srcDir.Length+1)
        $out = Join-Path $outDir $relative
        New-Item -ItemType Directory -Path (Split-Path -LiteralPath $out) -Force | Out-Null
        Copy-Item -LiteralPath $file.FullName -Destination $out -Force
    }
}
foreach ($name in @('pyside6','pyside6_essentials','pyside6_addons','shiboken6','winsdk','pyinstaller')) {
    $meta = Get-ChildItem -Path (Join-Path $site ($name+'-*.dist-info')) -Directory | Select-Object -First 1
    if (!$meta) { continue }
    $outDir = Join-Path $licenses $name
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    $files = Get-ChildItem -LiteralPath $meta.FullName | Where-Object { $_.Name -match '^(METADATA|LICENSE.*|COPYING.*)$' }
    foreach ($file in $files) { Copy-Item -LiteralPath $file.FullName -Destination $outDir -Force -Recurse }
}
foreach ($name in @('LICENSE.txt','LICENSE')) {
    $file = Join-Path $pythonBase $name
    if (Test-Path -LiteralPath $file) { Copy-Item -LiteralPath $file -Destination (Join-Path $licenses 'Python-LICENSE.txt') -Force; break }
}
if (Test-Path -LiteralPath (Join-Path $root 'upstream/licenses')) {
    Get-ChildItem -LiteralPath (Join-Path $root 'upstream/licenses') -File |
        ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $licenses -Force }
}
$privateFiles = Get-ChildItem -LiteralPath $dist -File -Recurse -Force |
    Where-Object { $_.Name -in @('local-entries.json','.runtime') }
if ($privateFiles) { throw 'Machine-specific files must not be published.' }

# Validate the assembled folder before replacing the previous generated release.
$check = Join-Path $build ('portable-check-'+[Guid]::NewGuid().ToString('N')+'.json')
$exe = Join-Path $dist 'FishListeningRoom.exe'
$probe = Start-Process -FilePath $exe -ArgumentList ('--portable-check "'+$check+'"') -WindowStyle Hidden -PassThru
if (!$probe.WaitForExit(120000)) {
    $probe.Kill()
    throw 'The packaged GUI self-check timed out.'
}
if ($probe.ExitCode -ne 0 -or !(Test-Path -LiteralPath $check)) {
    throw "The packaged GUI self-check failed. Report: $check"
}
if ($VerifyOpenGL) {
    $graphicsReport = Join-Path $build ('opengl-check-'+[Guid]::NewGuid().ToString('N')+'.json')
    $graphicsProbe = Start-Process -FilePath $exe -ArgumentList ('--portable-opengl-check "'+$graphicsReport+'"') -WindowStyle Hidden -PassThru
    if (!$graphicsProbe.WaitForExit(60000)) {
        $graphicsProbe.Kill()
        throw 'The packaged native OpenGL check timed out.'
    }
    if ($graphicsProbe.ExitCode -ne 0 -or !(Test-Path -LiteralPath $graphicsReport)) {
        throw "The packaged native OpenGL check failed. Report: $graphicsReport"
    }
}

$expectedPublish = [IO.Path]::GetFullPath((Join-Path $root 'dist/FishListeningRoom'))
$expectedBuild = [IO.Path]::GetFullPath($build).TrimEnd('\') + '\'
$assembly = (Resolve-Path -LiteralPath $dist).ProviderPath
if (!$assembly.StartsWith($expectedBuild, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Unexpected assembly location.'
}
$existing = $null
if (Test-Path -LiteralPath $publish) {
    $previous = Get-Item -LiteralPath $publish -Force
    if (!$previous.PSIsContainer -or $previous.FullName -ne $expectedPublish -or
        ($previous.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Unexpected publish location.' }
    $existing = Join-Path $build ('previous-release-' + [Guid]::NewGuid().ToString('N'))
    Move-Item -LiteralPath $previous.FullName -Destination $existing
}
try {
    Move-Item -LiteralPath $assembly -Destination $expectedPublish
} catch {
    if ($existing -and !(Test-Path -LiteralPath $expectedPublish)) {
        Move-Item -LiteralPath $existing -Destination $expectedPublish
    }
    throw
}
Write-Host "Built $publish"
