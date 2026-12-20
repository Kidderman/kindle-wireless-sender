# -*- coding: utf-8 -*-
"""Kindle 传书助手 —— 把电子书无线传到 Kindle 的 Windows 桌面小工具

功能：
  · 把 txt / epub / docx 等文件拖进窗口（或添加）→ 自动用 calibre 转成 Kindle 原生支持的 AZW3
  · 一键开启局域网传书服务：Kindle 自带浏览器输入电脑地址即可下载（自动识别本机 IP，不改任何网络设置）
  · 推送模式：Kindle 开着页面，电脑端新加 / 转好的书自动送达
  · 自动监测图书文件夹：放进新书自动加入列表并转换；已经移除的书不会再次上传
  · 按进入时间排序、一键清空、拖拽添加……

开源免费，项目主页：https://github.com/Kidderman/kindle-wireless-sender
"""
import os
import sys
import re
import html
import json
import time
import shutil
import socket
import tempfile
import threading
import subprocess
import functools
import http.server
import urllib.parse

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import customtkinter as ctk
import tkinterdnd2
from tkinterdnd2 import DND_FILES, TkinterDnD

APP_VERSION = "2.0"
HOMEPAGE = "https://github.com/Kidderman/kindle-wireless-sender"

# ---------------------------------------------------------------- 路径（全部自动识别，不写死任何电脑的路径）
def _app_dir():
    if getattr(sys, "frozen", False):          # 打包后的 exe：所在目录
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = _app_dir()


def _default_data_dir():
    """数据目录：文档\\Kindle传书助手（没有“文档”则放用户主目录）"""
    home = os.path.expanduser("~")
    docs = os.path.join(home, "Documents")
    return os.path.join(docs if os.path.isdir(docs) else home, "Kindle传书助手")


DATA_DIR = _default_data_dir()
SHARE_DIR = os.path.join(DATA_DIR, "Kindle传书")                 # 传书文件夹（Kindle 能下载到的书）
BACKUP_DIR = os.path.join(DATA_DIR, "Kindle传书_原始文件")        # 原始文件 / 移除文件的备份
STATE_FILE = os.path.join(DATA_DIR, "kindle_watch_state.json")    # 自动监测记录
BOOKS_META_FILE = os.path.join(DATA_DIR, "kindle_books_meta.json")  # 书籍加入时间记录
# 自动监测的图书文件夹：电脑有 D 盘就用 D:\图书，没有就放在数据目录里的“图书”
WATCH_DIR = r"D:\图书" if os.path.isdir("D:\\") else os.path.join(DATA_DIR, "图书")
PORT = 8000

KINDLE_OK = {".azw3", ".mobi", ".azw", ".pdf"}          # Kindle 可直接打开的格式
CONVERTIBLE = {".txt", ".epub", ".docx", ".html", ".htm", ".rtf", ".odt", ".fb2", ".prc"}
BOOK_EXTS = KINDLE_OK | CONVERTIBLE


def find_calibre():
    """自动寻找转换引擎 calibre 的 ebook-convert（程序目录 / D盘等常见位置 / 已安装的 calibre），不用手动配置"""
    exe = "ebook-convert.exe" if os.name == "nt" else "ebook-convert"
    cands = []
    for base in (APP_DIR, os.path.dirname(APP_DIR), DATA_DIR, os.getcwd()):
        cands += [
            os.path.join(base, "CalibrePortable", "Calibre Portable", "Calibre", exe),
            os.path.join(base, "Calibre Portable", "Calibre", exe),
            os.path.join(base, "Calibre", exe),
            os.path.join(base, exe),
            os.path.join(base, "转换引擎", "Calibre Portable", "Calibre", exe),
        ]
    # 各盘根目录常见的便携版位置（比如 D:\CalibrePortable、D:\Calibre Portable）
    if os.name == "nt":
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            root = f"{letter}:\\"
            if os.path.isdir(root):
                cands.append(os.path.join(root, "CalibrePortable", "Calibre Portable", "Calibre", exe))
                cands.append(os.path.join(root, "Calibre Portable", "Calibre", exe))
    # 正常安装版的默认位置
    if os.name == "nt":
        for pf in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                   os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
            if pf:
                cands.append(os.path.join(pf, "Calibre2", exe))
    w = shutil.which("ebook-convert") or shutil.which(exe)
    if w:
        cands.append(w)
    for c in cands:
        if c and os.path.exists(c):
            return c
    return ""


CALIBRE_CONVERT = find_calibre()


def calibre_path():
    """每次转换前再找一遍：刚装好 calibre 也不用重启软件"""
    global CALIBRE_CONVERT
    if CALIBRE_CONVERT and os.path.exists(CALIBRE_CONVERT):
        return CALIBRE_CONVERT
    CALIBRE_CONVERT = find_calibre()
    return CALIBRE_CONVERT

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

MUTEX_NAME = "Local\\KindleShareApp_SingleInstance"
_mutex_handle = None

# 正在运行的子进程（calibre 转换等）：程序关闭时要一并结束，不留后台进程
CHILD_PROCS_LOCK = threading.Lock()
CHILD_PROCS = set()

# 配色
C_BG = "#EDF1F7"
C_CARD = "#FFFFFF"
C_BORDER = "#DDE5F0"
C_ACCENT = "#2F6FED"
C_ACCENT_HOVER = "#1F5BD8"
C_TEXT = "#1F2937"
C_SUB = "#64748B"
C_GREEN = "#16A34A"
C_RED = "#E5484D"

CSS = """
body { font-family: "Songti SC", "SimSun", serif; line-height: 1.55; }
h1 { text-align: center; font-size: 1.6em; margin: 1em 0 0.2em 0; }
h2 { text-align: center; font-size: 1.35em; margin: 1.2em 0 0.8em 0; page-break-before: always; }
p { text-indent: 2em; margin: 0.25em 0; text-align: justify; }
p.info { text-indent: 0; font-size: 0.9em; color: #444; }
"""

CHAPTER_PATTERNS = [
    re.compile(r"^第\s*[0-9０-９零一二三四五六七八九十百千万两]+\s*[章节回卷部集篇]"),
    re.compile(r"^[一二三四五六七八九十百]+[\s　]+\S"),
    re.compile(r"^chapter\s+\d+", re.IGNORECASE),
]

# 推送状态（HTTP 处理线程与界面线程共享）
PUSH_LOCK = threading.Lock()
PUSH_STATE = {"on": False, "delivered": set()}


