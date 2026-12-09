import asyncio
import json
import os
import queue
import ssl
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox
from core import attach, invitation, share

customer = "--technician" not in sys.argv
base = Path(__file__).resolve().parent
programs = Path(os.environ.get("ProgramW6432", r"C:\Program Files"))
daemon = programs / "usbipd-win/usbipd.exe"
client = programs / "USBip/usbip.exe"
def run(*args):
    return subprocess.check_output([str(daemon),*args],encoding="utf-8-sig",timeout=10)

def devices():
    return {d["BusId"]:d for d in json.loads(run("state"))["Devices"] if d.get("BusId") and not d.get("PersistedGuid")}

root = tk.Tk()
root.title("USB CONTROLLER")
root.geometry("620x440")
style = ttk.Style(root)
style.theme_use("clam")
style.configure(".", font=("Segoe UI", 10), background="#f4f7fa", foreground="#193248")
style.configure("Primary.TButton", background="#146758", foreground="white", padding=8)
style.map("Primary.TButton", background=[("active","#105247")])
panel = ttk.Frame(root,padding=28)
panel.pack(fill="both",expand=True)
ttk.Label(panel,text="USB CONTROLLER   /   "+("مشاركة جهاز" if customer else "محطة الفني"),font=("Segoe UI",22,"bold")).pack(anchor="e",pady=12)
ttk.Label(panel,text="عنوان الاستماع المحلي" if customer else "اسم مضيف الزبون أو الوسيط").pack(anchor="e")
host = ttk.Entry(panel)
host.insert(0,"127.0.0.1" if customer else "localhost")
host.pack(fill="x",pady=5)
ttk.Label(panel,text="جهاز USB" if customer else "رمز الجلسة").pack(anchor="e")
field = ttk.Combobox(panel,state="readonly") if customer else ttk.Entry(panel)
field.pack(fill="x",pady=5)
rows = {}
events = queue.Queue()
loop = asyncio.new_event_loop()
threading.Thread(target=loop.run_forever,daemon=True).start()
job = None
closing = False

def refresh():
    global rows
    try:
        rows = devices()
        field["values"] = [k+"   "+str(v.get("Description","")) for k,v in rows.items()]
        field.set("")
    except Exception as exc:
        messagebox.showerror("USB",str(exc))

def start():
    global job
    if job or not field.get().strip():
        return
    try:
        if customer:
            bus = field.get().split()[0]
            selected = rows[bus]["InstanceId"]
            if not messagebox.askyesno("مشاركة الجهاز", "السماح للفني بالتحكم بهذا الجهاز؟\n"+field.get()):
                return
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(base/"server.pem", base/"server.key")
            bound = False
            def bind():
                nonlocal bound
                # The upstream service listens separately from our TLS endpoint.
                check = """$ErrorActionPreference='Stop'
$r=@(Get-NetFirewallRule -PolicyStore ActiveStore -DisplayName USB-Controller-Isolate-USBIP | Where-Object { $_.Enabled -eq 'True' -and $_.Direction -eq 'Inbound' -and $_.Action -eq 'Block' -and $_.Profile -eq 'Any' })
if ($r.Count -ne 1) { exit 1 }
$p=$r | Get-NetFirewallPortFilter
if ($p.Protocol -ne 'TCP' -or $p.LocalPort -ne '3240') { exit 1 }
if (Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object Enabled -ne 'True') { exit 1 }
"""
                subprocess.run([str(Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"),
                                "-NoProfile","-NonInteractive","-Command",check],check=True,timeout=15)
                if devices().get(bus,{}).get("InstanceId") != selected:
                    raise ValueError("تغيّر الجهاز. اختر الجهاز مجدداً")
                run("bind","--busid",bus)
                bound = True
            def release():
                if bound:
                    run("unbind","--busid",bus)
            action = share(bus,invitation(),ctx,host.get().strip(),bind,release,events.put)
        else:
            ctx = ssl.create_default_context(cafile=base/"ca.pem")
            action = attach(host.get().strip(),field.get().strip(),ctx,str(client),events.put)
        async def session():
            try:
                await action
            except Exception as exc:
                events.put("خطأ • "+str(exc))
            finally:
                events.put(None)
        def schedule():
            global job
            job = loop.create_task(session())
        job = True
        loop.call_soon_threadsafe(schedule)
    except Exception as exc:
        messagebox.showerror("USB",str(exc))

def stop():
    if job:
        loop.call_soon_threadsafe(lambda: job.cancel() if hasattr(job,"cancel") else None)

def close():
    global closing
    closing = True
    if job:
        stop()
    else:
        root.destroy()

status = tk.StringVar(value="جاهز")
def poll():
    global job
    while not events.empty():
        value = events.get()
        if value is None:
            job = None
            if not status.get().startswith("خطأ"):
                status.set("انتهت الجلسة")
            if closing:
                root.destroy()
                return
        else:
            status.set(value)
    root.after(80,poll)

if customer:
    ttk.Button(panel,text="تحديث الأجهزة",command=refresh).pack(anchor="e")
ttk.Button(panel,text="مشاركة الجهاز المحدد" if customer else "اتصال",style="Primary.TButton",command=start).pack(fill="x",pady=10)
ttk.Button(panel,text="إنهاء الجلسة",command=stop).pack(fill="x")
ttk.Entry(panel,textvariable=status,state="readonly",justify="center").pack(fill="x",pady=14)
root.protocol("WM_DELETE_WINDOW",close)
poll()
root.mainloop()
