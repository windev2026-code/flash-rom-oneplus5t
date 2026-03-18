import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import subprocess
import threading
import os
import time
import datetime

# --- BIẾN TOÀN CỤC ---
stop_flag = False
multi_apk_paths = []
LOG_FILE = "flash_log.txt"

# ----------- Log Hệ Thống ----------
def log(text):
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    msg = f"[{timestamp}] {text}"
    log_box.insert(tk.END, msg + "\n")
    log_box.see(tk.END)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except: pass

# ----------- Quản Lý Bảng Trạng Thái (Unified Status) ----------
def update_status_table(device, action, status_text):
    def _do():
        found = False
        for row in status_tree.get_children():
            vals = status_tree.item(row)["values"]
            if vals[0] == device and vals[1] == action:
                status_tree.item(row, values=(device, action, status_text))
                found = True
                break
        if not found:
            status_tree.insert("", 0, values=(device, action, status_text))
    root.after(0, _do)

# ----------- Hàm Chạy Lệnh ADB/Fastboot Chung ----------
def run_install(device, cmd, label=""):
    global stop_flag
    action = label if label else "Task"
    log(f"[{device}] Chạy: {action}")
    update_status_table(device, action, "⏳ Running...")
    root.after(0, lambda: progress.start())

    try:
        process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        for line in process.stdout:
            if stop_flag:
                process.terminate()
                update_status_table(device, action, "🛑 Stopped")
                root.after(0, lambda: progress.stop())
                return
            decoded = line.decode(errors='ignore').strip()
            if decoded:
                log(f"[{device}] {decoded}")
                if "%" in decoded:
                    update_status_table(device, action, f"⚡ {decoded}")

        process.wait()
        if process.returncode == 0:
            update_status_table(device, action, "✅ DONE")
        else:
            update_status_table(device, action, "❌ Failed")
    except Exception as e:
        update_status_table(device, action, "❌ Error")
        log(f"[{device}] Lỗi: {str(e)}")
    finally:
        root.after(0, lambda: progress.stop())

# ----------- QUẢN LÝ THIẾT BỊ ----------
def get_devices():
    devs = []
    try:
        adb = subprocess.check_output("adb devices", shell=True).decode()
        for line in adb.splitlines():
            if "device" in line and "List" not in line:
                devs.append((line.split()[0], "ADB"))
            elif "sideload" in line:
                devs.append((line.split()[0], "SIDELOAD"))
        fastboot = subprocess.check_output("fastboot devices", shell=True).decode()
        for line in fastboot.splitlines():
            if "fastboot" in line:
                devs.append((line.split()[0], "FASTBOOT"))
    except: pass
    return devs

def refresh_devices():
    device_list.delete(0, tk.END)
    for serial, mode in get_devices():
        device_list.insert(tk.END, f"{serial} ({mode})")

# --- Tab 1: APK Installer ---
def browse_folder():
    folder = filedialog.askdirectory()
    folder_entry.delete(0, tk.END)
    folder_entry.insert(0, folder)
    apk_list_box.delete(0, tk.END)
    if not os.path.isdir(folder): return
    files = [f for f in os.listdir(folder) if f.endswith(".apk")]
    files.sort(key=lambda x: (not x.startswith("base"), x))
    for f in files:
        apk_list_box.insert(tk.END, f)

def install_split_apk():
    selected = device_list.curselection()
    folder = folder_entry.get()
    if not os.path.isdir(folder):
        log("⚠ Folder không hợp lệ")
        return
    files = [f for f in os.listdir(folder) if f.endswith(".apk")]
    apk_paths = " ".join([f'"{os.path.join(folder, f)}"' for f in files])
    pkg = installer_entry.get().strip()
    for i in selected:
        device = device_list.get(i).split()[0]
        cmd = f'adb -s {device} install-multiple -r {"-i "+pkg if pkg else ""} {apk_paths}'
        threading.Thread(target=run_install, args=(device, cmd, "Install Split APK")).start()

