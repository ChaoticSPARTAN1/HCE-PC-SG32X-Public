"""Responsive owned-input inspection and game-build front end."""
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread

from .core import Plan, Cancellation, Result, Status, inspect_owned_inputs
from .game_install import prepare_game


def launch_project() -> None:
    root = Path(__file__).resolve().parents[1]
    environment = root / ".venv"
    python = environment / ("Scripts/pythonw.exe" if sys.platform == "win32" else "bin/python")
    if python.is_file() and Path(sys.prefix).resolve() != environment.resolve():
        subprocess.Popen((str(python), "-B", "-m", "installer", "--gui"), cwd=root)
        return
    launch()


def launch() -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("HCE+PC-SG32X")
    root.minsize(740, 450)
    root.rowconfigure(0, weight=1)
    root.columnconfigure(0, weight=1)
    panel = ttk.Frame(root, padding=18)
    panel.grid(sticky="nsew")
    panel.columnconfigure(1, weight=1)
    ttk.Label(panel, text="HCE+PC-SG32X", font=("TkDefaultFont", 18, "bold")).grid(
        row=0, column=0, columnspan=4, sticky="w")
    ttk.Label(panel, text="Select your owned Xbox CE ISO or extracted folder and PC maps folder. All 19 maps are selected.").grid(
        row=1, column=0, columnspan=4, sticky="w", pady=(4, 16))
    fields, widgets = {}, []
    file_filters = {
        "badge": (("PNG image", "*.png"),),
        "startup": (("32X startup binary", "*.bin"), ("All files", "*.*")),
    }
    iso_filters = (("Xbox ISO image", "*.iso *.xiso"), ("All files", "*.*"))
    for row, (key, label) in enumerate((("xbox", "Xbox CE ISO or folder"),
                                       ("pc", "PC CE maps folder"),
                                       ("output", "Private build output folder"),
                                       ("startup", "32X startup binary (optional)"),
                                       ("badge", "Optional title badge PNG"),
                                       ("vehicles", "Reuse verified PC vehicle sprite bakes"),
                                       ("banshee", "Reuse a verified Banshee sprite bake")), start=2):
        ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=4)
        fields[key] = tk.StringVar()
        entry = ttk.Entry(panel, textvariable=fields[key], width=57)
        entry.grid(row=row, column=1, sticky="ew", pady=4)

        def browse(field=fields[key], filetypes=file_filters.get(key)):
            selected = (filedialog.askopenfilename(parent=root, filetypes=filetypes)
                        if filetypes else filedialog.askdirectory(parent=root))
            if selected:
                field.set(selected)

        if key == "xbox":
            def browse_iso(field=fields[key]):
                selected = filedialog.askopenfilename(parent=root, filetypes=iso_filters)
                if selected:
                    field.set(selected)

            iso_button = ttk.Button(panel, text="Browse ISO", command=browse_iso)
            iso_button.grid(row=row, column=2, padx=(8, 0), pady=4)
            folder_button = ttk.Button(panel, text="Browse Folder", command=browse)
            folder_button.grid(row=row, column=3, padx=(6, 0), pady=4)
            widgets.extend((entry, iso_button, folder_button))
        else:
            button = ttk.Button(panel, text="Browse", command=browse)
            button.grid(row=row, column=2, columnspan=2, sticky="ew", padx=(8, 0), pady=4)
            widgets.extend((entry, button))

    streamed_build = tk.BooleanVar(value=True)
    stream_option = ttk.Checkbutton(panel, text="Also build EverDrive and Pocket streamed launchers (all 19 maps)",
                                    variable=streamed_build)
    stream_option.grid(row=9, column=0, columnspan=4, sticky="w", pady=(8, 0))
    widgets.append(stream_option)
    ttk.Label(
        panel,
        text="Card map data path — EverDrive: /4 Homebrew/Halo CE 32X/Streamed/MAPS.HXP  |  Pocket: Assets/chaotic32x/common/MAPS.HXP",
        wraplength=700,
    ).grid(row=10, column=0, columnspan=4, sticky="w", pady=(4, 0))

    status = tk.StringVar(value="Ready to verify owned inputs, prepare source assets, or build cartridges.")
    progress_text = tk.StringVar(value="No task running")
    progress_bar = ttk.Progressbar(panel, maximum=100)
    progress_bar.grid(row=11, column=0, columnspan=4, sticky="ew", pady=(16, 4))
    ttk.Label(panel, textvariable=progress_text).grid(row=12, column=0, columnspan=4, sticky="w")
    ttk.Label(panel, textvariable=status, wraplength=700).grid(
        row=13, column=0, columnspan=4, sticky="w", pady=(8, 12))
    ttk.Label(panel, text="Game assets are generated locally from your backups. Build output is for private testing.",
              wraplength=700).grid(row=16, column=0, columnspan=4, sticky="w", pady=(14, 0))

    messages = Queue()
    token = None
    worker = None
    closing = False
    result_folder = None
    action_buttons = []

    def set_busy(value):
        for widget in widgets + action_buttons:
            widget.configure(state="disabled" if value else "normal")
        cancel_button.configure(state="normal" if value and not closing else "disabled")
        open_button.configure(state="disabled" if value or result_folder is None else "normal")

    def start(operation):
        nonlocal token, worker, result_folder
        if worker is not None or closing:
            return
        plan = Plan(fields["xbox"].get().strip(), fields["pc"].get().strip(), fields["output"].get().strip(),
                    title_badge=fields["badge"].get().strip() or None,
                    banshee_bake=fields["banshee"].get().strip() or None,
                    pc_vehicle_bake=fields["vehicles"].get().strip() or None,
                    startup_binary=fields["startup"].get().strip() or None)
        stream = operation == "build" and streamed_build.get()
        token = Cancellation()
        result_folder = None
        set_busy(True)
        progress_bar["value"] = 0
        progress_text.set("Checking owned inputs")
        status.set("Inspecting source headers and hashing owned inputs.")

        def progress(alias, completed, total):
            messages.put(("progress", (alias, completed, total)))

        def work():
            try:
                if operation == "inspect":
                    result = inspect_owned_inputs(plan, token, progress)
                else:
                    options = {"link_stream": True} if stream else {}
                    result = prepare_game(plan, token, progress, link_cartridges=operation == "build", **options)
            except Exception as exc:
                result = Result(Status.IO_ERROR, "worker",
                                f"The installer task stopped unexpectedly ({type(exc).__name__}).")
            messages.put(("result", (operation, result)))

        worker = Thread(target=work, name="input-task", daemon=True)
        worker.start()

    def cancel():
        if token is not None:
            token.cancel()
            cancel_button.configure(state="disabled")
            status.set("Cancellation requested. Waiting for the current operation to finish.")

    def open_output():
        if result_folder is None:
            return
        try:
            if sys.platform == "win32":
                os.startfile(result_folder)
            else:
                subprocess.Popen(("open" if sys.platform == "darwin" else "xdg-open", str(result_folder)))
        except OSError:
            status.set(f"Could not open the verified output folder.\n{result_folder}")

    actions = ttk.Frame(panel)
    actions.grid(row=14, column=0, columnspan=4, sticky="w")
    inspect_button = ttk.Button(actions, text="Inspect and hash sources", command=lambda: start("inspect"))
    inspect_button.grid(row=0, column=0, padx=(0, 8))
    assets_button = ttk.Button(actions, text="Prepare source assets", command=lambda: start("assets"))
    assets_button.grid(row=0, column=1, padx=(0, 8))
    build_button = ttk.Button(actions, text="Build cartridges", command=lambda: start("build"))
    build_button.grid(row=0, column=2, padx=(0, 8))
    cancel_button = ttk.Button(actions, text="Cancel", command=cancel, state="disabled")
    cancel_button.grid(row=0, column=3)
    open_button = ttk.Button(panel, text="Open verified output", command=open_output, state="disabled")
    open_button.grid(row=15, column=0, columnspan=3, sticky="w", pady=(10, 0))
    ttk.Button(panel, text="About", command=lambda: messagebox.showinfo(
        "About HCE+PC-SG32X", "32X port by ChaoticSPARTAN1", parent=root)).grid(
        row=15, column=3, sticky="e", pady=(10, 0))
    action_buttons.extend((inspect_button, assets_button, build_button))

    def poll():
        nonlocal worker, token, result_folder
        # Yield to Tk while hashing emits a burst of progress callbacks.
        for _ in range(100):
            try:
                kind, value = messages.get_nowait()
            except Empty:
                break
            if kind == "progress":
                alias, completed, total = value
                progress_bar["value"] = min(100, max(0, 100 * completed / max(total, 1)))
                progress_text.set(f"{alias}: {completed:,} / {total:,}")
            else:
                operation, result = value
                if result.status == Status.OK and operation == "inspect":
                    info = result.payload
                    status.set(f"Inputs verified: {info['maps']} maps, {info['input_files']} files. "
                               "Choose Prepare source assets or Build cartridges to continue.")
                elif result.status == Status.OK:
                    info = result.payload
                    editions = info["map_editions"]
                    result_folder = Path(info["output"])
                    cartridges = len(info.get("cartridges", ()))
                    scope = f"{cartridges} per-map development ROMs." if cartridges else "Source assets prepared."
                    stream = info.get("streamed")
                    if stream:
                        scope += f"\nEverDrive launcher {stream['rom']}\nMap data {stream['pack']}"
                        if stream.get("pocket_rom"):
                            scope += f"\nPocket launcher {stream['pocket_rom']}"
                    status.set(f"{result.detail}\n{editions['xbox']} Xbox maps and {editions['pc']} PC-exclusive maps. "
                               f"{scope}\n{result_folder}")
                else:
                    status.set(f"{result.status.value}: {result.stage}: {result.detail}")
                    if result.payload and "output" in result.payload:
                        status.set(result.detail + "\n" + result.payload["output"])
                    elif result.payload and result.payload.get("over_limit"):
                        names = ", ".join(entry["map"] for entry in result.payload["over_limit"])
                        status.set(result.detail + "\n" + names)
                if result.status == Status.OK:
                    progress_bar["value"] = 100
                progress_text.set("Task finished" if result.status == Status.OK else "Task stopped")
                worker = None
                token = None
                set_busy(False)
        if closing and (worker is None or not worker.is_alive()):
            root.destroy()
        else:
            root.after(50, poll)

    def close():
        nonlocal closing
        closing = True
        if worker is not None and worker.is_alive():
            cancel()
        else:
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.after(50, poll)
    root.mainloop()


if __name__ == "__main__":
    launch()
