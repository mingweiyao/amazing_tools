#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import re
import sys
import shutil
import tempfile
import threading
import traceback
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt
from mdit_py_plugins.footnote import footnote_plugin
from mdit_py_plugins.tasklists import tasklists_plugin

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except Exception:
    HAS_DND = False


APP_TITLE = "Markdown 转 PDF 工具（浏览器内核版）"


DEFAULT_CSS = r"""
@page {
    size: A4;
    margin: 20mm 16mm 20mm 16mm;
}

html, body {
    padding: 0;
    margin: 0;
}

body {
    font-family: "Microsoft YaHei", "PingFang SC", "SimHei", Arial, sans-serif;
    font-size: 12pt;
    line-height: 1.75;
    color: #222;
    word-break: break-word;
    background: #fff;
}

.container {
    width: 100%;
}

h1, h2, h3, h4, h5, h6 {
    color: #111;
    margin-top: 1.2em;
    margin-bottom: 0.5em;
    line-height: 1.35;
    page-break-after: avoid;
}

h1 {
    font-size: 24pt;
    border-bottom: 2px solid #ddd;
    padding-bottom: 0.2em;
}

h2 {
    font-size: 18pt;
    border-bottom: 1px solid #eee;
    padding-bottom: 0.15em;
}

h3 {
    font-size: 15pt;
}

p {
    margin: 0.6em 0;
}

code {
    font-family: "Consolas", "Courier New", monospace;
    font-size: 10.5pt;
    background: #f5f5f5;
    padding: 0.12em 0.3em;
    border-radius: 4px;
}

pre {
    background: #f7f7f7;
    padding: 0.9em;
    border: 1px solid #e6e6e6;
    border-radius: 6px;
    overflow-x: auto;
    white-space: pre-wrap;
    word-wrap: break-word;
    page-break-inside: avoid;
}

pre code {
    background: transparent;
    padding: 0;
}

blockquote {
    margin: 0.8em 0;
    padding: 0.6em 1em;
    border-left: 4px solid #bbb;
    background: #fafafa;
    color: #444;
}

table {
    width: 100%;
    border-collapse: collapse;
    margin: 1em 0;
    font-size: 10.8pt;
    page-break-inside: auto;
}

th, td {
    border: 1px solid #dcdcdc;
    padding: 8px 10px;
    text-align: left;
    vertical-align: top;
}

th {
    background: #f3f3f3;
}

tr {
    page-break-inside: avoid;
    page-break-after: auto;
}

ul, ol {
    margin: 0.5em 0 0.8em 1.4em;
}

img {
    max-width: 100%;
    height: auto;
    display: block;
    margin: 0.8em auto;
    page-break-inside: avoid;
}

hr {
    border: none;
    border-top: 1px solid #ddd;
    margin: 1.2em 0;
}

a {
    color: #1a73e8;
    text-decoration: none;
}

.file-title {
    margin-top: 0;
    color: #111;
    font-size: 20pt;
    border-bottom: 1px solid #ddd;
    padding-bottom: 0.2em;
}

.file-meta {
    color: #666;
    font-size: 10pt;
    margin-bottom: 1em;
}

.page-break {
    page-break-before: always;
}

.cover {
    page-break-after: always;
}

.cover h1 {
    border: none;
    text-align: center;
    margin-top: 120px;
    font-size: 28pt;
}

.cover p {
    text-align: center;
    color: #666;
    font-size: 12pt;
}
"""


def natural_key(path_obj: Path):
    parts = re.split(r"(\d+)", str(path_obj).lower())
    return [int(p) if p.isdigit() else p for p in parts]


def normalize_dropped_path(raw_data: str) -> str:
    raw_data = raw_data.strip()
    if raw_data.startswith("{") and raw_data.endswith("}"):
        raw_data = raw_data[1:-1]
    return raw_data


def is_web_url(s: str) -> bool:
    parsed = urlparse(s)
    return parsed.scheme in ("http", "https", "file", "data")