# ---------------------------------------------------------------- 工具函数
def detect_encoding(path):
    """读文件头判断编码：utf-8-sig / utf-8 / gb18030"""
    with open(path, "rb") as f:
        b = f.read(65536)
    if b.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    for cut in range(len(b), max(len(b) - 4, 0), -1):
        try:
            b[:cut].decode("utf-8")
            return "utf-8"
        except UnicodeDecodeError:
            continue
    return "gb18030"


def txt_to_html(txt_path, html_path):
    """把 txt 转成带 <h2> 章节标题的 HTML，返回 (章数, 作者)"""
    enc = detect_encoding(txt_path)
    with open(txt_path, "r", encoding=enc, errors="replace") as f:
        raw = f.read()
    raw = raw.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [l.strip() for l in raw.split("\n")]
    stem = os.path.splitext(os.path.basename(txt_path))[0]
    book_title = re.sub(r"\d+改$", "", stem).strip() or stem

    author = "佚名"
    for l in lines[:40]:
        m = re.search(r"作\s*者[:：]\s*([^\s/\\|]+)", l)
        if m:
            author = m.group(1).strip("《》[]()（） ") or author
            break

    chap_re = None
    best = 0
    for pat in CHAPTER_PATTERNS:
        n = sum(1 for l in lines if l and len(l) <= 60 and pat.match(l))
        if n >= 3 and n > best:
            best, chap_re = n, pat
            break

    out = ['<html><head><meta charset="utf-8"><title>%s</title>' % html.escape(book_title)]
    out.append("<style>%s</style></head><body>" % CSS)
    out.append("<h1>%s</h1>" % html.escape(book_title))
    out.append('<p class="info">作者：%s</p>' % html.escape(author))

    nchap = 0
    buf = []

    def flush():
        if buf:
            out.append("\n".join("<p>%s</p>" % html.escape(x) for x in buf))
            buf.clear()

    sep_re = re.compile(r"^[-=*~_—\s]{6,}$")
    for l in lines:
        if not l:
            continue
        if chap_re is not None and len(l) < 60 and chap_re.match(l):
            flush()
            out.append("<h2>%s</h2>" % html.escape(re.sub(r"\s+", " ", l).strip()))
            nchap += 1
        else:
            if sep_re.match(l):
                continue
            buf.append(l)
    flush()
    out.append("</body></html>")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    return nchap, author


def _run_calibre(args, timeout=1800):
    """调用 calibre 转换。用 Popen 启动以便记录进程句柄，程序关闭时可连同子进程树一起结束"""
    exe = calibre_path()
    if not exe:
        return False, "未找到转换引擎 calibre（ebook-convert）"
    try:
        p = subprocess.Popen(
            [exe] + list(args),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception as e:
        return False, str(e)
    with CHILD_PROCS_LOCK:
        CHILD_PROCS.add(p)
    try:
        out, _ = p.communicate(timeout=timeout)
        text = (out or b"").decode("utf-8", "replace")
        tail = text.strip().splitlines()[-1] if text.strip() else ""
        if p.returncode == 0:
            return True, tail
        return False, tail or f"转换失败（退出码 {p.returncode}）"
    except subprocess.TimeoutExpired:
        _kill_proc_tree(p.pid)
        return False, "转换超时"
    except Exception as e:
        _kill_proc_tree(p.pid)
        return False, str(e)
    finally:
        with CHILD_PROCS_LOCK:
            CHILD_PROCS.discard(p)


def convert_to_azw3(src_path):
    """把文件转成同目录同名 .azw3，成功后把原文件移到备份文件夹。返回 (ok, 消息)"""
    folder = os.path.dirname(src_path)
    stem = os.path.splitext(os.path.basename(src_path))[0]
    ext = os.path.splitext(src_path)[1].lower()
    out_path = os.path.join(folder, stem + ".azw3")
    tmp_dir = None
    try:
        if ext == ".txt":
            tmp_dir = tempfile.mkdtemp(prefix="kindle_app_")
            hpath = os.path.join(tmp_dir, "book.html")
            nchap, author = txt_to_html(src_path, hpath)
            title = re.sub(r"\d+改$", "", stem).strip() or stem
            ok, msg = _run_calibre([
                hpath, out_path,
                "--title", title, "--authors", author, "--language", "zh",
                "--output-profile", "kindle_pw3",
                "--chapter", "//h:h2", "--chapter-mark", "pagebreak",
                "--use-auto-toc", "--toc-threshold", "0",
            ])
        else:
            ok, msg = _run_calibre([
                src_path, out_path,
                "--title", stem, "--language", "zh",
                "--output-profile", "kindle_pw3",
            ])
        if ok and os.path.exists(out_path) and os.path.getsize(out_path) > 0:
            os.makedirs(BACKUP_DIR, exist_ok=True)
            try:
                shutil.move(src_path, os.path.join(BACKUP_DIR, os.path.basename(src_path)))
            except Exception:
                pass
            if ext == ".txt":
                return True, f"已转换（{nchap} 章）"
            return True, "已转换"
        if os.path.exists(out_path) and os.path.getsize(out_path) == 0:
            os.remove(out_path)
        return False, msg or "转换失败"
    except Exception as e:
        return False, str(e)
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


def get_lan_ip():
    """自动识别本机当前的局域网 IP（只读取，不修改电脑的任何网络设置）。
    原理：让系统按路由表选出访问外网时会用的那块网卡，取它的地址；UDP connect 不会真的发包。"""
    targets = [("223.5.5.5", 80), ("8.8.8.8", 80), ("114.114.114.114", 80), ("10.255.255.255", 1)]
    for host, port in targets:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.settimeout(0.5)
            s.connect((host, port))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127.") and ip != "0.0.0.0":
                return ip
        except Exception:
            pass
        finally:
            s.close()
    # 兜底：主机名解析
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def pid_on_port(port):
    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"],
            capture_output=True, text=True, creationflags=CREATE_NO_WINDOW, timeout=10,
        ).stdout
        for line in out.splitlines():
            p = line.split()
            if len(p) >= 5 and p[0].upper() == "TCP" and p[1].endswith(f":{port}") and p[3].upper() == "LISTENING":
                return int(p[4])
    except Exception:
        pass
    return None


def process_name(pid):
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, creationflags=CREATE_NO_WINDOW, timeout=10,
        ).stdout
        m = re.match(r'"([^"]+)"', out.strip())
        return m.group(1) if m else ""
    except Exception:
        return ""


def _fmt_size(n):
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    return f"{max(1, n // 1024)} KB"


def _kill_proc_tree(pid):
    """结束进程及其全部子进程（calibre 的 ebook-convert 会再派生工作进程）"""
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=10)
    except Exception:
        pass


