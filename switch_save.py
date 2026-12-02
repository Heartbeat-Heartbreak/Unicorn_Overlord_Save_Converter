#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Unicorn Overlord save converter (Switch <-> PS4 PC port).

Run the script to open a window: pick (or drag onto the path box) the two save
folders, then press "NS to PS4" or "PS4 to NS".

  * the NS (Switch) folder is the profile folder, normally "0", holding
    UCSAVEFILE00_AUTOSAVE.DAT, UCSAVEFILE0n.DAT and UCGLOBALDATA.DAT;
  * the PS4 folder is the title folder, normally "CUSA36381", holding
    SAVEDATAn/UCSAVEFILE.DATA and GLOBALDATA/UCGLOBALDATA.DAT.

The converted folder is written next to this script, as "PS4 save (from NS)" or
"NS save (from PS4)", with the save files directly at its top level (no CUSA36381/0
wrapper).

Both save files are the game's struct as it is in memory, with the same "UCSD"
header and layout version (0x1C50D5). The Switch build lays out a few arrays
differently; everything else is the same bytes, moved. Found by comparing the two
builds' save init code (PS4 v01.04 0x24cf59, Switch 1.05 0x2c8854) and checked on a
real Switch save (docs/dev/SWITCH_SAVES.md):

- 350 town records (save+0x20AEA4 on the PS4): 0xD8 bytes on the PS4, 0xF0 on the
  Switch. Each holds a 0x40-byte name and two state objects of 0x4C (PS4) / 0x58
  (Switch) bytes: 0x40 bytes, then a byte, a 16-bit value and a byte that the Switch
  aligns to 8 bytes.
- Two tables of 512 and 256 entries near the end are u32 on the PS4 and u64 on the
  Switch (only the low 20 and 8 bits are used).
- The Switch pads its arrays more: the rest of the file is 0x20E0-0x2CF0 bytes later
  there.

The Switch alignment padding inside the town state objects is not kept by the PS4
save (its struct has no room for it), so a Switch save turned into a PS4 save and
back comes out with zeros there. That padding only holds leftovers from the Switch
build's memory; the fields around it, and every other byte, convert both ways.