def build_markdown_parser() -> MarkdownIt:
    return (
        MarkdownIt("commonmark", {"html": True, "linkify": True, "typographer": True})
        .enable("table")
        .enable("strikethrough")
        .use(footnote_plugin)
        .use(tasklists_plugin)
    )


def fix_resource_paths(html: str, md_path: Path) -> str:
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup.find_all(["img", "a"]):
        attr = "src" if tag.name == "img" else "href"
        value = tag.get(attr)
        if not value:
            continue

        value = value.strip()
        if is_web_url(value) or value.startswith("#"):
            continue

        abs_path = (md_path.parent / value).resolve()
        if abs_path.exists():
            tag[attr] = abs_path.as_uri()

    return str(soup)


def markdown_to_html_block(md_text: str, md_path: Path, show_title: bool = True) -> str:
    md = build_markdown_parser()
    html_body = md.render(md_text)
    html_body = fix_resource_paths(html_body, md_path)

    title_html = ""
    if show_title:
        title_html = (
            f'<h1 class="file-title">{escape_html(md_path.stem)}</h1>'
            f'<div class="file-meta">来源文件：{escape_html(str(md_path))}</div>'
        )

    return f"""
    <section class="markdown-section">
        {title_html}
        {html_body}
    </section>
    """


def escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def build_full_html_from_single(md_path: Path) -> str:
    text = safe_read_markdown(md_path)
    body = markdown_to_html_block(text, md_path, show_title=False)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{escape_html(md_path.stem)}</title>
<style>{DEFAULT_CSS}</style>
</head>
<body>
<div class="container">
{body}
</div>
</body>
</html>
"""


def collect_md_files(folder: Path, recursive: bool = True):
    if recursive:
        files = [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() == ".md"]
    else:
        files = [p for p in folder.glob("*.md") if p.is_file()]

    filtered = []
    for p in files:
        name = p.name

        # 跳过隐藏文件、macOS 资源分叉文件、临时文件
        if name.startswith("._"):
            continue
        if name.startswith("."):
            continue
        if name.startswith("~$"):
            continue

        filtered.append(p)

    return sorted(filtered, key=natural_key)


def read_text_auto(path: Path) -> str:
    encodings = [
        "utf-8",
        "utf-8-sig",
        "gb18030",
        "gbk",
        "gb2312",
        "big5",
        "latin-1",
    ]

    last_error = None
    for enc in encodings:
        try:
            return path.read_text(encoding=enc)
        except Exception as e:
            last_error = e

    raise RuntimeError(f"无法识别文件编码：{path}\n最后错误：{last_error}")


def safe_read_markdown(path: Path) -> str:
    text = read_text_auto(path)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def build_full_html_from_folder(folder: Path, recursive: bool = True, add_cover: bool = True):
    md_files = collect_md_files(folder, recursive=recursive)
    if not md_files:
        raise ValueError("该文件夹下未找到任何 Markdown 文件。")

    sections = []

    if add_cover:
        sections.append(f"""
        <section class="cover">
            <h1>{escape_html(folder.name)}</h1>
            <p>Markdown 合并导出 PDF</p>
            <p>共 {len(md_files)} 个文件</p>
        </section>
        """)

    for idx, md_file in enumerate(md_files):
        text = safe_read_markdown(md_file)
        section_html = markdown_to_html_block(text, md_file, show_title=True)

        if idx > 0:
            sections.append('<div class="page-break"></div>')
        sections.append(section_html)

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{escape_html(folder.name)}</title>
<style>{DEFAULT_CSS}</style>
</head>
<body>
<div class="container">
{''.join(sections)}
</div>
</body>
</html>
"""
    return html, md_files