def browse_multi_apk():
    global multi_apk_paths
    multi_apk_paths = filedialog.askopenfilenames(filetypes=[("APK", "*.apk")])
    multi_apk_list_box.delete(0, tk.END)
    for f in multi_apk_paths:
        multi_apk_list_box.insert(tk.END, os.path.basename(f))

def install_multi_apk():
    selected = device_list.curselection()
    for i in selected:
        device = device_list.get(i).split()[0]
        for apk in multi_apk_paths:
            threading.Thread(target=run_install, args=(device, f'adb -s {device} install -r "{apk}"', f"Multi: {os.path.basename(apk)}")).start()

# --- Tab 2: System & Boot ---
def run_sys_cmd(cmd_template, label):
    for i in device_list.curselection():
        device = device_list.get(i).split()[0]
        threading.Thread(target=run_install, args=(device, cmd_template.format(device), label)).start()

# ================= TAB 3: ROM FLASH =================
def start_full_flash_flow():
    global stop_flag
    stop_flag = False

    zip_path = sideload_zip_entry.get().strip()
    if not os.path.isfile(zip_path):
        messagebox.showerror("Lỗi", "Vui lòng chọn file ROM ZIP!")
        return

    selected_indices = device_list.curselection()
    if not selected_indices:
        log("⚠ Chưa chọn thiết bị")
        return

    def _task(d, z):
        # ── BƯỚC 1: Format Data TRƯỚC (nếu chọn) ──────────────────────────
        if var_format_before.get():
            update_status_table(d, "Flash ROM", "🧹 Format Data (Trước)...")
            log(f"[{d}] Chờ TWRP sẵn sàng trước khi format...")

            twrp_ready = False
            for attempt in range(20):
                test = subprocess.run(
                    f'adb -s {d} shell echo ok',
                    shell=True, capture_output=True, timeout=5
                )
                test_out = test.stdout.decode(errors='ignore').strip()
                test_err = test.stderr.decode(errors='ignore').strip()
                if test_out == "ok" and "closed" not in test_err and "error" not in test_err:
                    twrp_ready = True
                    break
                log(f"[{d}] TWRP chưa sẵn sàng, thử lại... ({attempt+1}/20)")
                time.sleep(2)

            if not twrp_ready:
                log(f"[{d}] ⚠ TWRP không phản hồi, bỏ qua format before")
                update_status_table(d, "Flash ROM", "⚠ Format Before: TWRP timeout")
            else:
                log(f"[{d}] Format data trước flash (tương đương Wipe → Format Data trong TWRP)...")
                result = subprocess.run(
                    f'adb -s {d} shell "echo yes | twrp format data"',
                    shell=True, capture_output=True, timeout=60
                )
                out = result.stdout.decode(errors='ignore').strip()
                err = result.stderr.decode(errors='ignore').strip()
                log(f"[{d}] Format before stdout: {out or '(empty)'}")
                if err:
                    log(f"[{d}] Format before stderr: {err}")
                time.sleep(3)

        # ── BƯỚC 2: Kích hoạt Sideload mode ───────────────────────────────
        update_status_table(d, "Flash ROM", "🔄 Vào Sideload mode...")
        log(f"[{d}] Đang kích hoạt sideload mode...")
        subprocess.Popen(f'adb -s {d} shell twrp sideload', shell=True)

        # FIX Bug 2: chờ device thực sự chuyển sang sideload mode thay vì sleep cứng
        log(f"[{d}] Chờ thiết bị vào sideload mode...")
        sideload_ready = False
        for _ in range(30):  # chờ tối đa 30s
            check = subprocess.run(
                "adb devices", shell=True, capture_output=True
            ).stdout.decode()
            if d in check and "sideload" in check:
                sideload_ready = True
                log(f"[{d}] Đã vào sideload mode!")
                break
            time.sleep(1)

        if not sideload_ready:
            log(f"[{d}] ⚠ Không phát hiện sideload mode sau 30s, thử tiếp...")

        time.sleep(2)  # buffer nhỏ trước khi push file

        # ── BƯỚC 3: Flash ROM qua Sideload ────────────────────────────────
        run_install(d, f'adb -s {d} sideload "{z}"', "Flash ROM")

        if stop_flag:
            return

        # ── BƯỚC 4: Chờ thiết bị thoát sideload ───────────────────────────
        if var_format_after.get():
            update_status_table(d, "Flash ROM", "🔍 Đợi máy phản hồi...")
            log(f"[{d}] Chờ thiết bị thoát sideload mode...")
            device_back = False
            for _ in range(40):  # chờ tối đa 80s
                check = subprocess.run(
                    "adb devices", shell=True, capture_output=True
                ).stdout.decode()
                # FIX Bug 3: chấp nhận cả "device" lẫn "recovery", không chỉ "device"
                if d in check and ("device" in check or "recovery" in check):
                    device_back = True
                    log(f"[{d}] Thiết bị đã phản hồi, tiến hành format after...")
                    break
                time.sleep(2)

            if not device_back:
                log(f"[{d}] ⚠ Không phát hiện thiết bị sau flash, bỏ qua format after")
                update_status_table(d, "Flash ROM", "⚠ Format After: timeout")
            else:
                # ── BƯỚC 5: Chờ TWRP boot hoàn toàn trước khi format ──────
                update_status_table(d, "Flash ROM", "⏳ Chờ TWRP sẵn sàng...")
                log(f"[{d}] Chờ TWRP boot xong (tránh lỗi 'error: closed')...")

                twrp_ready = False
                for attempt in range(30):  # chờ tối đa 60s
                    # Thử chạy lệnh đơn giản, nếu không bị closed = TWRP đã ready
                    test = subprocess.run(
                        f'adb -s {d} shell echo ok',
                        shell=True, capture_output=True, timeout=5
                    )
                    test_out = test.stdout.decode(errors='ignore').strip()
                    test_err = test.stderr.decode(errors='ignore').strip()
                    log(f"[{d}] TWRP check #{attempt+1}: stdout='{test_out}' stderr='{test_err}'")
                    if test_out == "ok" and "closed" not in test_err and "error" not in test_err:
                        twrp_ready = True
                        log(f"[{d}] ✅ TWRP sẵn sàng sau {(attempt+1)*2}s!")
                        break
                    time.sleep(2)

                if not twrp_ready:
                    log(f"[{d}] ⚠ TWRP không phản hồi sau 60s, bỏ qua format after")
                    update_status_table(d, "Flash ROM", "⚠ Format After: TWRP timeout")
                else:
                    # ── BƯỚC 5: Format Data SAU (nếu chọn) ────────────────
                    update_status_table(d, "Flash ROM", "💥 Format Data (Sau)...")
                    log(f"[{d}] Format data sau flash (tương đương Wipe → Format Data trong TWRP)...")
                    result = subprocess.run(
                        f'adb -s {d} shell "echo yes | twrp format data"',
                        shell=True, capture_output=True, timeout=60
                    )
                    out = result.stdout.decode(errors='ignore').strip()
                    err = result.stderr.decode(errors='ignore').strip()
                    log(f"[{d}] Format after stdout: {out or '(empty)'}")
                    if err:
                        log(f"[{d}] Format after stderr: {err}")
                    time.sleep(3)

        # ── BƯỚC 6: Reboot ────────────────────────────────────────────────
        if not stop_flag:
            update_status_table(d, "Flash ROM", "✅ DONE - Rebooting")
            log(f"[{d}] Reboot...")
            subprocess.Popen(f'adb -s {d} reboot', shell=True)

    for i in selected_indices:
        device = device_list.get(i).split()[0]
        threading.Thread(target=_task, args=(device, zip_path), daemon=True).start()