def kill_child_procs():
    """结束所有由本程序启动的子进程（转换进程树），程序关闭时调用"""
    with CHILD_PROCS_LOCK:
        procs = list(CHILD_PROCS)
    for p in procs:
        _kill_proc_tree(p.pid)
        try:
            p.kill()
        except Exception:
            pass
    with CHILD_PROCS_LOCK:
        CHILD_PROCS.clear()


def cleanup_temp_dirs():
    """清理上次异常退出（如被强制结束）可能残留在临时目录里的转换中间文件"""
    try:
        tmp = tempfile.gettempdir()
        for fn in os.listdir(tmp):
            if fn.startswith("kindle_app_"):
                shutil.rmtree(os.path.join(tmp, fn), ignore_errors=True)
    except Exception:
        pass


def acquire_single_instance():
    """只允许运行一个程序实例（Windows 命名互斥量），避免两个窗口同时监测/抢端口"""
    global _mutex_handle
    if os.name != "nt":
        return True
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        _mutex_handle = k32.CreateMutexW(None, False, MUTEX_NAME)
        return ctypes.get_last_error() != 183          # ERROR_ALREADY_EXISTS
    except Exception:
        return True


def _activate_existing_window():
    """已有实例在运行时，把它的窗口调到最前面"""
    try:
        import ctypes
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.FindWindowW.restype = ctypes.c_void_p
        u32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        u32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        hwnd = u32.FindWindowW(None, "Kindle 传书助手")
        if hwnd:
            u32.ShowWindow(hwnd, 9)                    # SW_RESTORE
            u32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def dir_files():
    out = []
    try:
        for fn in os.listdir(SHARE_DIR):
            p = os.path.join(SHARE_DIR, fn)
            if os.path.isfile(p) and not fn.startswith("."):
                out.append((fn, os.path.getsize(p)))
    except FileNotFoundError:
        pass
    return out