def find_browser_executable():
    candidates = []

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    program_files = os.environ.get("PROGRAMFILES", "")
    program_files_x86 = os.environ.get("PROGRAMFILES(X86)", "")

    candidates.extend([
        shutil.which("msedge"),
        shutil.which("chrome"),
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        Path(program_files) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(program_files_x86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(local_app_data) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(program_files) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(program_files_x86) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ])

    for item in candidates:
        if not item:
            continue
        p = Path(item)
        if p.exists():
            return str(p)

    return None


def print_html_to_pdf_via_browser(html_file: Path, output_pdf: Path):
    import time
    import tempfile

    browser = find_browser_executable()
    if not browser:
        raise RuntimeError(
            "未找到可用的 Edge 或 Chrome 浏览器。\n"
            "请先安装 Microsoft Edge 或 Google Chrome。"
        )

    html_uri = html_file.resolve().as_uri()
    output_pdf = output_pdf.resolve()

    temp_dir = html_file.parent
    temp_pdf = temp_dir / "output_temp.pdf"

    if temp_pdf.exists():
        try:
            temp_pdf.unlink()
        except Exception:
            pass

    # 额外给浏览器一个独立 profile，避免被本机默认 profile 干扰
    profile_dir = Path(tempfile.mkdtemp(prefix="md2pdf_profile_"))

    def try_run(cmd):
        if temp_pdf.exists():
            try:
                temp_pdf.unlink()
            except Exception:
                pass

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=180
        )

        # 等待浏览器真正落盘
        for _ in range(30):
            if temp_pdf.exists() and temp_pdf.stat().st_size > 0:
                return True, result
            time.sleep(0.3)

        return False, result

    strategies = [
        [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--allow-file-access-from-files",
            "--no-first-run",
            "--no-default-browser-check",
            f"--user-data-dir={str(profile_dir)}",
            "--print-to-pdf-no-header",
            f"--print-to-pdf={str(temp_pdf)}",
            html_uri,
        ],
        [
            browser,
            "--headless",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--allow-file-access-from-files",
            "--no-first-run",
            "--no-default-browser-check",
            f"--user-data-dir={str(profile_dir)}",
            "--print-to-pdf-no-header",
            f"--print-to-pdf={str(temp_pdf)}",
            html_uri,
        ],
        [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--allow-file-access-from-files",
            "--no-first-run",
            "--no-default-browser-check",
            f"--user-data-dir={str(profile_dir)}",
            f"--print-to-pdf={str(temp_pdf)}",
            html_uri,
        ],
        [
            browser,
            "--headless",
            "--disable-gpu",
            "--allow-file-access-from-files",
            "--no-first-run",
            "--no-default-browser-check",
            f"--user-data-dir={str(profile_dir)}",
            f"--print-to-pdf={str(temp_pdf)}",
            html_uri,
        ],
    ]

    last_error_text = ""

    try:
        for i, cmd in enumerate(strategies, 1):
            ok, result = try_run(cmd)

            debug_text = (
                f"策略 {i}\n"
                f"命令：{' '.join(cmd)}\n\n"
                f"returncode: {result.returncode}\n\n"
                f"stdout:\n{result.stdout}\n\n"
                f"stderr:\n{result.stderr}\n"
            )

            if ok:
                shutil.copy2(temp_pdf, output_pdf)
                if output_pdf.exists() and output_pdf.stat().st_size > 0:
                    return
                raise RuntimeError("临时 PDF 已生成，但复制到目标路径失败。")

            last_error_text += "\n" + ("=" * 80) + "\n" + debug_text

        raise RuntimeError(
            "浏览器执行完成，但所有打印策略都未生成 PDF 文件。\n"
            "这通常说明当前 Edge/Chrome 的无头打印在本机不可用。\n\n"
            + last_error_text
        )

    finally:
        try:
            shutil.rmtree(profile_dir, ignore_errors=True)
        except Exception:
            pass


def read_text_auto(path: Path) -> str:
    """
    自动尝试多种常见编码读取文本文件。
    优先 UTF-8，其次 UTF-8-SIG、GB18030、GBK、GB2312、Big5、Latin-1。
    """
    encodings = [
        "utf-8",
        "utf-8-sig",
        "gb18030",
        "gbk",
        "gb2312",
        "big5",
        "latin-1",
    ]

    errors = []

    for enc in encodings:
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError as e:
            errors.append(f"{enc}: {e}")
        except Exception as e:
            errors.append(f"{enc}: {e}")

    raise UnicodeDecodeError(
        "auto",
        b"",
        0,
        1,
        f"无法识别文件编码：{path}\n已尝试编码：{', '.join(encodings)}"
    )