# ================= GIAO DIỆN CHÍNH =================
root = tk.Tk()
root.title("ADB Multi-Tool PRO - Unified Status")
root.geometry("900x1100")

# Header: Devices
dev_frame = tk.LabelFrame(root, text=" Connected Devices ", padx=10, pady=5)
dev_frame.pack(fill="x", padx=10, pady=5)
device_list = tk.Listbox(dev_frame, height=5, selectmode=tk.MULTIPLE)
device_list.pack(side=tk.LEFT, fill="both", expand=True)
tk.Button(dev_frame, text="REFRESH\nDEVICES", width=12, command=refresh_devices, bg="#34495e", fg="white").pack(side=tk.LEFT, padx=5)

nb = ttk.Notebook(root)
nb.pack(fill="both", expand=True, padx=10, pady=5)

# --- TAB 1: APK INSTALLER ---
tab1 = ttk.Frame(nb)
nb.add(tab1, text=" APK Installer ")

tk.Label(tab1, text="Split APK Folder:").pack(anchor="w", padx=10)
f_frame = tk.Frame(tab1)
f_frame.pack(fill="x", padx=10)
folder_entry = tk.Entry(f_frame)
folder_entry.pack(side=tk.LEFT, fill="x", expand=True)
tk.Button(f_frame, text="Browse", command=browse_folder).pack(side=tk.LEFT, padx=5)
apk_list_box = tk.Listbox(tab1, height=3)
apk_list_box.pack(fill="x", padx=10)