UCGLOBALDATA.DAT (the clear record, the Library and the Load list) is a different,
much larger struct on each build, so it cannot be built from scratch: the converter
copies the global file of the target build from the other selected folder and patches
the shared record block and the Load list into it. That is why both folders are
needed for either direction.
"""
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import tkinter as tk
from collections import deque
from pathlib import Path
from tkinter import filedialog, ttk

SCRIPT_DIR = Path(__file__).resolve().parent

PS4_SIZE, SWITCH_SIZE = 0x4DF720, 0x4E2410
MAGIC, VERSION = b'UCSD', 0x1C50D5
SUB = 0x1FB880              # the sub-struct holding the town records (same place on both)
TOWNS = 350
# (PS4 offset, Switch offset, bytes) copied as they are; the arrays between are converted.
SAME = (
    (0, 0, SUB + 0xAE20 + 0x4801),                                   # up to the town records
    (SUB + 0x21D74, SUB + 0x23E48, 0x419),                          # after the records
    (SUB + 0x22190, SUB + 0x24270, 0xCFE00),                        # the next block
    (SUB + 0xF3210, SUB + 0xF5300, 0x4D35F8 - (SUB + 0xF3210)),     # to the 512-entry table
    (0x4D35F8, 0x4D56E8, 0x40),                                     # its flags
    (0x4D3E38, 0x4D6728, 0x4D5538 - 0x4D3E38),                      # to the 256-entry table
    (0x4D5538, 0x4D7E28, 0x20),                                     # its flags
    (0x4D5958, 0x4D8648, PS4_SIZE - 0x4D5958),                      # to the end
)
PS4_TOWNS, SWITCH_TOWNS = SUB + 0xAE20 + 0x4804, SUB + 0xAE20 + 0x4808
# (PS4, Switch) offsets of the tables, entry count, Switch value mask.
TABLES = ((0x4D35F8 + 0x40, 0x4D56E8 + 0x40, 512, 0xFFFFF), (0x4D5538 + 0x20, 0x4D7E28 + 0x20, 256, 0xFF))
# (PS4, Switch) offsets of the two state objects inside a town record.
STATES = ((0x40, 0x40), (0x8C, 0x98))

SAVE_NAME = re.compile(r'UCSAVEFILE(\d\d)(?:_AUTOSAVE)?\.DAT', re.I)
PS4_SAVEDATA = 'SAVEDATA'

# UCGLOBALDATA.DAT starts the same on both builds, up to the Load list. Its first block
# (0x10..0x1010, one memset in the PS4 init at 0x510e80) is the record kept across
# playthroughs: +0x3C is "cleared once", which makes New Game offer the fifth difficulty
# (UcUI_DifficultyChoice item count = 4 + cleared, 0x5adecf), and the Library's seen
# flags follow it. Settings sit near the end of the file, at other offsets on each
# build; the block above is the only part the two files share.
TABLE, RECORD, SLOTS = 0x1818, 0x48, 100
RECORDS = (0x10, 0x1010)
SWITCH_GLOBAL_SIZE = 200888

PS4_OUT = 'PS4 save (from NS)'
NS_OUT = 'NS save (from PS4)'


def is_switch_save(data):
    return len(data) == SWITCH_SIZE and data[4:8] == MAGIC and struct.unpack_from('<I', data, 8)[0] == VERSION


def is_ps4_save(data):
    return len(data) == PS4_SIZE and data[4:8] == MAGIC and struct.unpack_from('<I', data, 8)[0] == VERSION


def convert(switch):
    """The PS4 save for a Switch save (bytes)."""
    if not is_switch_save(switch):
        raise ValueError('不是 Switch 版存档（应为 %d 字节、UCSD 头）' % SWITCH_SIZE)
    ps4 = bytearray(PS4_SIZE)
    for to, frm, size in SAME:
        ps4[to:to + size] = switch[frm:frm + size]
    struct.pack_into('<I', ps4, 0xC, PS4_SIZE)
    for i in range(TOWNS):
        p, s = PS4_TOWNS + i * 0xD8, SWITCH_TOWNS + i * 0xF0
        ps4[p:p + 0x40] = switch[s:s + 0x40]
        for po, so in STATES:
            a, b = p + po, s + so
            ps4[a:a + 0x41] = switch[b:b + 0x41]                       # 0x40 bytes and a byte
            struct.pack_into('<I', ps4, a + 0x44, struct.unpack_from('<H', switch, b + 0x48)[0])
            ps4[a + 0x48] = switch[b + 0x50]
    for p, s, count, mask in TABLES:
        values = struct.unpack_from('<%dQ' % count, switch, s)
        if any(v & ~mask for v in values):
            raise ValueError('0x%X 处的表含有 PS4 存档装不下的值' % s)
        struct.pack_into('<%dI' % count, ps4, p, *values)
    return bytes(ps4)


def convert_back(ps4):
    """The Switch save for a PS4 save (bytes). The Switch alignment padding, which the
    PS4 save does not hold, comes out as zero."""
    if not is_ps4_save(ps4):
        raise ValueError('不是 PS4 版存档（应为 %d 字节、UCSD 头）' % PS4_SIZE)
    switch = bytearray(SWITCH_SIZE)
    for to, frm, size in SAME:
        switch[frm:frm + size] = ps4[to:to + size]
    struct.pack_into('<I', switch, 0xC, SWITCH_SIZE)
    for i in range(TOWNS):
        p, s = PS4_TOWNS + i * 0xD8, SWITCH_TOWNS + i * 0xF0
        switch[s:s + 0x40] = ps4[p:p + 0x40]
        for po, so in STATES:
            a, b = p + po, s + so
            switch[b:b + 0x41] = ps4[a:a + 0x41]
            value = struct.unpack_from('<I', ps4, a + 0x44)[0]
            if value > 0xFFFF:
                raise ValueError('0x%X 处的值 0x%X 装不下 Switch 存档的 16 位字段' % (a + 0x44, value))
            struct.pack_into('<H', switch, b + 0x48, value)
            switch[b + 0x50] = ps4[a + 0x48]
    for p, s, count, mask in TABLES:
        values = struct.unpack_from('<%dI' % count, ps4, p)
        struct.pack_into('<%dQ' % count, switch, s, *values)
    return bytes(switch)


def is_switch_global(data):
    return (len(data) == SWITCH_GLOBAL_SIZE and data[4:8] == b'UCSG'
            and struct.unpack_from('<I', data, 8)[0] == VERSION)


def is_ps4_global(data):
    # The PS4 file is far larger than the Switch one (1.6 MB against 196 KB); that is
    # what tells the two apart, since both start with the same "UCSG" header.
    return (len(data) > SWITCH_GLOBAL_SIZE and data[4:8] == b'UCSG'
            and struct.unpack_from('<I', data, 8)[0] == VERSION)


def find_global(root, check, max_depth=4):
    """(path, bytes) of a UCGLOBALDATA.DAT accepted by `check` under `root`, or None."""
    root = Path(root)
    if not root.is_dir():
        return None
    folders = deque([(root, 0)])
    seen = 0
    while folders and seen < 2000:
        folder, depth = folders.popleft()
        seen += 1
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            continue
        for path in entries:
            try:
                if path.is_dir():
                    if depth < max_depth and not path.is_symlink():
                        folders.append((path, depth + 1))
                elif path.name.upper() == 'UCGLOBALDATA.DAT':
                    data = path.read_bytes()
                    if check(data):
                        return path, data
            except OSError:
                continue
    return None


def patch_global(template, source_global, saves):
    """The target build's UCGLOBALDATA.DAT with the shared record block and the Load list
    of `saves` ((slot, save bytes)) patched in."""
    global_data = bytearray(template)
    if source_global is not None:
        a, b = RECORDS
        global_data[a:b] = source_global[a:b]
    for slot, save in saves:
        if not 0 <= slot < SLOTS:
            raise ValueError('存档槽位 %d 超出 0..%d' % (slot, SLOTS - 1))
        start = TABLE + slot * RECORD
        global_data[start:start + RECORD] = save[:RECORD]
    return bytes(global_data)


def walk_files(root, max_depth=4):
    """Files under `root` at most `max_depth` folders down (no symlink following)."""
    stack = [(Path(root), 0)]
    while stack:
        folder, depth = stack.pop()
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            continue
        for path in entries:
            try:
                if path.is_dir():
                    if depth < max_depth and not path.is_symlink():
                        stack.append((path, depth + 1))
                elif path.is_file():
                    yield path
            except OSError:
                continue


def switch_files(source):
    """[(slot, file)] of the Switch saves in a folder (searched a few levels down, as
    JKSV and other tools nest it)."""
    found = {}
    for path in walk_files(source):
        match = SAVE_NAME.fullmatch(path.name)
        if not match:
            continue
        try:
            if is_switch_save(path.read_bytes()):
                found.setdefault(int(match.group(1)), path)
        except OSError:
            continue
    return sorted(found.items())


def ps4_files(source):
    """[(slot, file)] of the PS4 saves in a folder (SAVEDATAn/UCSAVEFILE.DATA)."""
    found = {}
    for path in walk_files(source):
        if path.name.upper() != 'UCSAVEFILE.DATA':
            continue
        name = path.parent.name.upper()
        if not name.startswith(PS4_SAVEDATA) or not name[len(PS4_SAVEDATA):].isdigit():
            continue
        try:
            if is_ps4_save(path.read_bytes()):
                found.setdefault(int(name[len(PS4_SAVEDATA):]), path)
        except OSError:
            continue
    return sorted(found.items())


def unique_dir(path):
    """`path`, or "<path> (2)", "<path> (3)"... if it is taken."""
    if not path.exists():
        return path
    number = 2
    while True:
        candidate = path.with_name('%s (%d)' % (path.name, number))
        if not candidate.exists():
            return candidate
        number += 1


def copy_metadata(template, out):
    """Copy the title's metadata folder (.sce_sys) beside the global file, if it has one:
    the PS4 port keeps it next to GLOBALDATA, inside its title folder."""
    title = Path(template).parent.parent
    for name in ('GLOBALDATA.sce_sys', '.sce_sys'):
        source = title / name
        if source.is_dir() and not (out / name).exists():
            shutil.copytree(source, out / name)


def build_ps4(ns_dir, ps4_dir):
    """The PS4 save folder for the Switch saves in `ns_dir`; returns (path, slots,
    template, has_records)."""
    saves = switch_files(ns_dir)
    if not saves:
        if ps4_files(ns_dir):
            raise ValueError('NS 文件夹里是 PS4 存档，两个路径可能填反了。')
        raise ValueError('NS 文件夹里没有找到 UCSAVEFILE*.DAT。')
    template = find_global(ps4_dir, is_ps4_global)
    if template is None:
        raise ValueError('PS4 文件夹里没有找到 GLOBALDATA/UCGLOBALDATA.DAT。')
    source_global = find_global(ns_dir, is_switch_global)
    converted = [(slot, convert(path.read_bytes())) for slot, path in saves]
    global_data = patch_global(template[1], source_global[1] if source_global else None, converted)
    out = unique_dir(SCRIPT_DIR / PS4_OUT)
    try:
        out.mkdir(parents=True)
    except OSError as error:
        raise OSError('无法在脚本所在文件夹创建输出（%s）：%s' % (out.parent, error))
    for slot, data in converted:
        folder = out / ('%s%d' % (PS4_SAVEDATA, slot))
        folder.mkdir()
        (folder / 'UCSAVEFILE.DATA').write_bytes(data)
    (out / 'GLOBALDATA').mkdir()
    (out / 'GLOBALDATA' / 'UCGLOBALDATA.DAT').write_bytes(global_data)
    copy_metadata(template[0], out)
    return out, [slot for slot, _ in converted], template[0], source_global is not None


def ns_name(slot):
    return 'UCSAVEFILE00_AUTOSAVE.DAT' if slot == 0 else 'UCSAVEFILE%02d.DAT' % slot


def build_ns(ps4_dir, ns_dir):
    """The Switch save folder for the PS4 saves in `ps4_dir`; returns (path, slots,
    template, has_records)."""
    saves = ps4_files(ps4_dir)
    if not saves:
        if switch_files(ps4_dir):
            raise ValueError('PS4 文件夹里是 NS 存档，两个路径可能填反了。')
        raise ValueError('PS4 文件夹里没有找到 SAVEDATAn/UCSAVEFILE.DATA（PS4 存档）。')
    template = find_global(ns_dir, is_switch_global)
    if template is None:
        raise ValueError('NS 文件夹里没有找到 UCGLOBALDATA.DAT。')
    source_global = find_global(ps4_dir, is_ps4_global)
    converted = [(slot, convert_back(path.read_bytes())) for slot, path in saves]
    global_data = patch_global(template[1], source_global[1] if source_global else None, converted)
    out = unique_dir(SCRIPT_DIR / NS_OUT)
    try:
        out.mkdir(parents=True)
    except OSError as error:
        raise OSError('无法在脚本所在文件夹创建输出（%s）：%s' % (out.parent, error))
    for slot, data in converted:
        (out / ns_name(slot)).write_bytes(data)
    (out / 'UCGLOBALDATA.DAT').write_bytes(global_data)
    return out, [slot for slot, _ in converted], template[0], source_global is not None


def enable_dpi_awareness():
    """Crisp text on Windows; harmless elsewhere."""
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError, ValueError):
        pass


PLACEHOLDER = '可拖放目标文件夹到此'


class PathEntry(ttk.Entry):
    """A path box that shows a grey hint while it is empty."""

    def __init__(self, master, placeholder=PLACEHOLDER, **kwargs):
        self.value = tk.StringVar()
        super().__init__(master, textvariable=self.value, **kwargs)
        self._placeholder = placeholder
        self._empty = True
        self.bind('<FocusIn>', self._focus_in)
        self.bind('<FocusOut>', self._focus_out)
        self._show_placeholder()

    def _show_placeholder(self):
        self._empty = True
        self.configure(foreground='#8a8a8a')
        self.value.set(self._placeholder)

    def _hide_placeholder(self):
        if self._empty:
            self._empty = False
            self.configure(foreground='')
            self.value.set('')

    def _focus_in(self, event):
        self._hide_placeholder()

    def _focus_out(self, event):
        if not self.value.get().strip():
            self._show_placeholder()

    def get_path(self):
        return '' if self._empty else self.value.get().strip().strip('"')

    def set_path(self, path):
        self._empty = False
        self.configure(foreground='')
        self.value.set(str(path))


WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4


class WindowsFileDrop:
    """Accepts folders dropped on the window and on `widgets`, with no tkdnd dependency.

    Tk has no drag-and-drop of its own, so this subclasses the window procedures of the
    top-level window and of the given widgets, and turns WM_DROPFILES into
    (paths, drop point) items in a queue that the Tk loop picks up. The queue keeps Tcl
    calls out of the window procedures.
    """

    def __init__(self, root, widgets=()):
        self.root = root
        self.events = queue.Queue()
        self.procs = {}                     # hwnd -> (old procedure, our procedure)
        if sys.platform != 'win32':
            return
        try:
            import ctypes
            from ctypes import wintypes
            self.ctypes = ctypes
            self.wintypes = wintypes
            self.user32 = ctypes.windll.user32
            self.shell32 = ctypes.windll.shell32

            root.update_idletasks()
            windows = [self.user32.GetParent(root.winfo_id()), root.winfo_id()]
            windows += [widget.winfo_id() for widget in widgets]
            hwnds = []
            for hwnd in windows:
                if hwnd and hwnd not in hwnds:
                    hwnds.append(hwnd)

            self.user32.SetWindowLongPtrW.restype = ctypes.c_void_p
            self.user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            self.user32.CallWindowProcW.restype = ctypes.c_ssize_t
            self.user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT,
                                                    wintypes.WPARAM, wintypes.LPARAM]
            self.user32.DefWindowProcW.restype = ctypes.c_ssize_t
            self.user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                                   wintypes.WPARAM, wintypes.LPARAM]
            self.user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
            self.shell32.DragQueryFileW.restype = wintypes.UINT
            self.shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR,
                                                    wintypes.UINT]
            self.shell32.DragQueryPoint.restype = wintypes.BOOL
            self.shell32.DragQueryPoint.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.POINT)]
            self.shell32.DragFinish.argtypes = [wintypes.HANDLE]

            prototype = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                           wintypes.WPARAM, wintypes.LPARAM)
            self._proc = prototype(self._window_proc)
            for hwnd in hwnds:
                old = self.user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC,
                                                    ctypes.cast(self._proc, ctypes.c_void_p))
                if old:
                    self.shell32.DragAcceptFiles(hwnd, True)
                    self.procs[hwnd] = old
        except (AttributeError, OSError, ValueError):
            self.close()

    def _window_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_DROPFILES:
            paths, x, y = [], 0, 0
            try:
                hdrop = wparam
                count = self.shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                for index in range(count):
                    length = self.shell32.DragQueryFileW(hdrop, index, None, 0)
                    buffer = self.ctypes.create_unicode_buffer(length + 1)
                    self.shell32.DragQueryFileW(hdrop, index, buffer, length + 1)
                    paths.append(buffer.value)
                point = self.wintypes.POINT()
                if self.shell32.DragQueryPoint(hdrop, self.ctypes.byref(point)):
                    self.user32.ClientToScreen(hwnd, self.ctypes.byref(point))
                    x, y = point.x, point.y
            except (OSError, ValueError):
                paths = []
            try:
                self.shell32.DragFinish(wparam)
            except OSError:
                pass
            if paths:
                self.events.put((paths, x, y))
            return 0
        old = self.procs.get(hwnd)
        if old:
            return self.user32.CallWindowProcW(old, hwnd, msg, wparam, lparam)
        return self.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def close(self):
        for hwnd, old in list(self.procs.items()):
            try:
                self.shell32.DragAcceptFiles(hwnd, False)
                self.user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, old)
            except (OSError, ValueError):
                pass
        self.procs.clear()


class ConverterApp:
    def __init__(self, root, ns_path='', ps4_path=''):
        self.root = root
        self.output = None
        root.title('Unicorn Overlord 存档转换器（NS ⇄ PS4）')
        root.minsize(700, 430)
        width, height = 820, 480
        x = max(0, (root.winfo_screenwidth() - width) // 2)
        y = max(0, (root.winfo_screenheight() - height) // 3)
        root.geometry('%dx%d+%d+%d' % (width, height, x, y))

        frame = ttk.Frame(root, padding=(14, 12, 14, 12))
        frame.grid(row=0, column=0, sticky='nsew')
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(4, weight=1)

        ttk.Label(frame, text='先选择或拖放两个存档文件夹（都要有 UCGLOBALDATA.DAT），再点下面的按钮转换。\n'
                             '转换结果会生成在脚本所在文件夹。',
                  justify='left', wraplength=640
                  ).grid(row=0, column=0, columnspan=3, sticky='w', pady=(0, 10))

        ttk.Label(frame, text='NS 存档文件夹').grid(row=1, column=0, sticky='w', padx=(0, 10), pady=4)
        self.ns_entry = PathEntry(frame)
        self.ns_entry.grid(row=1, column=1, sticky='ew', pady=4)
        ttk.Button(frame, text='浏览…', width=8, command=self.choose_ns).grid(row=1, column=2, padx=(8, 0), pady=4)

        ttk.Label(frame, text='PS4 存档文件夹').grid(row=2, column=0, sticky='w', padx=(0, 10), pady=4)
        self.ps4_entry = PathEntry(frame)
        self.ps4_entry.grid(row=2, column=1, sticky='ew', pady=4)
        ttk.Button(frame, text='浏览…', width=8, command=self.choose_ps4).grid(row=2, column=2, padx=(8, 0), pady=4)

        if ns_path:
            self.ns_entry.set_path(ns_path)
        if ps4_path:
            self.ps4_entry.set_path(ps4_path)

        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=3, pady=14)
        ttk.Button(buttons, text='NS to PS4', width=18, command=self.ns_to_ps4).grid(row=0, column=0, padx=8)
        ttk.Button(buttons, text='PS4 to NS', width=18, command=self.ps4_to_ns).grid(row=0, column=1, padx=8)

        log_box = ttk.Frame(frame)
        log_box.grid(row=4, column=0, columnspan=3, sticky='nsew')
        log_box.columnconfigure(0, weight=1)
        log_box.rowconfigure(0, weight=1)
        self.log_text = tk.Text(log_box, height=10, wrap='word', state='disabled',
                                relief='solid', borderwidth=1, padx=6, pady=4)
        self.log_text.grid(row=0, column=0, sticky='nsew')
        scrollbar = ttk.Scrollbar(log_box, orient='vertical', command=self.log_text.yview)
        scrollbar.grid(row=0, column=1, sticky='ns')
        self.log_text.configure(yscrollcommand=scrollbar.set)

        status = ttk.Frame(frame)
        status.grid(row=5, column=0, columnspan=3, sticky='ew', pady=(10, 0))
        self.status = ttk.Label(status, text='就绪')
        self.status.pack(side='left')
        self.open_button = ttk.Button(status, text='打开输出文件夹', command=self.open_output, state='disabled')
        self.open_button.pack(side='right')

        self.drop = WindowsFileDrop(root, (self.ns_entry, self.ps4_entry))
        self.poll_id = root.after(100, self.poll_drops)
        root.protocol('WM_DELETE_WINDOW', self.on_close)

    def choose_ns(self):
        path = filedialog.askdirectory(parent=self.root, title='选择 NS 存档文件夹',
                                       initialdir=self.ns_entry.get_path() or None, mustexist=True)
        if path:
            self.ns_entry.set_path(path)

    def choose_ps4(self):
        path = filedialog.askdirectory(parent=self.root, title='选择 PS4 存档文件夹',
                                       initialdir=self.ps4_entry.get_path() or None, mustexist=True)
        if path:
            self.ps4_entry.set_path(path)

    def poll_drops(self):
        while True:
            try:
                paths, x, y = self.drop.events.get_nowait()
            except queue.Empty:
                break
            self.handle_drop(paths, x, y)
        self.poll_id = self.root.after(100, self.poll_drops)

    def handle_drop(self, paths, x, y):
        folders = [path for path in paths if Path(path).is_dir()]
        if not folders:
            self.fail('只能拖放文件夹，不能拖放文件。')
            return
        if len(folders) > 1:
            for folder in folders:
                self.fill_by_content(folder)
            return
        entry = self.entry_at(x, y)
        if entry is not None:
            entry.set_path(folders[0])
        else:
            self.fill_by_content(folders[0])

    def entry_at(self, x, y):
        widget = self.root.winfo_containing(x, y)
        while widget is not None:
            if widget is self.ns_entry:
                return self.ns_entry
            if widget is self.ps4_entry:
                return self.ps4_entry
            widget = widget.master
        return None

    def fill_by_content(self, folder):
        if switch_files(folder):
            self.ns_entry.set_path(folder)
        elif ps4_files(folder):
            self.ps4_entry.set_path(folder)
        else:
            self.fail('这个文件夹里没有找到 Unicorn Overlord 存档：%s' % folder)

    def on_close(self):
        try:
            self.root.after_cancel(self.poll_id)
        except (tk.TclError, ValueError):
            pass
        self.drop.close()
        self.root.destroy()

    def log(self, message):
        self.log_text.configure(state='normal')
        self.log_text.insert('end', message + '\n')
        self.log_text.see('end')
        self.log_text.configure(state='disabled')

    def set_status(self, message, ok=True):
        self.status.configure(text=message, foreground='#1a7f37' if ok else '#c62828')

    def fail(self, message):
        self.log('错误：' + message)
        self.set_status('失败', ok=False)

    def open_output(self):
        if not self.output or not Path(self.output).is_dir():
            return
        try:
            if sys.platform == 'win32':
                os.startfile(self.output)
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', self.output])
            else:
                subprocess.Popen(['xdg-open', self.output])
        except (AttributeError, OSError) as error:
            self.fail('打不开文件夹：%s' % error)

    def ns_to_ps4(self):
        self.run('ps4')

    def ps4_to_ns(self):
        self.run('ns')

    def run(self, direction):
        ns_path = self.ns_entry.get_path()
        ps4_path = self.ps4_entry.get_path()
        if not ns_path or not ps4_path:
            self.fail('两个路径都要选：NS 存档文件夹和 PS4 存档文件夹。')
            return
        ns_dir, ps4_dir = Path(ns_path), Path(ps4_path)
        for label, path in (('NS', ns_dir), ('PS4', ps4_dir)):
            if not path.exists():
                self.fail('%s 路径不存在：%s' % (label, path))
                return
            if not path.is_dir():
                self.fail('%s 路径不是文件夹：%s' % (label, path))
                return
        if self.log_text.get('1.0', 'end-1c').strip():
            self.log('')
        self.open_button.configure(state='disabled')
        try:
            if direction == 'ps4':
                self.log('■ NS → PS4')
                out, slots, template, has_records = build_ps4(ns_dir, ps4_dir)
                self.log('   存档 %d 个：%s' % (len(slots), '、'.join('%s%d' % (PS4_SAVEDATA, s) for s in slots)))
            else:
                self.log('■ PS4 → NS')
                out, slots, template, has_records = build_ns(ps4_dir, ns_dir)
                self.log('   存档 %d 个：%s' % (len(slots), '、'.join(ns_name(s) for s in slots)))
            self.log('   全局文件模板：%s' % template)
            if not has_records:
                self.log('   注意：源文件夹里没有另一个版本的 UCGLOBALDATA.DAT，通关记录沿用模板')
            self.log('   输出：%s' % out)
        except (ValueError, OSError) as error:
            self.fail(str(error))
            return
        self.output = out
        self.open_button.configure(state='normal')
        self.set_status('完成', ok=True)


def main():
    enable_dpi_awareness()
    args = sys.argv[1:]
    root = tk.Tk()
    ConverterApp(root,
                 ns_path=args[0] if len(args) > 0 else '',
                 ps4_path=args[1] if len(args) > 1 else '')
    root.mainloop()


if __name__ == '__main__':
    main()
