"""Tkinter front end for the NCM audio converter."""

import os
import subprocess
import sys
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from converter import ConversionResult


BACKGROUND = "#edf2f8"
PANEL = "#ffffff"
INK = "#172539"
MUTED = "#465a73"
ACCENT = "#1554c0"
LINE = "#d5e0ee"

FORMATS = {
    "原始格式": ("original", "直接提取文件内的原始音频。"),
    "FLAC": ("flac", "输出 FLAC。MP3 源的音质保持原有水平。"),
    "MP3": ("mp3", "已有 MP3 直接提取。转码时采用高质量可变比特率。"),
}


@dataclass
class FileUpdate:
    item: str
    state: str
    result: "ConversionResult | None" = None
    error: str = ""


class ConverterApp:
    def __init__(self, root: tk.Tk, convert_file):
        self.root = root
        self.convert_file = convert_file
        self.files: dict[str, Path] = {}
        self.results: dict[str, FileUpdate] = {}
        self.output_dir: Path | None = None
        self.last_output: Path | None = None
        self.updates: Queue[FileUpdate | None] = Queue()
        self.stop = Event()
        self.busy = False
        self.close_when_done = False
        self.progress_count = 0
        self.format_name = tk.StringVar(value="原始格式")
        self.format_help = tk.StringVar(value=FORMATS["原始格式"][1])
        self.directory_name = tk.StringVar(value="各源文件所在文件夹")
        self.download_cover = tk.BooleanVar(value=True)
        self.summary = tk.StringVar(value="已添加 0 个文件")
        self.status = tk.StringVar(value="等待添加文件")

        root.title("NCM 音频转换器")
        root.geometry("920x610")
        root.minsize(840, 540)
        root.configure(background=BACKGROUND)
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._configure_style()
        self._build_layout()
        self._update_controls()

    def _configure_style(self):
        normal = tkfont.nametofont("TkDefaultFont")
        family = normal.actual("family")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=(family, 12), background=PANEL, foreground=INK)
        style.configure("App.TFrame", background=BACKGROUND)
        style.configure("Card.TFrame", background=PANEL, bordercolor=LINE, borderwidth=1, relief="solid")
        style.configure("Hero.TLabel", background=BACKGROUND, font=(family, 28, "bold"))
        style.configure("Subtle.TLabel", background=BACKGROUND, foreground=MUTED)
        style.configure("Section.TLabel", font=(family, 15, "bold"))
        style.configure("Hint.TLabel", foreground=MUTED)
        style.configure("TButton", background="#f7faff", bordercolor=LINE, padding=(11, 7))
        style.map("TButton", background=[("disabled", "#f5f7fa"), ("active", "#e7effc")],
                  foreground=[("disabled", "#69798b")])
        style.configure("Accent.TButton", background=ACCENT, foreground="white", bordercolor=ACCENT,
                        padding=(18, 9), font=(family, 12, "bold"))
        style.map("Accent.TButton", background=[("disabled", "#e0e7f1"), ("active", "#10449a")],
                  foreground=[("disabled", MUTED), ("!disabled", "white")])
        style.configure("Treeview", background="#fbfdff", fieldbackground="#fbfdff", bordercolor=LINE,
                        rowheight=33)
        style.configure("Treeview.Heading", background="#edf3fa", foreground=MUTED,
                        padding=(8, 6), font=(family, 11, "bold"))
        style.map("Treeview", background=[("selected", "#d9e8ff")], foreground=[("selected", INK)])
        style.configure("TEntry", fieldbackground="#f7faff", bordercolor=LINE, padding=6)
        style.map("TEntry", fieldbackground=[("readonly", "#f7faff")])
        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#dfe8f4",
                        bordercolor=BACKGROUND, lightcolor=ACCENT, darkcolor=ACCENT, thickness=8)

    def _build_layout(self):
        shell = ttk.Frame(self.root, style="App.TFrame", padding=(24, 20))
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(2, weight=1)
        ttk.Label(shell, text="NCM 音频转换器", style="Hero.TLabel").grid(row=0, sticky="w")
        ttk.Label(shell, text="将网易云音乐的 .ncm 文件批量导出为 FLAC 或 MP3。",
                  style="Subtle.TLabel").grid(row=1, sticky="w", pady=(4, 18))

        content = ttk.Frame(shell, style="App.TFrame")
        content.grid(row=2, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.rowconfigure(0, weight=1)
        queue_card = ttk.Frame(content, style="Card.TFrame", padding=16)
        queue_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        queue_card.columnconfigure(0, weight=1)
        queue_card.rowconfigure(2, weight=1)
        ttk.Label(queue_card, text="转换队列", style="Section.TLabel").grid(row=0, sticky="w")

        toolbar = ttk.Frame(queue_card)
        toolbar.grid(row=1, sticky="ew", pady=(10, 10))
        self.add_button = ttk.Button(toolbar, text="添加文件…", command=self._select_files)
        self.add_button.pack(side="left")
        self.folder_button = ttk.Button(toolbar, text="添加文件夹…", command=self._select_folder)
        self.folder_button.pack(side="left", padx=(6, 0))
        self.remove_button = ttk.Button(toolbar, text="移除所选", command=self._remove)
        self.remove_button.pack(side="left", padx=(6, 0))

        table = ttk.Frame(queue_card)
        table.grid(row=2, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("name", "state"), show="headings", height=6)
        self.tree.heading("name", text="文件名", anchor="w")
        self.tree.heading("state", text="状态", anchor="center")
        self.tree.column("name", width=240, minwidth=140)
        self.tree.column("state", width=88, minwidth=80, stretch=False, anchor="center")
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.tag_configure("success", foreground="#146451")
        self.tree.tag_configure("failed", foreground="#a7323c")
        self.tree.tag_configure("running", foreground=ACCENT)
        self.tree.bind("<<TreeviewSelect>>", lambda event: self._update_controls())
        self.tree.bind("<Double-1>", self._show_row)
        self.tree.bind("<Return>", lambda event: self._show_details())
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.empty = ttk.Label(table, text="添加 .ncm 文件开始转换", background="#fbfdff", foreground=MUTED)
        self.empty.place(relx=0.48, rely=0.55, anchor="center")

        queue_footer = ttk.Frame(queue_card)
        queue_footer.grid(row=3, sticky="ew", pady=(8, 0))
        ttk.Label(queue_footer, textvariable=self.summary, style="Hint.TLabel").pack(side="left")
        self.details_button = ttk.Button(queue_footer, text="查看详情", command=self._show_details)
        self.details_button.pack(side="right")

        settings = ttk.Frame(content, style="Card.TFrame", padding=16)
        settings.grid(row=0, column=1, sticky="ns")
        ttk.Label(settings, text="输出设置", style="Section.TLabel").grid(row=0, sticky="w")
        ttk.Label(settings, text="音频格式").grid(row=1, sticky="w", pady=(18, 5))
        self.format_box = ttk.Combobox(settings, width=22, state="readonly", values=tuple(FORMATS),
                                       textvariable=self.format_name)
        self.format_box.grid(row=2, sticky="ew")
        self.format_box.bind("<<ComboboxSelected>>", self._format_changed)
        ttk.Label(settings, textvariable=self.format_help, style="Hint.TLabel", width=24,
                  wraplength=212).grid(row=3, sticky="new", pady=(7, 14))
        settings.rowconfigure(3, minsize=56)
        ttk.Separator(settings).grid(row=4, sticky="ew", pady=(0, 13))
        ttk.Label(settings, text="输出文件夹").grid(row=5, sticky="w", pady=(0, 5))
        ttk.Entry(settings, width=23, textvariable=self.directory_name, state="readonly").grid(
            row=6, sticky="ew",
        )
        directory_buttons = ttk.Frame(settings)
        directory_buttons.grid(row=7, sticky="ew", pady=(8, 0))
        self.directory_button = ttk.Button(directory_buttons, text="选择…", command=self._choose_output)
        self.directory_button.pack(side="left")
        self.reset_button = ttk.Button(directory_buttons, text="使用源目录", command=self._reset_output)
        self.reset_button.pack(side="left", padx=(6, 0))
        self.cover_checkbox = ttk.Checkbutton(settings, text="联网补全缺失封面", variable=self.download_cover)
        self.cover_checkbox.grid(row=8, sticky="w", pady=(16, 0))
        ttk.Label(settings, text="使用源文件中的网易云音乐封面地址。", style="Hint.TLabel",
                  width=24, wraplength=212).grid(row=9, sticky="nw", pady=(4, 0))

        footer = ttk.Frame(shell, style="App.TFrame")
        footer.grid(row=3, sticky="ew", pady=(16, 0))
        footer.columnconfigure(0, weight=1)
        ttk.Label(footer, textvariable=self.status, style="Subtle.TLabel").grid(row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(footer, mode="determinate", maximum=1)
        self.progress.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.open_button = ttk.Button(footer, text="打开输出文件夹", command=self._open_output)
        self.open_button.grid(row=0, column=1, rowspan=2, padx=(16, 8))
        self.start_button = ttk.Button(footer, text="开始转换", style="Accent.TButton", command=self._start)
        self.start_button.grid(row=0, column=2, rowspan=2)

    def _select_files(self):
        paths = filedialog.askopenfilenames(parent=self.root, title="选择 NCM 文件",
                                            filetypes=[("NCM 音频", ("*.ncm", "*.NCM")), ("所有文件", "*")])
        self._add_files(Path(path) for path in paths)

    def _select_folder(self):
        folder = filedialog.askdirectory(parent=self.root, title="添加文件夹中的 NCM 文件")
        if not folder:
            return
        try:
            paths = sorted(Path(folder).iterdir(), key=lambda path: path.name.casefold())
            files = [path for path in paths if path.suffix.lower() == ".ncm" and path.is_file()]
        except OSError as error:
            messagebox.showerror("无法读取文件夹", str(error), parent=self.root)
            return
        if files:
            self._add_files(files)
        else:
            messagebox.showinfo("没有 NCM 文件", "所选文件夹的当前层级没有 .ncm 文件。", parent=self.root)

    def _add_files(self, paths):
        existing = set(self.files.values())
        for path in paths:
            path = path.absolute()
            if path.suffix.lower() == ".ncm" and path not in existing:
                item = self.tree.insert("", "end", values=(path.name, "待转换"))
                self.files[item] = path
                existing.add(path)
        self._queue_changed()

    def _remove(self):
        for item in self.tree.selection():
            del self.files[item]
            self.results.pop(item, None)
            self.tree.delete(item)
        self._queue_changed()

    def _queue_changed(self):
        self.summary.set(f"已添加 {len(self.files)} 个文件")
        self.status.set("等待转换" if self.files else "等待添加文件")
        self.progress.configure(value=0)
        if self.files:
            self.empty.place_forget()
        else:
            self.empty.place(relx=0.48, rely=0.55, anchor="center")
        self._update_controls()

    def _format_changed(self, event):
        self.format_help.set(FORMATS[self.format_name.get()][1])

    def _choose_output(self):
        arguments = {"initialdir": self.output_dir} if self.output_dir else {}
        path = filedialog.askdirectory(parent=self.root, title="选择输出文件夹", **arguments)
        if path:
            self.output_dir = Path(path)
            self.directory_name.set(path)
            self._update_controls()

    def _reset_output(self):
        self.output_dir = None
        self.directory_name.set("各源文件所在文件夹")
        self._update_controls()

    def _update_controls(self):
        selection = self.tree.selection()
        for button in (self.add_button, self.folder_button, self.directory_button):
            button.configure(state="disabled" if self.busy else "normal")
        self.format_box.configure(state="disabled" if self.busy else "readonly")
        self.cover_checkbox.configure(state="disabled" if self.busy else "normal")
        self.remove_button.configure(state="normal" if selection and not self.busy else "disabled")
        self.reset_button.configure(state="normal" if self.output_dir and not self.busy else "disabled")
        self.details_button.configure(state="normal" if selection else "disabled")
        self.open_button.configure(state="normal" if self.last_output else "disabled")
        self.start_button.configure(state="normal" if self.files and not self.stop.is_set() else "disabled")

    def _show_row(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            self._show_details(item)

    def _show_details(self, item=None):
        selection = self.tree.selection()
        if item is None and not selection:
            return
        item = item or selection[0]
        update = self.results.get(item)
        path = self.files[item]
        detail = str(path)
        if update and update.result:
            exported = update.result
            detail += f"\n\n输出文件\n{exported.path}\n"
            for key, label in (("title", "歌名"), ("artist", "歌手"), ("album", "专辑")):
                value = " / ".join(exported.tags.get(key, [])) or "未写入"
                detail += f"\n{label}  {value}"
            detail += f"\n封面  {exported.cover_status}"
        elif update and update.error:
            detail += f"\n\n{update.error}"
        messagebox.showinfo(path.name, detail, parent=self.root)

    def _open_output(self):
        if self.last_output is None:
            return
        path = str(self.last_output.parent)
        try:
            if sys.platform == "darwin":
                subprocess.Popen(["open", path])
            elif os.name == "nt":
                os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError as error:
            messagebox.showerror("无法打开输出文件夹", str(error), parent=self.root)

    def _start(self):
        if self.busy:
            self._request_stop()
            return
        if not self.files:
            return
        self.busy = True
        self.progress_count = 0
        self.results.clear()
        for item, path in self.files.items():
            self.tree.item(item, values=(path.name, "待转换"), tags=())
        self.progress.configure(maximum=len(self.files), value=0)
        self.status.set(f"正在转换 1 / {len(self.files)}")
        self.start_button.configure(text="停止")
        self._update_controls()
        target = FORMATS[self.format_name.get()][0]
        Thread(target=self._convert_batch,
               args=(list(self.files.items()), self.output_dir, target, self.download_cover.get()),
               daemon=True).start()
        self.root.after(60, self._poll)

    def _convert_batch(self, files, directory, target, download_cover):
        try:
            for item, path in files:
                if self.stop.is_set():
                    break
                self.updates.put(FileUpdate(item, "running"))
                try:
                    result = self.convert_file(path, directory, target, download_cover=download_cover)
                except Exception as error:
                    self.updates.put(FileUpdate(item, "failed", error=str(error) or type(error).__name__))
                else:
                    self.updates.put(FileUpdate(item, "success", result=result))
        finally:
            self.updates.put(None)

    def _poll(self):
        states = {"running": "转换中", "failed": "失败", "success": "已完成"}
        while True:
            try:
                update = self.updates.get_nowait()
            except Empty:
                self.root.after(60, self._poll)
                return
            if update is None:
                self._finish()
                return

            self.tree.item(update.item, values=(self.files[update.item].name, states[update.state]),
                           tags=(update.state,))
            if update.state == "running":
                self.tree.see(update.item)
                if not self.stop.is_set():
                    self.status.set(f"正在转换 {self.progress_count + 1} / {len(self.files)}")
                continue
            self.progress_count += 1
            self.progress.configure(value=self.progress_count)
            self.results[update.item] = update
            if update.result:
                self.last_output = update.result.path
                self._update_controls()

    def _finish(self):
        self.busy = False
        self.stop.clear()
        if self.close_when_done:
            self.root.destroy()
            return
        failed = sum(update.state == "failed" for update in self.results.values())
        success = self.progress_count - failed
        remaining = len(self.files) - self.progress_count
        summary = f"{success} 个成功，{failed} 个失败"
        if remaining:
            summary += f"，{remaining} 个待转换"
        self.status.set(summary)
        self.start_button.configure(text="开始转换")
        self._update_controls()

    def _request_stop(self):
        self.stop.set()
        self.status.set("当前文件处理完毕后停止…")
        self._update_controls()

    def _close(self):
        if self.busy:
            self.close_when_done = True
            self._request_stop()
        else:
            self.root.destroy()


def main():
    root = tk.Tk()
    try:
        from converter import convert_with_details
    except ModuleNotFoundError:
        root.withdraw()
        messagebox.showerror("缺少 Python 依赖", "请先运行 python -m pip install -r requirements.txt。",
                             parent=root)
        root.destroy()
        return
    ConverterApp(root, convert_with_details)
    root.mainloop()


if __name__ == "__main__":
    main()