pkg_frame = tk.Frame(tab1)
pkg_frame.pack(fill="x", padx=10, pady=3)
tk.Label(pkg_frame, text="Installer Package:").pack(side=tk.LEFT)
installer_entry = tk.Entry(pkg_frame, width=25)
installer_entry.insert(0, "com.android.vending")
installer_entry.pack(side=tk.LEFT, padx=5)
tk.Button(pkg_frame, text="INSTALL SPLIT APK", bg="#2980b9", fg="white", command=install_split_apk).pack(side=tk.RIGHT, padx=10)

tk.Label(tab1, text="\nSingle APK:").pack(anchor="w", padx=10)
s_frame = tk.Frame(tab1)
s_frame.pack(fill="x", padx=10)
single_apk_entry = tk.Entry(s_frame)
single_apk_entry.pack(side=tk.LEFT, fill="x", expand=True)
tk.Button(s_frame, text="Browse", command=lambda: [
    single_apk_entry.delete(0, tk.END),
    single_apk_entry.insert(0, filedialog.askopenfilename(filetypes=[("APK", "*.apk")]))
]).pack(side=tk.LEFT, padx=5)
tk.Button(tab1, text="INSTALL SINGLE APK", bg="#27ae60", fg="white", command=lambda: [
    threading.Thread(
        target=run_install,
        args=(
            device_list.get(i).split()[0],
            f'adb -s {device_list.get(i).split()[0]} install -r "{single_apk_entry.get()}"',
            "Install Single APK"
        )
    ).start() for i in device_list.curselection()
]).pack(pady=5)

tk.Label(tab1, text="\nMultiple APK Selection:").pack(anchor="w", padx=10)
m_frame = tk.Frame(tab1)
m_frame.pack(fill="x", padx=10)
tk.Button(m_frame, text="Select APK Files", command=browse_multi_apk).pack(side=tk.LEFT)
tk.Button(m_frame, text="INSTALL ALL APKs", bg="#8e44ad", fg="white", command=install_multi_apk).pack(side=tk.RIGHT)
multi_apk_list_box = tk.Listbox(tab1, height=4)
multi_apk_list_box.pack(fill="x", padx=10, pady=5)

# --- TAB 2: SYSTEM & BOOT ---
tab2 = ttk.Frame(nb)
nb.add(tab2, text=" System & Boot ")

grid_frame = tk.Frame(tab2)
grid_frame.pack(pady=10)