def safe_read_markdown(path: Path) -> str:
    """
    读取 Markdown 文件并统一换行符。
    """
    text = read_text_auto(path)
    return text.replace("\r\n", "\n").replace("\r", "\n")


class Md2PdfApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("920x680")
        self.root.minsize(860, 600)

        self.mode_var = tk.StringVar(value="auto")
        self.recursive_var = tk.BooleanVar(value=True)
        self.cover_var = tk.BooleanVar(value=True)
        self.current_path = None
        self.is_running = False

        self.build_ui()

    def build_ui(self):
        top = tk.Frame(self.root)
        top.pack(fill="x", padx=16, pady=(14, 8))

        tk.Label(
            top,
            text=APP_TITLE,
            font=("Microsoft YaHei", 18, "bold")
        ).pack(anchor="w")

        tk.Label(
            top,
            text="支持拖入单个 Markdown 文件，或拖入文件夹合并为一个 PDF。使用 Edge/Chrome 浏览器内核打印。",
            fg="#555",
            font=("Microsoft YaHei", 10)
        ).pack(anchor="w", pady=(4, 0))

        option_frame = tk.LabelFrame(self.root, text="处理选项", padx=12, pady=10)
        option_frame.pack(fill="x", padx=16, pady=(0, 10))

        tk.Radiobutton(option_frame, text="自动识别", variable=self.mode_var, value="auto").grid(row=0, column=0, sticky="w", padx=6, pady=4)
        tk.Radiobutton(option_frame, text="单个 Markdown 文件", variable=self.mode_var, value="file").grid(row=0, column=1, sticky="w", padx=6, pady=4)
        tk.Radiobutton(option_frame, text="文件夹合并模式", variable=self.mode_var, value="folder").grid(row=0, column=2, sticky="w", padx=6, pady=4)

        tk.Checkbutton(
            option_frame,
            text="文件夹模式下递归扫描子文件夹",
            variable=self.recursive_var
        ).grid(row=1, column=0, columnspan=3, sticky="w", padx=6, pady=4)

        tk.Checkbutton(
            option_frame,
            text="文件夹模式添加封面页",
            variable=self.cover_var
        ).grid(row=2, column=0, columnspan=3, sticky="w", padx=6, pady=4)

        self.drop_frame = tk.Frame(
            self.root,
            bg="#fafafa",
            highlightbackground="#999",
            highlightthickness=2,
            bd=0,
            height=150
        )
        self.drop_frame.pack(fill="x", padx=16, pady=(0, 10))
        self.drop_frame.pack_propagate(False)

        self.drop_label = tk.Label(
            self.drop_frame,
            text="将 .md 文件或文件夹拖到这里",
            font=("Microsoft YaHei", 15),
            bg="#fafafa",
            fg="#444"
        )
        self.drop_label.place(relx=0.5, rely=0.5, anchor="center")

        if HAS_DND:
            self.enable_drag_drop()

        btn_frame = tk.Frame(self.root)
        btn_frame.pack(fill="x", padx=16, pady=(0, 10))

        tk.Button(btn_frame, text="选择 Markdown 文件", width=18, command=self.pick_file).pack(side="left", padx=(0, 8))
        tk.Button(btn_frame, text="选择文件夹", width=14, command=self.pick_folder).pack(side="left", padx=(0, 8))
        tk.Button(btn_frame, text="检测浏览器", width=12, command=self.detect_browser).pack(side="left", padx=(0, 8))
        tk.Button(btn_frame, text="清空日志", width=10, command=self.clear_log).pack(side="left", padx=(0, 8))

        self.convert_btn = tk.Button(
            btn_frame,
            text="开始转换",
            width=14,
            font=("Microsoft YaHei", 10, "bold"),
            command=self.start_convert_thread
        )
        self.convert_btn.pack(side="right")

        self.path_var = tk.StringVar(value="当前未选择任何文件或文件夹")
        tk.Label(
            self.root,
            textvariable=self.path_var,
            anchor="w",
            justify="left",
            fg="#333",
            wraplength=880
        ).pack(fill="x", padx=16, pady=(0, 8))

        progress_frame = tk.Frame(self.root)
        progress_frame.pack(fill="x", padx=16, pady=(0, 8))

        self.status_var = tk.StringVar(value="就绪")
        tk.Label(progress_frame, textvariable=self.status_var, fg="#444").pack(side="left")

        self.progress = ttk.Progressbar(progress_frame, mode="indeterminate")
        self.progress.pack(side="right", fill="x", expand=True, padx=(12, 0))

        log_frame = tk.LabelFrame(self.root, text="日志输出", padx=8, pady=8)
        log_frame.pack(fill="both", expand=True, padx=16, pady=(0, 14))

        self.log_text = tk.Text(log_frame, wrap="word", font=("Consolas", 10))
        self.log_text.pack(side="left", fill="both", expand=True)

        scrollbar = tk.Scrollbar(log_frame, command=self.log_text.yview)
        scrollbar.pack(side="right", fill="y")
        self.log_text.config(yscrollcommand=scrollbar.set)

        if not HAS_DND:
            self.log("未检测到 tkinterdnd2，拖拽功能不可用。可用按钮手动选择。")

    def enable_drag_drop(self):
        for widget in (self.root, self.drop_frame, self.drop_label):
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", self.on_drop)
            widget.dnd_bind("<<DragEnter>>", self.on_drag_enter)
            widget.dnd_bind("<<DragLeave>>", self.on_drag_leave)

    def on_drag_enter(self, event):
        self.drop_frame.configure(bg="#eef6ff", highlightbackground="#1a73e8")
        self.drop_label.configure(bg="#eef6ff")

    def on_drag_leave(self, event):
        self.drop_frame.configure(bg="#fafafa", highlightbackground="#999")
        self.drop_label.configure(bg="#fafafa")

    def on_drop(self, event):
        self.on_drag_leave(event)
        path = normalize_dropped_path(event.data)
        self.set_current_path(path)

    def log(self, message: str):
        self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.root.update_idletasks()

    def clear_log(self):
        self.log_text.delete("1.0", "end")

    def detect_browser(self):
        browser = find_browser_executable()
        if browser:
            self.log(f"检测到浏览器：{browser}")
            messagebox.showinfo("检测成功", f"可用浏览器：\n{browser}")
        else:
            self.log("未检测到 Edge 或 Chrome。")
            messagebox.showwarning("未检测到浏览器", "未找到 Edge 或 Chrome，请先安装。")

    def set_current_path(self, path: str):
        p = Path(path)
        if not p.exists():
            messagebox.showerror("错误", f"路径不存在：\n{p}")
            return
        self.current_path = p
        self.path_var.set(f"当前选择：{p}")
        self.log(f"已选择：{p}")

    def pick_file(self):
        path = filedialog.askopenfilename(
            title="选择 Markdown 文件",
            filetypes=[("Markdown 文件", "*.md"), ("所有文件", "*.*")]
        )
        if path:
            self.set_current_path(path)
            if self.mode_var.get() == "auto":
                self.mode_var.set("file")

    def pick_folder(self):
        path = filedialog.askdirectory(title="选择文件夹")
        if path:
            self.set_current_path(path)
            if self.mode_var.get() == "auto":
                self.mode_var.set("folder")

    def detect_mode(self) -> str:
        if self.current_path is None:
            raise ValueError("请先拖入或选择一个 Markdown 文件或文件夹。")

        selected_mode = self.mode_var.get()
        if selected_mode in ("file", "folder"):
            return selected_mode

        if self.current_path.is_file():
            return "file"
        if self.current_path.is_dir():
            return "folder"

        raise ValueError("无法识别当前路径类型。")

    def build_default_output_name(self, mode: str) -> str:
        if mode == "file":
            return self.current_path.with_suffix(".pdf").name
        return f"{self.current_path.name}.pdf"

    def set_running_state(self, running: bool):
        self.is_running = running
        if running:
            self.convert_btn.config(state="disabled", text="转换中...")
            self.progress.start(10)
        else:
            self.convert_btn.config(state="normal", text="开始转换")
            self.progress.stop()

    def start_convert_thread(self):
        if self.is_running:
            return
        thread = threading.Thread(target=self.convert, daemon=True)
        thread.start()

    def convert(self):
        temp_dir = None
        try:
            self.root.after(0, lambda: self.set_running_state(True))
            self.root.after(0, lambda: self.status_var.set("正在准备转换..."))

            browser = find_browser_executable()
            if not browser:
                raise RuntimeError("未找到 Edge 或 Chrome 浏览器，请先安装。")
            self.log(f"使用浏览器：{browser}")

            mode = self.detect_mode()
            default_name = self.build_default_output_name(mode)

            output_pdf = filedialog.asksaveasfilename(
                title="保存 PDF 文件",
                defaultextension=".pdf",
                initialfile=default_name,
                filetypes=[("PDF 文件", "*.pdf")]
            )
            if not output_pdf:
                self.root.after(0, lambda: self.status_var.set("已取消"))
                return

            output_pdf = Path(output_pdf)
            self.log(f"输出文件：{output_pdf}")
            self.log(f"处理模式：{mode}")

            temp_dir = Path(tempfile.mkdtemp(prefix="md2pdf_browser_"))
            temp_html = temp_dir / "render.html"

            if mode == "file":
                if not self.current_path.is_file():
                    raise ValueError("当前选择不是文件。")
                if self.current_path.suffix.lower() != ".md":
                    raise ValueError("请选择 .md 文件。")

                self.root.after(0, lambda: self.status_var.set("正在解析 Markdown..."))
                self.log(f"开始处理单个文件：{self.current_path}")

                html = build_full_html_from_single(self.current_path)
                temp_html.write_text(html, encoding="utf-8")

                self.root.after(0, lambda: self.status_var.set("正在调用浏览器打印 PDF..."))
                print_html_to_pdf_via_browser(temp_html, output_pdf)
                self.log("单文件 PDF 生成完成。")

            elif mode == "folder":
                if not self.current_path.is_dir():
                    raise ValueError("当前选择不是文件夹。")

                recursive = self.recursive_var.get()
                add_cover = self.cover_var.get()
                self.log(f"递归扫描子文件夹：{'是' if recursive else '否'}")
                self.log(f"添加封面页：{'是' if add_cover else '否'}")

                self.root.after(0, lambda: self.status_var.set("正在扫描并合并 Markdown..."))
                html, md_files = build_full_html_from_folder(
                    self.current_path,
                    recursive=recursive,
                    add_cover=add_cover
                )

                self.log(f"共找到 {len(md_files)} 个 Markdown 文件：")
                for f in md_files:
                    self.log(f"  - {f}")

                temp_html.write_text(html, encoding="utf-8")

                self.root.after(0, lambda: self.status_var.set("正在调用浏览器打印 PDF..."))
                print_html_to_pdf_via_browser(temp_html, output_pdf)
                self.log("文件夹合并 PDF 生成完成。")

            else:
                raise ValueError("未知模式。")

            self.root.after(0, lambda: self.status_var.set("转换完成"))
            self.root.after(0, lambda: messagebox.showinfo("成功", f"PDF 已生成：\n{output_pdf}"))

        except Exception as e:
            err = traceback.format_exc()
            self.log("发生错误：")
            self.log(str(e))
            self.log(err)
            self.root.after(0, lambda: self.status_var.set("转换失败"))
            self.root.after(0, lambda: messagebox.showerror("转换失败", str(e)))
        finally:
            # if temp_dir and temp_dir.exists():
            #     try:
            #         shutil.rmtree(temp_dir, ignore_errors=True)
            #     except Exception:
            #         pass
            self.root.after(0, lambda: self.set_running_state(False))


def create_root():
    if HAS_DND:
        return TkinterDnD.Tk()
    return tk.Tk()


def main():
    root = create_root()
    app = Md2PdfApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
