"""UI translations.

Strings are kept in Python (no .ts/.qm build step). A :class:`DictTranslator`
answers ``tr()`` lookups for every context; Qt's own dialogs (file picker,
color picker, standard buttons) use the ``qtbase`` catalog shipped with Qt.

Choose the language with ``PIXELART_LANG`` (``ja`` / ``en``); otherwise the
system locale decides.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtWidgets import QApplication

JA: dict[str, str] = {
    # Menus
    "File": "ファイル",
    "Open GIF...": "GIF を開く...",
    "Convert": "変換",
    "Cancel conversion": "変換を中止",
    "Quit": "終了",
    "Help": "ヘルプ",
    "Third-party licenses": "サードパーティーライセンス",
    "License files are not available in this installation.": (
        "このインストールにはライセンスファイルが含まれていません。"
    ),
    "License files are located at:\n{0}\n\nOpen NOTICE.txt in that folder to read the notices.": (
        "ライセンスファイルの場所:\n{0}\n\nこのフォルダの NOTICE.txt を開いてお読みください。"
    ),
    # Input and preview
    "Select GIF...": "GIF を選択...",
    "Open a GIF (you can also drop one here)": "GIF を開きます（ウィンドウへのドロップでも開けます）",
    "No file selected": "ファイルが選択されていません",
    "Drop a GIF here\nor click to choose one": "ここに GIF をドロップ\nまたはクリックして選択",
    "Select GIF": "GIF を選択",
    "GIF images (*.gif)": "GIF 画像 (*.gif)",
    "Play / pause the animation": "アニメーションを再生 / 一時停止",
    "Step through the frames (also sets the JPEG / PNG single frame)": (
        "フレームを切り替えます（JPEG / PNG の単一フレーム番号にも反映）"
    ),
    "Frame {0} / {1}": "フレーム {0} / {1}",
    "Source: {0} × {1} px · 1 frame": "元画像: {0} × {1} px · 1 フレーム",
    "Source: {0} × {1} px · {2} frames": "元画像: {0} × {1} px · {2} フレーム",
    " · {0:.2f} s": " · {0:.2f} 秒",
    "Preview could not be loaded. You can still convert this file.": (
        "プレビューを読み込めませんでした。変換は試せます。"
    ),
    # Guides
    "Guides": "ガイド",
    "Guides ({0} shown)": "ガイド（{0} 件表示中）",
    "Overlay size or aspect-ratio frames on the preview": (
        "サイズや縦横比の枠をプレビューに重ねて表示します"
    ),
    "Red": "赤",
    "Blue": "青",
    "Green": "緑",
    "Show or hide this guide": "このガイドの表示 / 非表示",
    "WxH or W:H (e.g. 320x240, 16:9)": "幅x高さ または 幅:高さ（例: 320x240, 16:9）",
    "Fit": "内接",
    "On: largest rectangle of this shape inside the image (solid line). Off: the exact WxH size, which may run past the image (dashed line). Ratios are always fitted.": (
        "オン: 画像に収まる最大の枠（実線）。オフ: 指定どおりの幅x高さ。"
        "画像からはみ出すことがあります（破線）。比率指定は常にオンです。"
    ),
    "Preview": "確認",
    "Darken everything outside this guide to see how that size looks": (
        "ガイドの外側を暗くして、そのサイズでの見え方を確認します"
    ),
    "Enter WxH (e.g. 320x240) or W:H (e.g. 16:9)": (
        "幅x高さ（例: 320x240）または 幅:高さ（例: 16:9）で入力してください"
    ),
    # Output options
    "Output options": "出力オプション",
    "Format": "形式",
    "MP4": "MP4",
    "JPEG": "JPEG",
    "PNG": "PNG",
    "GIF": "GIF",
    "MP4 playback": "MP4 の再生",
    "Loop count": "ループ回数",
    "Duration (seconds)": "長さ（秒）",
    "One loop is {0:.2f} s, so the video is {1:.2f} s long.": (
        "1 ループは {0:.2f} 秒なので、動画の長さは {1:.2f} 秒です。"
    ),
    "One loop is {0:.2f} s; the GIF repeats {1:.1f} times.": (
        "1 ループは {0:.2f} 秒。GIF を {1:.1f} 回繰り返します。"
    ),
    "JPEG / PNG frames": "JPEG / PNG のフレーム",
    "Single frame": "1 フレーム",
    "List or range": "指定（リスト / 範囲）",
    "All frames": "すべてのフレーム",
    " / {0}": " / {0}",
    "Frames are numbered from 0. Use the slider under the preview to find one.": (
        "フレーム番号は 0 から始まります。プレビュー下のスライダーで確認できます。"
    ),
    "Use numbers and ranges, e.g. 0,2,4-6": "番号と範囲で入力してください（例: 0,2,4-6）",
    "This GIF has frames 0 to {0}.": "この GIF のフレームは 0〜{0} です。",
    "Multiple frames are saved as a numbered sequence (e.g. {0}_000.{1}, {0}_001.{1}, ...), not a single file.": (
        "複数フレームは 1 つのファイルではなく連番で保存されます"
        "（例: {0}_000.{1}, {0}_001.{1}, ...）。"
    ),
    # Size
    "Size": "サイズ",
    "original": "元のサイズ",
    "Width": "幅",
    "Height": "高さ",
    "Keep aspect ratio": "縦横比を固定",
    "Change Height together with Width (and the other way around)": (
        "幅を変えると高さも連動します（逆も同様）"
    ),
    "Zoom": "倍率",
    "Make every pixel {0}×{0} pixels (sharp edges)": "1 ピクセルを {0}×{0} ピクセルにします（くっきり）",
    "Original size: pixels are copied 1:1.": "元のサイズ: ピクセルは 1:1 のままです。",
    "Each pixel becomes {0}×{0} pixels, so edges stay sharp.": (
        "1 ピクセルが {0}×{0} ピクセルになり、輪郭はくっきり保たれます。"
    ),
    "Each pixel becomes {0}×{1} pixels: sharp, but stretched.": (
        "1 ピクセルが {0}×{1} ピクセルになります。くっきりしますが縦横に引き伸ばされます。"
    ),
    "Smaller than the original (×{0:.2f} × {1:.2f}): some pixels will be dropped.": (
        "元より小さくなります（×{0:.2f} × {1:.2f}）。一部のピクセルが失われます。"
    ),
    "×{0:.2f} × {1:.2f} is not a whole number, so some pixels will be wider than others. Use a ×N button for sharp pixels.": (
        "×{0:.2f} × {1:.2f} は整数倍ではないため、ピクセルの太さが不揃いになります。"
        "くっきり拡大するには ×N ボタンを使ってください。"
    ),
    "Placement": "配置",
    "Fit: scale to fit, fill the gaps": "フィット: 全体が収まるよう拡大し、余白を埋める",
    "Fill: scale to cover, crop the edges": "フィル: 枠を覆うよう拡大し、はみ出しを切り取る",
    "Original pixels: no scaling, add a border": "等倍: 拡大せず、周囲に余白を足す",
    "Scale to fit inside Width x Height; fill the rest with the pad color.": (
        "幅 x 高さに収まるよう拡大し、残りを余白色で埋めます。"
    ),
    "Scale to cover Width x Height; crop what sticks out.": (
        "幅 x 高さを覆うよう拡大し、はみ出した部分を切り取ります。"
    ),
    "Keep the original pixel size. Add a pad-color border up to Width x Height (center-crop where it is smaller).": (
        "元のピクセルサイズのまま、幅 x 高さまで余白色の枠を足します"
        "（小さい場合は中央を切り抜きます）。"
    ),
    "Pad color": "余白色",
    "Choose the pad color": "余白色を選ぶ",
    "Pick from image": "画像から取得",
    "Click a pixel in the preview to use its color (Esc cancels)": (
        "プレビューのピクセルをクリックしてその色を使います（Esc で取り消し）"
    ),
    "Not used: Fill covers the whole frame.": "使われません: フィルは枠全体を覆います。",
    "Not used until an output size is set.": "出力サイズを指定するまで使われません。",
    "Strip metadata": "メタデータを削除",
    # Actions and status
    "Output": "出力先",
    "Default from input name": "入力ファイル名から自動で決定",
    "Browse...": "参照...",
    "Output file": "出力ファイル",
    "MP4 video (*.mp4)": "MP4 動画 (*.mp4)",
    "JPEG images (*.jpg *.jpeg)": "JPEG 画像 (*.jpg *.jpeg)",
    "PNG images (*.png)": "PNG 画像 (*.png)",
    "Convert ({0})": "変換（{0}）",
    "Cancel": "中止",
    "Stop the conversion (Esc)": "変換を中止します（Esc）",
    "Converting…": "変換中…",
    "{0:.2f}s": "{0:.2f} 秒",
    "{0:.2f}s / {1:.2f}s ({2:.0f}%)": "{0:.2f} 秒 / {1:.2f} 秒（{2:.0f}%）",
    "Done": "完了",
    "Saved {0}": "保存しました: {0}",
    "Saved {0}_000{1}, ... in {2}": "{2} に {0}_000{1} ほかを保存しました",
    "Open": "開く",
    "Show in Finder": "Finder で表示",
    "Show in Explorer": "エクスプローラーで表示",
    "Open folder": "フォルダを開く",
    "Replace existing files?": "既存のファイルを置き換えますか？",
    "Replace": "置き換える",
    "“{0}” already exists. Replace it?": "「{0}」はすでに存在します。置き換えますか？",
    "{0} files named like “{1}” already exist in this folder and may be replaced. Continue?": (
        "このフォルダには「{1}」のような名前のファイルが {0} 個あり、"
        "置き換えられる可能性があります。続けますか？"
    ),
    "Conversion failed": "変換に失敗しました",
    "Check the frame list: use numbers and ranges such as 0,2,4-6.": (
        "フレーム指定を確認してください。0,2,4-6 のように番号と範囲で入力します。"
    ),
    "The output name must end in {0} for {1} output.": "{1} で出力するには、ファイル名の末尾を {0} にしてください。",
    "The output file cannot replace the input GIF.": "入力 GIF と同じファイルには出力できません。",
    # Classified errors (pixelart_converter.errors)
    "The input GIF could not be opened. Check that the file exists and is a valid GIF.": (
        "入力 GIF を開けませんでした。ファイルが存在し、正しい GIF か確認してください。"
    ),
    "No compatible H.264 encoder is available on this system. MP4 output requires a hardware encoder; this app does not fall back to GPL FFmpeg builds.": (
        "このシステムで使える H.264 エンコーダーがありません。MP4 出力には"
        "ハードウェアエンコーダーが必要です。このアプリは GPL 版 FFmpeg には切り替えません。"
    ),
    "The output path is invalid or cannot be written. Choose a different file or folder.": (
        "出力先が不正か、書き込めません。別のファイルまたはフォルダを選んでください。"
    ),
    "Not enough disk space to write the output file. Free space and try again.": (
        "ディスクの空き容量が足りません。空きを増やしてからもう一度お試しください。"
    ),
    "Conversion was cancelled.": "変換を中止しました。",
    "Conversion failed for an unexpected reason. See the log for details.": (
        "予期しない理由で変換に失敗しました。詳細はログを確認してください。"
    ),
}

CATALOGS: dict[str, dict[str, str]] = {"ja": JA}


class DictTranslator(QTranslator):
    """Looks up source text in a dict, whatever the ``tr()`` context."""

    def __init__(self, catalog: dict[str, str], parent=None) -> None:
        super().__init__(parent)
        self._catalog = catalog

    def translate(self, context, source_text, disambiguation=None, n=-1):  # noqa: N802
        return self._catalog.get(source_text, "")

    def isEmpty(self) -> bool:  # noqa: N802 - Qt override
        return not self._catalog


def preferred_language() -> str:
    """``ja`` or ``en``, from ``PIXELART_LANG`` or the system locale."""
    forced = os.environ.get("PIXELART_LANG", "").strip().lower()
    if forced:
        return forced.split("_")[0]
    for name in QLocale.system().uiLanguages():
        lang = name.split("-")[0].split("_")[0].lower()
        if lang in CATALOGS or lang == "en":
            return lang
    return "en"


def install_translators(app: QApplication, language: str | None = None) -> list[QTranslator]:
    """Install the app catalog plus Qt's own, and return them (keep them alive)."""
    language = language or preferred_language()
    catalog = CATALOGS.get(language)
    if catalog is None:
        return []
    installed: list[QTranslator] = []
    qt = QTranslator(app)
    if qt.load(f"qtbase_{language}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(qt)
        installed.append(qt)
    own = DictTranslator(catalog, app)
    app.installTranslator(own)
    installed.append(own)
    return installed