tk.Button(grid_frame, text="ADB REBOOT",         width=18, command=lambda: run_sys_cmd('adb -s {} reboot', "Reboot")).grid(row=0, column=0, padx=5, pady=5)
tk.Button(grid_frame, text="REBOOT RECOVERY",    width=18, command=lambda: run_sys_cmd('adb -s {} reboot recovery', "Recovery")).grid(row=0, column=1, padx=5, pady=5)
tk.Button(grid_frame, text="REBOOT BOOTLOADER",  width=18, command=lambda: run_sys_cmd('adb -s {} reboot bootloader', "Bootloader")).grid(row=0, column=2, padx=5, pady=5)
tk.Button(grid_frame, text="FB REBOOT",          width=18, command=lambda: run_sys_cmd('fastboot -s {} reboot', "FB Reboot")).grid(row=1, column=0, padx=5, pady=5)
tk.Button(grid_frame, text="UNLOCK BL",          width=18, command=lambda: run_sys_cmd('fastboot -s {} oem unlock', "Unlock BL")).grid(row=1, column=1, padx=5, pady=5)
tk.Button(grid_frame, text="RELOCK BL",          width=18, command=lambda: run_sys_cmd('fastboot -s {} oem lock', "Relock BL")).grid(row=1, column=2, padx=5, pady=5)
tk.Button(grid_frame, text="DISABLE USB DEBUG",  width=18, command=lambda: run_sys_cmd('adb -s {} shell settings put global adb_enabled 0', "Disable ADB")).grid(row=2, column=0, padx=5, pady=5)
tk.Button(grid_frame, text="DISABLE OEM UNLOCK", width=18, command=lambda: run_sys_cmd('adb -s {} shell su -c "setprop persist.sys.oem_unlock_allowed 0"', "Disable OEM")).grid(row=2, column=1, padx=5, pady=5)
tk.Button(grid_frame, text="DISABLE DEV OPTION", width=18, command=lambda: run_sys_cmd('adb -s {} shell settings put global development_settings_enabled 0', "Disable Dev")).grid(row=2, column=2, padx=5, pady=5)

tk.Button(tab2, text="SET SCREEN TIMEOUT 30MIN", width=30,
    command=lambda: run_sys_cmd('adb -s {} shell settings put system screen_off_timeout 1800000', "Timeout 30m")
).pack(pady=10)

# --- TAB 3: RECOVERY & ROM ---
tab3 = ttk.Frame(nb)
nb.add(tab3, text=" Recovery & ROM ")

rec_header = tk.LabelFrame(tab3, text=" Recovery Management ", padx=10, pady=5)
rec_header.pack(fill="x", padx=10, pady=5)

r_frame = tk.Frame(rec_header)
r_frame.pack(fill="x")
recovery_entry = tk.Entry(r_frame)
recovery_entry.pack(side=tk.LEFT, fill="x", expand=True)
tk.Button(r_frame, text="Browse", command=lambda: [
    recovery_entry.delete(0, tk.END),
    recovery_entry.insert(0, filedialog.askopenfilename(filetypes=[("IMG", "*.img")]))
]).pack(side=tk.LEFT, padx=5)

tk.Button(rec_header, text="FLASH RECOVERY", width=18, bg="#3498db", fg="white",
    command=lambda: [
        threading.Thread(
            target=run_install,
            args=(device_list.get(i).split()[0], f'fastboot -s {device_list.get(i).split()[0]} flash recovery "{recovery_entry.get()}"', "Flash Recovery")
        ).start() for i in device_list.curselection()
    ]
).pack(side=tk.LEFT, padx=5, pady=5)

tk.Button(rec_header, text="BOOT RECOVERY", width=18, bg="#9b59b6", fg="white",
    command=lambda: [
        threading.Thread(
            target=run_install,
            args=(device_list.get(i).split()[0], f'fastboot -s {device_list.get(i).split()[0]} boot "{recovery_entry.get()}"', "Boot Recovery")
        ).start() for i in device_list.curselection()
    ]
).pack(side=tk.LEFT, padx=5, pady=5)