# ---------------------------------------------------------------- HTTP 处理
LISTING_BASE = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kindle 传书</title>
<style>
body{font-family:sans-serif;margin:0;padding:18px;background:#ffffff;color:#111;}
h1{font-size:27px;margin:0 0 4px 0;}
.sub{font-size:15px;color:#555;margin-bottom:10px;}
ul{list-style:none;padding:0;margin:0;}
li{border-bottom:1px solid #bbb;padding:15px 2px;font-size:21px;overflow:hidden;}
li a{color:#0b4bd6;text-decoration:none;font-weight:bold;}
.sz{float:right;color:#666;font-size:15px;padding-top:5px;}
#pushmsg{background:#eef4ff;border:2px solid #2f6fed;border-radius:10px;padding:12px 14px;font-size:19px;margin:10px 0 14px 0;}
.foot{margin-top:22px;font-size:17px;}
.foot a{color:#0b4bd6;text-decoration:none;}
</style></head><body>
<h1>Kindle 传书</h1>
<div class="sub">%(sub)s</div>
%(pushbox)s
<ul>%(rows)s</ul>
<div class="foot"><a href="/">↻ 刷新列表</a></div>
%(script)s
</body></html>"""

PUSH_BOX = '<div id="pushmsg">⏳ 推送模式已开启，等待电脑端发来新书…</div><iframe id="dlf" style="display:none"></iframe>'

PUSH_SCRIPT = """<script>
function _xhr(u,cb){try{var x=new XMLHttpRequest();x.open("GET",u,true);x.onreadystatechange=function(){if(x.readyState==4&&x.status==200)cb(x.responseText);};x.send();}catch(e){}}
var _busy=false;
function _poll(){
  if(_busy) return;
  _xhr("/api/pending",function(t){
    var a=[]; try{a=JSON.parse(t);}catch(e){}
    if(a && a.length){
      _busy=true;
      var f=a[0];
      var el=document.getElementById("pushmsg");
      if(el) el.innerHTML="📥 收到新书：<b>"+f.name+"</b>，正在发送到 Kindle…";
      document.getElementById("dlf").src="/"+encodeURIComponent(f.name);
      setTimeout(function(){
        _xhr("/api/ack?name="+encodeURIComponent(f.name),function(){
          if(el) el.innerHTML="✅ 已送达：<b>"+f.name+"</b>　（有新书会继续自动接收）";
          setTimeout(function(){_busy=false;}, 5000);
        });
      }, 1000);
    }
  });
}
setInterval(_poll, 3000); _poll();
</script>"""


def build_listing_page():
    with PUSH_LOCK:
        push_on = PUSH_STATE["on"]
    files = dir_files()
    files.sort(key=lambda x: (-x[1], x[0].lower()))
    rows = "".join(
        '<li><span class="sz">%s</span><a href="/%s">%s</a></li>'
        % (_fmt_size(sz), urllib.parse.quote(fn), html.escape(fn))
        for fn, sz in files
    ) or '<li style="color:#777">（文件夹里还没有书）</li>'
    if push_on:
        sub = "推送模式已开启：电脑端添加新书后，会自动送达到这台 Kindle"
        pushbox = PUSH_BOX
        script = PUSH_SCRIPT
    else:
        sub = "点书名即可下载到 Kindle 书库"
        pushbox = ""
        script = ""
    return LISTING_BASE % {"sub": sub, "pushbox": pushbox, "rows": rows, "script": script}


class KindleHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = False      # 独占绑定 8000 端口：程序关掉端口即释放，也不会被重复绑定
    daemon_threads = True


class KindleHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body, ctype="text/html; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            self._send(build_listing_page())
            return
        if path == "/api/pending":
            with PUSH_LOCK:
                on = PUSH_STATE["on"]
                delivered = set(PUSH_STATE["delivered"])
            items = []
            if on:
                for fn, sz in sorted(dir_files()):
                    # 只推 Kindle 能直接打开的文件（azw3/mobi/pdf 等）
                    if fn not in delivered and os.path.splitext(fn)[1].lower() in KINDLE_OK:
                        items.append({"name": fn, "size": sz})
            self._send(json.dumps(items, ensure_ascii=False), "application/json; charset=utf-8")
            return
        if path == "/api/ack":
            qs = urllib.parse.parse_qs(parsed.query)
            name = (qs.get("name") or [""])[0]
            if name:
                with PUSH_LOCK:
                    PUSH_STATE["delivered"].add(name)
            self._send("ok", "text/plain; charset=utf-8")
            return
        super().do_GET()


# ---------------------------------------------------------------- 界面
class App:
    def __init__(self, root: ctk.CTk):
        self.root = root
        self.httpd = None
        self.http_thread = None
        self.busy = False
        self._closing = threading.Event()      # 关闭标志：后台线程看到后立即停手
        self.ip = get_lan_ip()

        os.makedirs(DATA_DIR, exist_ok=True)
        os.makedirs(SHARE_DIR, exist_ok=True)
        os.makedirs(WATCH_DIR, exist_ok=True)

        self.auto_lock = threading.Lock()
        self.auto_state = self._load_state()   # {文件名: 大小} 已自动上传/已移除记录（持久化）
        self.book_time = self._load_meta()     # {文件名: 时间戳} 进入软件（传书列表）的时间
        self.watch_enabled = True
        self._watch_seen = {}
        self._watch_stop = threading.Event()
        self.conv_pending = []

        ctk.set_appearance_mode("light")
        root.title("Kindle 传书助手")
        root.configure(fg_color=C_BG)

        F = "Microsoft YaHei UI"
        px = root.winfo_fpixels("1i") / 96.0  # 屏幕缩放倍数（100% = 1，200% = 2）

        def font(size=13, weight="normal"):
            return ctk.CTkFont(family=F, size=size, weight=weight)

        # ---------- 顶栏 ----------
        header = ctk.CTkFrame(root, fg_color=C_ACCENT, corner_radius=16, height=74)
        header.pack(fill="x", padx=16, pady=(14, 8))
        header.pack_propagate(False)
        ctk.CTkLabel(header, text="Kindle 传书助手", font=font(20, "bold"),
                     text_color="white").pack(side="left", padx=22)
        ctk.CTkLabel(header, text=f"把书无线传到 Kindle · v{APP_VERSION}", font=font(12),
                     text_color="#DCE7FF").pack(side="right", padx=22)

        # ---------- 卡片 1：文件列表 ----------
        self.card1 = ctk.CTkFrame(root, fg_color=C_CARD, corner_radius=16,
                                  border_width=1, border_color=C_BORDER)
        self.card1.pack(fill="both", expand=True, padx=16, pady=6)

        title_row = ctk.CTkFrame(self.card1, fg_color="transparent")
        title_row.pack(fill="x", padx=16, pady=(12, 4))
        ctk.CTkLabel(title_row, text="① 传书文件", font=font(14, "bold"),
                     text_color=C_TEXT).pack(side="left")
        self.lbl_count = ctk.CTkLabel(title_row, text="", font=font(11), text_color=C_SUB)
        self.lbl_count.pack(side="right")

        # ttk Treeview 套一层现代样式
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Kindle.Treeview", background="#FFFFFF", fieldbackground="#FFFFFF",
                        foreground=C_TEXT, rowheight=int(24 * px), font=(F, 10), borderwidth=0)
        style.configure("Kindle.Treeview.Heading", background="#F2F6FC", foreground="#475569",
                        font=(F, 10, "bold"), relief="flat", borderwidth=0, padding=int(4 * px))
        style.map("Kindle.Treeview", background=[("selected", "#DCE8FF")],
                  foreground=[("selected", "#0B3B9E")])

        self.tree_wrap = tk.Frame(self.card1, bg="#FFFFFF", highlightthickness=1,
                                  highlightbackground="#E8EEF7")
        self.tree_wrap.pack(fill="both", expand=True, padx=16, pady=(4, 8))
        cols = ("name", "time", "size", "status")
        self.tree = ttk.Treeview(self.tree_wrap, columns=cols, show="headings",
                                 selectmode="extended", style="Kindle.Treeview", height=10)
        self.tree.heading("name", text="文件名", anchor="w")
        self.tree.heading("time", text="加入时间", anchor="w")
        self.tree.heading("size", text="大小", anchor="e")
        self.tree.heading("status", text="状态", anchor="w")
        self.tree.column("name", width=int(200 * px), anchor="w")
        self.tree.column("time", width=int(132 * px), anchor="w")
        self.tree.column("size", width=int(68 * px), anchor="e")
        self.tree.column("status", width=int(118 * px), anchor="w")
        vsb = ttk.Scrollbar(self.tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.tag_configure("ready", foreground="#15803D")
        self.tree.tag_configure("todo", foreground="#C2410C")
        self.tree.tag_configure("busy", foreground=C_ACCENT)

        # 按钮行
        btn_row = ctk.CTkFrame(self.card1, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 14))
        self.btn_add = ctk.CTkButton(btn_row, text="＋ 添加文件", font=font(12, "bold"),
                                     height=38, corner_radius=10, width=106,
                                     fg_color=C_ACCENT, hover_color=C_ACCENT_HOVER,
                                     command=self.add_files)
        self.btn_add.pack(side="left")
        self.btn_conv = ctk.CTkButton(btn_row, text="⚡ 批量转换格式", font=font(12, "bold"),
                                      height=38, corner_radius=10, width=138,
                                      fg_color="#EAF0FB", hover_color="#D8E4FA",
                                      text_color="#1E3A8A", command=self.convert_all)
        self.btn_conv.pack(side="left", padx=(8, 0))
        self.btn_del = ctk.CTkButton(btn_row, text="移除选中", font=font(12),
                                     height=38, corner_radius=10, width=86,
                                     fg_color="#F1F5F9", hover_color="#E2E8F0",
                                     text_color="#475569", command=self.remove_selected)
        self.btn_del.pack(side="left", padx=(8, 0))
        self.btn_clear = ctk.CTkButton(btn_row, text="🗑 一键清空", font=font(12),
                                       height=38, corner_radius=10, width=104,
                                       fg_color="#FDECEC", hover_color="#FADADA",
                                       text_color="#B42318", command=self.clear_all)
        self.btn_clear.pack(side="left", padx=(8, 0))
        self.btn_open = ctk.CTkButton(btn_row, text="📂 打开文件夹", font=font(12),
                                      height=38, corner_radius=10, width=112,
                                      fg_color="#F1F5F9", hover_color="#E2E8F0",
                                      text_color="#475569", command=self.open_folder)
        self.btn_open.pack(side="right")

        # ---------- 卡片 2：传书服务 ----------
        card2 = ctk.CTkFrame(root, fg_color=C_CARD, corner_radius=16,
                             border_width=1, border_color=C_BORDER)
        card2.pack(fill="x", padx=16, pady=6)

        c2_top = ctk.CTkFrame(card2, fg_color="transparent")
        c2_top.pack(fill="x", padx=16, pady=(12, 2))
        ctk.CTkLabel(c2_top, text="② 传书服务", font=font(14, "bold"),
                     text_color=C_TEXT).pack(side="left")
        self.lbl_state = ctk.CTkLabel(c2_top, text="● 未开启", font=font(11, "bold"),
                                      text_color="#64748B", fg_color="#F1F5F9",
                                      corner_radius=10, padx=10, pady=2)
        self.lbl_state.pack(side="left", padx=(12, 0))

        c2_url = ctk.CTkFrame(card2, fg_color="transparent")
        c2_url.pack(fill="x", padx=16, pady=(4, 2))
        self.lbl_url = ctk.CTkLabel(c2_url, text=f"http://{self.ip}:{PORT}",
                                    font=ctk.CTkFont(family="Consolas", size=24, weight="bold"),
                                    text_color="#1A3F8F")
        self.lbl_url.pack(side="left")
        self.btn_copy = ctk.CTkButton(c2_url, text="复制地址", font=font(11), width=84, height=30,
                                      corner_radius=8, fg_color="#EAF0FB", hover_color="#D8E4FA",
                                      text_color="#1E3A8A", command=self.copy_url)
        self.btn_copy.pack(side="left", padx=12)

        c2_btn = ctk.CTkFrame(card2, fg_color="transparent")
        c2_btn.pack(fill="x", padx=16, pady=(6, 4))
        self.btn_share = ctk.CTkButton(c2_btn, text="🚀 一键传书", font=font(15, "bold"),
                                       height=48, width=190, corner_radius=12,
                                       fg_color=C_ACCENT, hover_color=C_ACCENT_HOVER,
                                       command=self.toggle_server)
        self.btn_share.pack(side="left")
        ctk.CTkLabel(c2_btn, text="Kindle 浏览器输入上面地址 → 点书名下载",
                     font=font(10), text_color=C_SUB).pack(side="left", padx=14)

        sep = ctk.CTkFrame(card2, fg_color="#E8EEF7", height=1)
        sep.pack(fill="x", padx=16, pady=(6, 2))

        # 推送模式
        c2_push = ctk.CTkFrame(card2, fg_color="transparent")
        c2_push.pack(fill="x", padx=16, pady=(4, 12))
        self.var_push = tk.BooleanVar(value=False)
        self.sw_push = ctk.CTkSwitch(c2_push, text="📡 推送模式（新书自动送达）",
                                     variable=self.var_push, command=self.on_push_toggle,
                                     font=font(12, "bold"), progress_color=C_ACCENT,
                                     text_color=C_TEXT, switch_width=46, switch_height=24)
        self.sw_push.pack(side="left")
        ctk.CTkLabel(c2_push, text="开启后 Kindle 保持打开上面页面，电脑端新加/转换好的书会自动送达",
                     font=font(10), text_color=C_SUB).pack(side="left", padx=14)

        # ---------- 卡片 3：自动监测 ----------
        card3 = ctk.CTkFrame(root, fg_color=C_CARD, corner_radius=16,
                             border_width=1, border_color=C_BORDER)
        card3.pack(fill="x", padx=16, pady=6)

        c3_top = ctk.CTkFrame(card3, fg_color="transparent")
        c3_top.pack(fill="x", padx=16, pady=(12, 2))
        ctk.CTkLabel(c3_top, text="③ 自动监测", font=font(14, "bold"),
                     text_color=C_TEXT).pack(side="left")
        self.var_watch = tk.BooleanVar(value=True)
        self.sw_watch = ctk.CTkSwitch(c3_top, text=f"监测 {WATCH_DIR} 文件夹", variable=self.var_watch,
                                      command=self.on_watch_toggle, font=font(12, "bold"),
                                      progress_color=C_ACCENT, text_color=C_TEXT,
                                      switch_width=46, switch_height=24)
        self.sw_watch.pack(side="left", padx=(14, 0))
        self.btn_watch_open = ctk.CTkButton(c3_top, text="📂 打开监测文件夹", font=font(11),
                                            width=128, height=30, corner_radius=8,
                                            fg_color="#F1F5F9", hover_color="#E2E8F0",
                                            text_color="#475569", command=self.open_watch_folder)
        self.btn_watch_open.pack(side="right")
        ctk.CTkLabel(card3, text=f"把书放进 {WATCH_DIR} 文件夹 → 自动加入传书列表并转换格式；已经移除的书不会再次上传",
                     font=font(10), text_color=C_SUB).pack(anchor="w", padx=16, pady=(2, 12))

        # ---------- 底部状态栏 ----------
        self.lbl_msg = ctk.CTkLabel(root, text="就绪", anchor="w", font=font(10),
                                    text_color=C_SUB, height=24)
        self.lbl_msg.pack(fill="x", padx=20, pady=(0, 8))

        self.refresh_list()
        self._setup_dnd()
        threading.Thread(target=self._watch_loop, daemon=True).start()
        # 启动时就已在列表里但还没转格式的书（比如上次转换被中断）→ 自动继续转
        todo = [fn for fn, _ in dir_files() if self.file_status(fn)[0].startswith("待转换")]
        if todo:
            self._start_convert(todo, manual=False)

        root.update_idletasks()
        req_w = int(root.winfo_reqwidth() / px)
        req_h = int(root.winfo_reqheight() / px)
        sw, sh = int(root.winfo_screenwidth() / px), int(root.winfo_screenheight() / px)
        w = min(max(540, req_w + 24), sw - 40)
        h = min(req_h + 16, sh - 60)
        x, y = max(0, (sw - w) // 2), max(0, (sh - h) // 2)
        root.geometry(f"{w}x{h}+{x}+{y}")
        root.minsize(w, h)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    def set_msg(self, s):
        self.lbl_msg.configure(text=s)

    def _post(self, fn):
        """从后台线程往界面投递回调；程序已关闭则直接丢弃，避免操作已销毁的窗口"""
        if self._closing.is_set():
            return
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    # ---------------- 拖拽 ----------------
    def _setup_dnd(self):
        try:
            TkinterDnD._require(self.root)
        except Exception as e:
            self.set_msg(f"拖拽组件加载失败：{e}")
            return
        for w in (self.tree, self.tree_wrap, self.card1):
            try:
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                pass

    def _on_drop(self, event):
        try:
            paths = list(self.root.tk.splitlist(event.data))
        except Exception:
            paths = [str(event.data)]
        files = []
        for p in paths:
            p = str(p).strip()
            if p.startswith("{") and p.endswith("}"):
                p = p[1:-1]
            if os.path.isdir(p):
                try:
                    for fn in os.listdir(p):
                        fp = os.path.join(p, fn)
                        if os.path.isfile(fp) and os.path.splitext(fn)[1].lower() in BOOK_EXTS:
                            files.append(fp)
                except OSError:
                    pass
            elif os.path.isfile(p):
                files.append(p)
        if files:
            self.add_paths(files, from_drag=True)
        try:
            return event.action
        except Exception:
            return "copy"

    # ---------------- 文件列表 ----------------
    @staticmethod
    def file_status(fn):
        ext = os.path.splitext(fn)[1].lower()
        if ext in KINDLE_OK:
            return "✓ 可直接传", "ready"
        if ext == ".txt":
            return "待转换 (txt)", "todo"
        if ext in CONVERTIBLE:
            return f"待转换 ({ext[1:]})", "todo"
        return "未知格式", "todo"

    @staticmethod
    def _fmt_time(ts):
        try:
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
        except Exception:
            return ""

    def _load_meta(self):
        try:
            with open(BOOKS_META_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            return {str(k): float(v) for k, v in d.get("books", {}).items()}
        except Exception:
            return {}

    def _save_meta(self):
        try:
            with self.auto_lock:
                d = {"books": dict(self.book_time)}
            with open(BOOKS_META_FILE, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _sync_book_times(self, files):
        """给没有记录的老书补上加入时间（用文件修改时间），并清掉已不在列表里的记录"""
        changed = False
        names = {fn for fn, _ in files}
        with self.auto_lock:
            for fn, _ in files:
                if fn not in self.book_time:
                    try:
                        self.book_time[fn] = os.path.getmtime(os.path.join(SHARE_DIR, fn))
                    except OSError:
                        self.book_time[fn] = time.time()
                    changed = True
            for fn in list(self.book_time):
                if fn not in names:
                    self.book_time.pop(fn, None)
                    changed = True
        if changed:
            self._save_meta()

    def refresh_list(self, status_override=None):
        status_override = status_override or {}
        sel = set(self.tree.selection())
        for i in self.tree.get_children():
            self.tree.delete(i)
        files = dir_files()
        self._sync_book_times(files)
        with self.auto_lock:
            times = {fn: self.book_time.get(fn, 0) for fn, _ in files}
        # 按进入软件的时间排序：先进入的排最上面
        files.sort(key=lambda x: (times.get(x[0], 0), x[0].lower()))
        for fn, size in files:
            st, tag = self.file_status(fn)
            if fn in status_override:
                st = status_override[fn]
            self.tree.insert("", "end", iid=fn,
                             values=(fn, self._fmt_time(times.get(fn) or time.time()), _fmt_size(size), st),
                             tags=(tag,))
        for iid in sel:
            if self.tree.exists(iid):
                self.tree.selection_add(iid)
        self.lbl_count.configure(text=f"共 {len(files)} 个文件 · 拖入文件自动加入并转换")

    def add_files(self):
        if self.busy:
            return
        paths = filedialog.askopenfilenames(
            title="选择要传到 Kindle 的书（可多选）",
            filetypes=[
                ("电子书文件", "*.txt *.epub *.mobi *.azw *.azw3 *.pdf *.docx *.html *.htm *.rtf *.odt *.fb2"),
                ("所有文件", "*.*"),
            ],
        )
        if paths:
            self.add_paths(list(paths))

    def add_paths(self, paths, from_drag=False):
        """把一批文件复制进传书文件夹（供添加按钮 / 拖拽共用），记录加入时间，并自动转换格式"""
        added, skipped = 0, 0
        for src in paths:
            try:
                base = os.path.basename(src)
                dst = os.path.join(SHARE_DIR, base)
                if os.path.abspath(src) == os.path.abspath(dst):
                    added += 1
                    continue
                if os.path.exists(dst):
                    if os.path.getsize(dst) == os.path.getsize(src):
                        skipped += 1
                        continue
                    stem, ext = os.path.splitext(base)
                    dst = os.path.join(SHARE_DIR, f"{stem}_{int(time.time())}{ext}")
                shutil.copy2(src, dst)
                new_name = os.path.basename(dst)
                with self.auto_lock:
                    self.book_time[new_name] = time.time()     # 进入软件的时间（排序依据）
                # 来源正好是监测文件夹的话，记进状态，避免移除后被监测又重新加回
                try:
                    if os.path.abspath(os.path.dirname(src)) == os.path.abspath(WATCH_DIR):
                        with self.auto_lock:
                            self.auto_state[base] = os.path.getsize(src)
                        self._save_state()
                except Exception:
                    pass
                added += 1
            except Exception as e:
                messagebox.showerror("添加失败", f"{os.path.basename(src)}\n{e}")
        self._save_meta()
        self.refresh_list()
        # 新进来的书自动转换格式（txt/epub 等 → azw3），不用再手动点按钮
        conv = [fn for fn, _ in dir_files() if self.file_status(fn)[0].startswith("待转换")]
        tip = "已添加 %d 个文件" % added
        if skipped:
            tip += "（%d 个已存在，跳过）" % skipped
        if conv:
            tip += f"，正在自动转换 {len(conv)} 个文件…"
        else:
            tip += "。"
            if self.var_push.get():
                tip += "推送模式已开启：Kindle 页面开着就会自动收到。"
            elif added:
                tip += "Kindle 可直接打开，点「一键传书」即可下载。"
        self.set_msg(tip)
        if conv:
            self._start_convert(conv, manual=False)

    def _move_to_backup(self, p, fn):
        """把传书文件夹里的文件移到备份文件夹（重名时自动加时间后缀，不覆盖旧备份）"""
        os.makedirs(BACKUP_DIR, exist_ok=True)
        dst = os.path.join(BACKUP_DIR, fn)
        if os.path.exists(dst):
            stem, ext = os.path.splitext(fn)
            dst = os.path.join(BACKUP_DIR, f"{stem}_{int(time.time())}{ext}")
        shutil.move(p, dst)

    def remove_selected(self):
        if self.busy:
            return
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("提示", "先在列表里选中要移除的文件")
            return
        if not messagebox.askyesno("确认移除", f"把选中的 {len(sel)} 个文件移出传书文件夹？\n（文件会移到备份文件夹，不会丢）"):
            return
        os.makedirs(BACKUP_DIR, exist_ok=True)
        for fn in sel:
            p = os.path.join(SHARE_DIR, fn)
            if os.path.isfile(p):
                try:
                    sz = os.path.getsize(p)
                except OSError:
                    sz = -1
                with self.auto_lock:
                    self.auto_state.setdefault(fn, sz)   # 记下来：以后不再自动上传
                    self.book_time.pop(fn, None)
                try:
                    self._move_to_backup(p, fn)
                except Exception:
                    os.remove(p)
            with PUSH_LOCK:
                PUSH_STATE["delivered"].add(fn)
        self._save_state()
        self._save_meta()
        self.refresh_list()
        self.set_msg(f"已移除 {len(sel)} 个文件（以后监测到同名书也不会再自动上传）")

    def clear_all(self):
        """一键清空：把列表里的书全部移出传书文件夹（移到备份文件夹，不会丢）"""
        if self.busy:
            return
        files = dir_files()
        if not files:
            messagebox.showinfo("提示", "传书列表已经是空的")
            return
        if not messagebox.askyesno("确认清空", f"把列表里的 {len(files)} 本书全部清空？\n（文件会移到备份文件夹，不会丢）"):
            return
        os.makedirs(BACKUP_DIR, exist_ok=True)
        n = 0
        for fn, _ in files:
            p = os.path.join(SHARE_DIR, fn)
            try:
                sz = os.path.getsize(p)
            except OSError:
                sz = -1
            with self.auto_lock:
                self.auto_state.setdefault(fn, sz)       # 记下来：监测到的书清空后也不会再自动上传
                self.book_time.pop(fn, None)
            try:
                self._move_to_backup(p, fn)
            except Exception:
                try:
                    os.remove(p)
                except Exception:
                    continue
            with PUSH_LOCK:
                PUSH_STATE["delivered"].add(fn)
            n += 1
        self._save_state()
        self._save_meta()
        self.refresh_list()
        self.set_msg(f"已清空 {n} 个文件（已移到备份文件夹；监测文件夹里同名书也不会再自动上传）")

    def open_folder(self):
        try:
            os.startfile(SHARE_DIR)
        except Exception as e:
            messagebox.showerror("打开失败", str(e))

    def open_watch_folder(self):
        try:
            os.makedirs(WATCH_DIR, exist_ok=True)
            os.startfile(WATCH_DIR)
        except Exception as e:
            messagebox.showerror("打开失败", str(e))

    # ---------------- 批量转换 ----------------
    def convert_all(self):
        if self.busy:
            return
        todo = [fn for fn, _ in dir_files() if self.file_status(fn)[0].startswith("待转换")]
        if not todo:
            messagebox.showinfo("提示", "没有需要转换的文件（列表里都是 Kindle 可直接用的 azw3 / mobi / pdf）")
            return
        self._start_convert(todo, manual=True)

    def _show_calibre_hint(self):
        """缺少转换引擎时的提示（每次运行只弹一次）"""
        self.set_msg("✗ 未找到转换引擎 calibre：azw3/mobi/pdf 可直接传；txt/epub 等需先安装 calibre 才能自动转换")
        if getattr(self, "_calibre_hint_shown", False):
            return
        self._calibre_hint_shown = True
        messagebox.showwarning(
            "缺少转换引擎 calibre",
            "要把 txt / epub / docx 等格式自动转成 Kindle 专用的 AZW3，需要免费的转换引擎 calibre。\n\n"
            "装好后把 CalibrePortable 文件夹放在本程序旁边即可，软件会自动识别，无需任何设置。\n\n"
            "① 快捷方式：双击程序文件夹里的「工具 → 下载转换引擎(calibre).bat」按提示操作\n"
            "② 或到官网下载便携版：https://calibre-ebook.com/download_portable\n\n"
            "（azw3 / mobi / pdf 格式的书不受影响，可以直接传）")

    def _start_convert(self, todo, manual=False):
        if not todo:
            return
        if not calibre_path():
            self._show_calibre_hint()
            return
        if self.busy:
            for f in todo:
                if f not in self.conv_pending:
                    self.conv_pending.append(f)
            return
        self.busy = True
        self.btn_conv.configure(state="disabled", text="转换中…")
        self.btn_add.configure(state="disabled")
        threading.Thread(target=self._convert_worker, args=(todo, manual), daemon=True).start()

    def _convert_worker(self, todo, manual):
        total = len(todo)
        okn = 0
        for idx, fn in enumerate(todo, 1):
            if self._closing.is_set():
                return
            p = os.path.join(SHARE_DIR, fn)
            self._post(lambda f=fn, i=idx: (self._set_row(f, "转换中…"), self.set_msg(f"({i}/{total}) 正在转换 {f} …")))
            ok, msg = convert_to_azw3(p)
            if self._closing.is_set():
                return
            if ok:
                okn += 1
            self._post(lambda f=fn, o=ok, m=msg: self._after_one(f, o, m))
        self._post(lambda: self._convert_done(okn, total, manual))

    def _after_one(self, fn, ok, msg):
        if ok:
            # 转换成功后文件名变成 xxx.azw3：把原书的加入时间带过去，排序位置保持不变
            new_fn = os.path.splitext(fn)[0] + ".azw3"
            if new_fn != fn:
                with self.auto_lock:
                    t = self.book_time.pop(fn, None)
                    if t is not None and new_fn not in self.book_time:
                        self.book_time[new_fn] = t
                self._save_meta()
        self.refresh_list()
        self.set_msg(f"{fn}：{'✓ ' if ok else '✗ '}{msg}")

    def _set_row(self, fn, text):
        if self.tree.exists(fn):
            vals = list(self.tree.item(fn, "values"))
            vals[3] = text
            self.tree.item(fn, values=vals, tags=("busy",))

    def _convert_done(self, okn, total, manual):
        if self._closing.is_set():
            return
        self.busy = False
        self.btn_conv.configure(state="normal", text="⚡ 批量转换格式")
        self.btn_add.configure(state="normal")
        self.refresh_list()
        self.set_msg(f"转换完成：成功 {okn} / {total} 本")
        if manual and not self._closing.is_set():
            messagebox.showinfo("转换完成", f"成功 {okn} / {total} 本\n\n现在可以点「🚀 一键传书」了。")
        # 转换期间又有新书进来 → 继续排队转换
        if self.conv_pending:
            nxt = self.conv_pending[:]
            self.conv_pending.clear()
            self._start_convert(nxt, manual=False)

    # ---------------- 自动监测 ----------------
    def _load_state(self):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            return {str(k): int(v) for k, v in d.get("auto", {}).items()}
        except Exception:
            return {}

    def _save_state(self):
        try:
            with self.auto_lock:
                d = {"auto": dict(self.auto_state)}
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def on_watch_toggle(self):
        self.watch_enabled = bool(self.var_watch.get())
        self._watch_seen.clear()
        if self.watch_enabled:
            self.set_msg(f"自动监测已开启：往 {WATCH_DIR} 里放新书会自动加入列表")
        else:
            self.set_msg("自动监测已关闭")

    def _watch_loop(self):
        ticks = 0
        while not self._watch_stop.is_set():
            ticks += 1
            try:
                if self.watch_enabled:
                    self._scan_watch()
            except Exception:
                pass
            # 每 10 秒自动重新识别一次本机 IP：换了网络 / 路由器重新分配地址后，界面上的地址自动跟着变
            if ticks % 5 == 0:
                try:
                    ip = get_lan_ip()
                    if ip and ip != self.ip:
                        self.ip = ip
                        self._post(self._refresh_ip_label)
                except Exception:
                    pass
            self._watch_stop.wait(2.0)

    def _refresh_ip_label(self):
        if self._closing.is_set():
            return
        self.lbl_url.configure(text=f"http://{self.ip}:{PORT}")
        if self.httpd is not None:
            self.set_msg(f"检测到本机 IP 已变为 {self.ip}，传书地址已自动更新为 http://{self.ip}:{PORT}")

    def _scan_watch(self):
        try:
            entries = []
            for fn in os.listdir(WATCH_DIR):
                fp = os.path.join(WATCH_DIR, fn)
                if os.path.isfile(fp) and os.path.splitext(fn)[1].lower() in BOOK_EXTS:
                    try:
                        entries.append((fn, fp, os.path.getsize(fp)))
                    except OSError:
                        pass
        except FileNotFoundError:
            return
        names = {fn for fn, _, _ in entries}
        for k in list(self._watch_seen):
            if k not in names:
                self._watch_seen.pop(k, None)

        new_files, changed = [], False
        for fn, fp, size in entries:
            with self.auto_lock:
                rec = self.auto_state.get(fn)
            if rec == size:
                continue                                   # 已处理过（含已移除的）→ 不再上传
            if self._watch_seen.get(fn) != size:
                self._watch_seen[fn] = size                # 等下一轮确认文件写完
                continue
            dst = os.path.join(SHARE_DIR, fn)
            if os.path.exists(dst):
                with self.auto_lock:
                    self.auto_state[fn] = size
                changed = True
                continue
            try:
                shutil.copy2(fp, dst)
            except Exception:
                continue
            with self.auto_lock:
                self.auto_state[fn] = size
                self.book_time[fn] = time.time()           # 进入软件的时间（排序依据）
            changed = True
            new_files.append(fn)
        if changed:
            self._save_state()
            self._save_meta()
        if new_files:
            self._post(lambda nf=new_files: self._on_watch_uploaded(nf))

    def _on_watch_uploaded(self, new_files):
        self.refresh_list()
        self.set_msg("👀 监测到新书：" + "、".join(new_files) + " → 已自动加入传书列表")
        conv = [fn for fn in new_files if self.file_status(fn)[0].startswith("待转换")]
        if conv:
            self._start_convert(conv, manual=False)

    # ---------------- 传书服务 ----------------
    def copy_url(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(f"http://{self.ip}:{PORT}")
        self.set_msg("地址已复制到剪贴板")

    def toggle_server(self):
        if self.httpd is None:
            self.start_server()
        else:
            self.stop_server()

    def start_server(self):
        self.ip = get_lan_ip()
        self.lbl_url.configure(text=f"http://{self.ip}:{PORT}")
        if pid_on_port(PORT) is not None:
            pid = pid_on_port(PORT)
            name = process_name(pid).lower()
            if "python" in name or "kindle" in name:
                try:
                    subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                                   capture_output=True, creationflags=CREATE_NO_WINDOW)
                    time.sleep(0.6)
                except Exception:
                    pass
            else:
                messagebox.showerror("端口被占用", f"8000 端口被 {name or '其他程序'} 占用，无法开启传书。")
                return

        os.makedirs(SHARE_DIR, exist_ok=True)
        try:
            handler = functools.partial(KindleHandler, directory=SHARE_DIR)
            self.httpd = KindleHTTPServer(("0.0.0.0", PORT), handler)
            self.http_thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
            self.http_thread.start()
        except Exception as e:
            self.httpd = None
            messagebox.showerror("开启失败", f"{e}\n看看 8000 端口是否被占用。")
            return

        self.lbl_state.configure(text="● 已开启，等 Kindle 来下载", fg_color="#DCFCE7", text_color="#166534")
        self.btn_share.configure(text="🛑 停止传书", fg_color=C_RED, hover_color="#C93A3F")
        self.set_msg(f"传书服务已开启：http://{self.ip}:{PORT} → 在 Kindle 浏览器输入这个地址即可下载")

    def stop_server(self):
        if self.httpd is not None:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None
        self.lbl_state.configure(text="● 未开启", fg_color="#F1F5F9", text_color="#64748B")
        self.btn_share.configure(text="🚀 一键传书", fg_color=C_ACCENT, hover_color=C_ACCENT_HOVER)
        self.set_msg("传书服务已停止")

    # ---------------- 推送模式 ----------------
    def on_push_toggle(self):
        on = bool(self.var_push.get())
        if on:
            with PUSH_LOCK:
                PUSH_STATE["delivered"] = {fn for fn, _ in dir_files()}
                PUSH_STATE["on"] = True
            self.set_msg("推送模式已开启：Kindle 打开传书页后，之后新加/转换好的书会自动送达（旧书不会重复推）。")
        else:
            with PUSH_LOCK:
                PUSH_STATE["on"] = False
            self.set_msg("推送模式已关闭。")

    def on_close(self):
        """关闭窗口：停监测 → 停传书服务释放端口 → 结束转换子进程 → 销毁窗口"""
        if self._closing.is_set():
            return
        self._closing.set()            # 先立旗：后台线程不再往界面投递任何东西
        self._watch_stop.set()         # 1) 停止自动监测线程
        self.var_watch.set(False)
        if self.httpd is not None:     # 2) 关闭传书 HTTP 服务，释放 8000 端口
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None
        kill_child_procs()             # 3) 结束正在跑的转换进程树（calibre）
        try:
            self.root.destroy()
        except Exception:
            pass


def main():
    # 只允许运行一个实例；重复双击时把已打开的窗口调到前面并提示
    if not acquire_single_instance():
        _activate_existing_window()
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0, "Kindle 传书助手已经在运行了，\n已帮你把原来的窗口调到前面。",
                "Kindle 传书助手", 0x40)
        except Exception:
            pass
        return
    cleanup_temp_dirs()
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")
    root = ctk.CTk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()