# Flash ROM Config
wipe_frame = tk.LabelFrame(tab3, text=" Flash ROM Config ", padx=10, pady=10)
wipe_frame.pack(fill="x", padx=10, pady=5)

var_format_before = tk.BooleanVar(value=False)
var_format_after  = tk.BooleanVar(value=True)

tk.Checkbutton(wipe_frame, text="FORMAT DATA TRƯỚC FLASH  (twrp wipe data → trước sideload)",
    variable=var_format_before, fg="blue").pack(anchor="w")
tk.Checkbutton(wipe_frame, text="FORMAT DATA SAU FLASH    (twrp wipe data → sau sideload xong)",
    variable=var_format_after, fg="red", font=("Arial", 9, "bold")).pack(anchor="w", pady=5)

# Ghi chú
note_frame = tk.Frame(tab3, bg="#fff3cd", padx=8, pady=6)
note_frame.pack(fill="x", padx=10, pady=3)
tk.Label(note_frame, text="ℹ  Lưu ý: Thiết bị phải đang ở TWRP Recovery trước khi nhấn START",
    bg="#fff3cd", fg="#856404", font=("Arial", 9)).pack(anchor="w")

# ROM ZIP
tk.Label(tab3, text="Chọn File ROM ZIP:").pack(anchor="w", padx=10, pady=(8, 0))
z_frame = tk.Frame(tab3)
z_frame.pack(fill="x", padx=10)
sideload_zip_entry = tk.Entry(z_frame)
sideload_zip_entry.pack(side=tk.LEFT, fill="x", expand=True)
tk.Button(z_frame, text="Browse", command=lambda: [
    sideload_zip_entry.delete(0, tk.END),
    sideload_zip_entry.insert(0, filedialog.askopenfilename(filetypes=[("ZIP", "*.zip"), ("All", "*.*")]))
]).pack(side=tk.LEFT, padx=5)

tk.Button(tab3, text="▶  START: FLASH ROM ZIP",
    bg="#c0392b", fg="white", font=("Arial", 11, "bold"), height=2,
    command=start_full_flash_flow
).pack(pady=10, padx=10, fill="x")

# ── FOOTER ──────────────────────────────────────────────────────────────────
tk.Label(root, text=" Unified Status Table ", anchor="w").pack(fill="x", padx=10)
status_tree = ttk.Treeview(root, columns=("Device", "Action", "Status"), show="headings", height=8)
status_tree.heading("Device", text="Device Serial")
status_tree.column("Device", width=150)
status_tree.heading("Action", text="Tác vụ")
status_tree.column("Action", width=200)
status_tree.heading("Status", text="Kết quả")
status_tree.column("Status", width=450)
status_tree.pack(fill="x", padx=10)

progress = ttk.Progressbar(root, mode="indeterminate")
progress.pack(fill="x", padx=10, pady=5)

btn_foot = tk.Frame(root)
btn_foot.pack(pady=3)
tk.Button(btn_foot, text="🛑  STOP ALL", bg="red", fg="white",
    font=("Arial", 10, "bold"), width=18,
    command=lambda: globals().update(stop_flag=True)
).pack(side=tk.LEFT, padx=5)
tk.Button(btn_foot, text="✅  RESET STOP", bg="#27ae60", fg="white",
    font=("Arial", 10, "bold"), width=18,
    command=lambda: globals().update(stop_flag=False) or log("✅ Stop flag đã reset")
).pack(side=tk.LEFT, padx=5)

log_box = tk.Text(root, height=10, bg="#2c3e50", fg="#ecf0f1", font=("Consolas", 9))
log_box.pack(fill="x", padx=10, pady=5)

refresh_devices()
root.mainloop()