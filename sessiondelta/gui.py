"""Dunkle, ruhige Oberflaeche fuer SessionDelta.

Aufbau: Dateien -> Profilkarten -> Zahlenleiste -> Details -> Aktion.
Bestaetigungen laufen ueber eigene dunkle Dialoge statt ueber die hellen
Systemdialoge, damit nachts kein weisses Fenster aufblitzt.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, ttk

from .errors import SessionDeltaError
from .pipeline import TOOL, VERSION, Options, analyze, apply
from .schema import DEFAULT_PROFILE, PROFILES
from .shrink import SHRINK_PROFILES, SHRINK_WARNING, shrink_apply, shrink_plan

# --------------------------------------------------------------------------- #
# Farben und Schriften - gedaempft, kein reines Weiss, wenig Blauanteil
# --------------------------------------------------------------------------- #
BG = "#101215"
SURFACE = "#171A1F"
ELEV = "#1D2127"
HOVER = "#22272E"
FIELD = "#14171B"
BORDER = "#272C33"
TEXT = "#D5D9DE"
TEXT_DIM = "#8A9199"
TEXT_FAINT = "#69707A"
CARD = "#1A1E24"
ACCENT = "#8FB6AB"
ACCENT_SOFT = "#A6C8BE"
ACCENT_DARK = "#0E1113"
WARN = "#C9A46A"
ERR = "#C98A82"

FONT = ("Segoe UI", 11)
FONT_SMALL = ("Segoe UI", 10)
FONT_TINY = ("Segoe UI", 9)
FONT_H1 = ("Segoe UI Semibold", 19)
FONT_H2 = ("Segoe UI Semibold", 11)
FONT_BIG = ("Segoe UI Semibold", 22)
FONT_MONO = ("Consolas", 10)

PROFILE_TEXT = {
    "full": ("Full", "Alles, byte-genau\nwie exportiert"),
    "audit": ("Audit", "Relevant für die Prüfung,\nTechnisches entfällt"),
    "compact": ("Compact", "Nur sichtbare Nachrichten\nvon dir und dem Assistenten"),
}
PROFILE_ORDER = ("full", "audit", "compact")


def _num(value: int) -> str:
    return f"{value:,}".replace(",", ".")


# --------------------------------------------------------------------------- #
# Dunkler Dialog
# --------------------------------------------------------------------------- #
class _Dialog(tk.Toplevel):
    def __init__(self, master, title: str, message: str, detail: str = "",
                 confirm: str = "OK", cancel: str | None = None, kind: str = "info"):
        super().__init__(master)
        self.result = False
        self.title(title)
        self.configure(bg=SURFACE)
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())

        body = tk.Frame(self, bg=SURFACE, padx=22, pady=20)
        body.pack(fill="both", expand=True)

        colour = WARN if kind == "warning" else (ERR if kind == "error" else TEXT)
        tk.Label(body, text=title, bg=SURFACE, fg=colour, font=("Segoe UI Semibold", 12),
                 anchor="w").pack(fill="x")
        tk.Label(body, text=message, bg=SURFACE, fg=TEXT, font=FONT, justify="left",
                 anchor="w", wraplength=470).pack(fill="x", pady=(10, 0))
        if detail:
            tk.Label(body, text=detail, bg=SURFACE, fg=TEXT_DIM, font=FONT_MONO, justify="left",
                     anchor="w", wraplength=470).pack(fill="x", pady=(10, 0))

        buttons = tk.Frame(body, bg=SURFACE)
        buttons.pack(fill="x", pady=(18, 0))
        self.confirm_button = _button(buttons, confirm, self._yes, primary=True)
        self.confirm_button.pack(side="right")
        if cancel:
            _button(buttons, cancel, self._no).pack(side="right", padx=(0, 8))

        self.protocol("WM_DELETE_WINDOW", self._no)
        self.bind("<Escape>", lambda _e: self._no())
        self.bind("<Return>", lambda _e: self._yes())
        self.update_idletasks()
        self._centre(master)
        self.grab_set()
        self.confirm_button.focus_set()
        self.wait_window(self)

    def _centre(self, master) -> None:
        parent = master.winfo_toplevel()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")

    def _yes(self) -> None:
        self.result = True
        self.destroy()

    def _no(self) -> None:
        self.result = False
        self.destroy()


def _button(parent, text, command, primary: bool = False):
    bg = ACCENT if primary else ELEV
    fg = ACCENT_DARK if primary else TEXT
    hover = ACCENT_SOFT if primary else HOVER
    button = tk.Button(
        parent, text=text, command=command,
        font=("Segoe UI Semibold", 10) if primary else FONT,
        bg=bg, fg=fg, activebackground=hover, activeforeground=fg,
        disabledforeground=TEXT_FAINT, bd=0, relief="flat",
        padx=20 if primary else 14, pady=10 if primary else 6,
        cursor="hand2", highlightthickness=0,
    )

    def enter(_event):
        if str(button["state"]) != "disabled":
            button.configure(bg=hover)

    def leave(_event):
        if str(button["state"]) != "disabled":
            button.configure(bg=bg)

    button.bind("<Enter>", enter)
    button.bind("<Leave>", leave)
    return button


# --------------------------------------------------------------------------- #
# Hauptfenster
# --------------------------------------------------------------------------- #
class SessionDeltaApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.plan = None
        self.result = None
        self.shrink_obj = None
        self.last_render = ""

        root.title(f"{TOOL} {VERSION}")
        root.configure(bg=BG)
        root.geometry("1150x840")
        root.minsize(960, 700)

        self.baseline_var = tk.StringVar()
        self.new_var = tk.StringVar()
        self.profile_var = tk.StringVar(value=DEFAULT_PROFILE)
        self.update_var = tk.BooleanVar(value=True)
        self.first_run_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="Bereit.")
        self.stat_vars = {
            "added": tk.StringVar(value="-"),
            "changed": tk.StringVar(value="-"),
            "removed": tk.StringVar(value="-"),
            "total": tk.StringVar(value="-"),
        }
        self.info_var = tk.StringVar(value="Noch nichts berechnet.")

        self._cards: dict[str, dict] = {}
        self._card_size: dict[str, tk.StringVar] = {c: tk.StringVar(value=" ") for c in PROFILE_ORDER}
        self._build()
        self.profile_var.trace_add("write", lambda *_: (self._sync_cards(), self._sync_action()))
        self.new_var.trace_add("write", lambda *_: self._sync_action())
        self.update_var.trace_add("write", lambda *_: self._sync_action())
        self._sync_cards()
        self._sync_action()

    # ------------------------------------------------------------------ #
    # Aufbau
    # ------------------------------------------------------------------ #
    def _build(self) -> None:
        outer = tk.Frame(self.root, bg=BG, padx=26, pady=20)
        outer.pack(fill="both", expand=True)

        head = tk.Frame(outer, bg=BG)
        head.pack(fill="x")
        tk.Label(head, text="SessionDelta", bg=BG, fg=TEXT, font=FONT_H1).pack(side="left")
        tk.Label(head, text=f"  {VERSION}", bg=BG, fg=TEXT_FAINT, font=FONT_SMALL).pack(side="left")
        tk.Label(head, text="nur der Zuwachs zweier Sitzungsexporte", bg=BG, fg=TEXT_DIM,
                 font=FONT_SMALL).pack(side="right")

        files = tk.Frame(outer, bg=BG)
        files.pack(fill="x", pady=(18, 0))
        files.columnconfigure(1, weight=1)
        for row, (caption, var, picker) in enumerate((
                ("Basis-Export", self.baseline_var, self.pick_baseline),
                ("Neuer Export", self.new_var, self.pick_new))):
            tk.Label(files, text=caption, bg=BG, fg=TEXT_DIM, font=FONT_SMALL,
                     width=13, anchor="w").grid(row=row, column=0, sticky="w", pady=4)
            entry = tk.Entry(files, textvariable=var, font=FONT_MONO, bg=FIELD, fg=TEXT,
                             insertbackground=ACCENT, relief="flat", bd=0,
                             highlightthickness=1, highlightbackground=BORDER,
                             highlightcolor=ACCENT_DARK)
            entry.grid(row=row, column=1, sticky="ew", padx=(0, 10), ipady=7)
            entry.bind("<FocusIn>", lambda _e, w=entry: w.configure(highlightbackground=ACCENT))
            entry.bind("<FocusOut>", lambda _e, w=entry: w.configure(highlightbackground=BORDER))
            _button(files, "Wählen", picker).grid(row=row, column=2, sticky="e")

        tk.Label(outer, text="Ausgabe", bg=BG, fg=TEXT_DIM,
                 font=FONT_SMALL).pack(anchor="w", pady=(20, 6))
        cards = tk.Frame(outer, bg=BG)
        cards.pack(fill="x")
        for index, code in enumerate(PROFILE_ORDER):
            cards.columnconfigure(index, weight=1, uniform="card")
            self._cards[code] = self._make_card(cards, code)
            self._cards[code]["frame"].grid(row=0, column=index, sticky="ew",
                                            padx=(0 if index == 0 else 8, 0))

        stats = tk.Frame(outer, bg=BG)
        stats.pack(fill="x", pady=(18, 0))
        self._stat_labels: dict[str, tk.Label] = {}
        for index, (key, caption, colour) in enumerate((
                ("added", "neu", ACCENT), ("changed", "geändert", WARN),
                ("removed", "entfernt", ERR), ("total", "gesamt", TEXT_DIM))):
            stats.columnconfigure(index, weight=1, uniform="stat")
            box = tk.Frame(stats, bg=SURFACE, highlightthickness=1,
                           highlightbackground=BORDER, padx=14, pady=10)
            box.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 8, 0))
            number = tk.Label(box, textvariable=self.stat_vars[key], bg=SURFACE, fg=colour,
                              font=FONT_BIG, anchor="w")
            number.pack(fill="x")
            self._stat_labels[key] = number
            tk.Label(box, text=caption, bg=SURFACE, fg=TEXT_DIM, font=FONT,
                     anchor="w").pack(fill="x")

        tk.Label(outer, textvariable=self.info_var, bg=BG, fg=TEXT_DIM, font=FONT_SMALL,
                 anchor="w", justify="left", wraplength=990).pack(fill="x", pady=(14, 8))

        panel = tk.Frame(outer, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        panel.pack(fill="both", expand=True)
        self.preview_text = tk.Text(panel, wrap="word", bg=SURFACE, fg=TEXT, font=FONT_MONO,
                                    relief="flat", bd=0, padx=16, pady=12, insertwidth=0,
                                    height=8, spacing1=3, spacing3=4, selectbackground=ELEV,
                                    highlightthickness=0)
        scroll = ttk.Scrollbar(panel, orient="vertical", command=self.preview_text.yview,
                               style="Dark.Vertical.TScrollbar")
        self.preview_text.configure(yscrollcommand=scroll.set)
        self.preview_text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        for tag, colour in (("dim", TEXT_DIM), ("faint", TEXT_FAINT), ("warn", WARN),
                            ("error", ERR), ("ok", ACCENT), ("head", TEXT)):
            self.preview_text.tag_configure(tag, foreground=colour)
        self.preview_text.configure(state="disabled")

        actions = tk.Frame(outer, bg=BG)
        actions.pack(fill="x", pady=(16, 0))
        tk.Checkbutton(
            actions, text="Basis aktualisieren (mit versionierter Sicherung)",
            variable=self.update_var, bg=BG, fg=TEXT, activebackground=BG, activeforeground=TEXT,
            selectcolor=ELEV, font=FONT_SMALL, bd=0, highlightthickness=0, cursor="hand2",
        ).pack(side="left")
        self.run_button = _button(actions, "", self.execute, primary=True)
        self.run_button.pack(side="right")
        self.preview_button = _button(actions, "Vorschau", self.preview)
        self.preview_button.pack(side="right", padx=(0, 10))
        self.open_button = _button(actions, "Ordner", self.open_folder)
        self.open_button.pack(side="right", padx=(0, 10))
        self.open_button.configure(state="disabled")

        tk.Label(outer, textvariable=self.status_var, bg=BG, fg=TEXT_FAINT, font=FONT_TINY,
                 anchor="w").pack(fill="x", pady=(10, 0))

    def _make_card(self, parent, code: str) -> dict:
        frame = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER,
                         cursor="hand2")
        bar = tk.Frame(frame, width=3, bg=CARD)
        bar.pack(side="left", fill="y")
        inner = tk.Frame(frame, bg=CARD, padx=15, pady=13)
        inner.pack(side="left", fill="both", expand=True)
        title, text = PROFILE_TEXT[code]
        title_label = tk.Label(inner, text=title, bg=CARD, fg=TEXT, font=FONT_H2, anchor="w")
        title_label.pack(fill="x")
        desc = tk.Label(inner, text=text, bg=CARD, fg=TEXT_DIM, font=FONT_SMALL,
                        anchor="w", justify="left")
        desc.pack(fill="x", pady=(4, 0))
        size_label = tk.Label(inner, textvariable=self._card_size[code], bg=CARD,
                              fg=TEXT_FAINT, font=FONT_SMALL, anchor="w")
        size_label.pack(fill="x", pady=(6, 0))
        widgets = (frame, bar, inner, title_label, desc, size_label)
        for widget in widgets:
            widget.bind("<Button-1>", lambda _e, c=code: self.select_profile(c))
            widget.bind("<Enter>", lambda _e, c=code: self._hover(c, True))
            widget.bind("<Leave>", lambda _e, c=code: self._hover(c, False))
        return {"widgets": widgets, "frame": frame, "bar": bar,
                "title": title_label, "desc": desc, "size": size_label}

    def _paint(self, code: str, bg: str, border: str, title_fg: str, bar_bg: str) -> None:
        card = self._cards[code]
        for widget in card["widgets"]:
            widget.configure(bg=bg)
        card["frame"].configure(highlightbackground=border)
        card["title"].configure(fg=title_fg)
        card["bar"].configure(bg=bar_bg)

    def _hover(self, code: str, inside: bool) -> None:
        if code == self.profile_var.get():
            return
        self._paint(code, HOVER if inside else CARD, BORDER, TEXT, CARD)

    def _sync_cards(self) -> None:
        for code in self._cards:
            if code == self.profile_var.get():
                self._paint(code, "#242B33", ACCENT, ACCENT_SOFT, ACCENT)
            else:
                self._paint(code, CARD, BORDER, TEXT, CARD)

    def _sync_action(self) -> None:
        if not self.new_var.get().strip():
            self.run_button.configure(text=f"Export kürzen (Profil {self.profile_var.get()})")
        elif self.update_var.get():
            self.run_button.configure(text="Delta erzeugen und Basis aktualisieren")
        else:
            self.run_button.configure(text="Delta erzeugen (Basis unverändert)")

    def select_profile(self, code: str) -> None:
        if code in PROFILES:
            self.profile_var.set(code)

    # ------------------------------------------------------------------ #
    # Rendern
    # ------------------------------------------------------------------ #
    def _render(self, lines: list[tuple[str, str]]) -> None:
        self.last_render = "\n".join(text for text, _ in lines)
        self.preview_text.configure(state="normal")
        self.preview_text.delete("1.0", "end")
        for text, tag in lines:
            self.preview_text.insert("end", text + "\n", tag)
        self.preview_text.configure(state="disabled")

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)
        self.root.update_idletasks()

    def _reset_stats(self) -> None:
        for var in self.stat_vars.values():
            var.set("-")
        for key, label in self._stat_labels.items():
            label.configure(fg=TEXT_DIM if key == "total" else TEXT_FAINT)
        for code in PROFILE_ORDER:
            self._card_size[code].set(" ")
        self.info_var.set("Noch nichts berechnet.")

    # ------------------------------------------------------------------ #
    # Auswahl
    # ------------------------------------------------------------------ #
    def pick_baseline(self) -> None:
        path = filedialog.askopenfilename(title="Basis-Export waehlen",
                                          filetypes=[("JSON", "*.json"), ("Alle Dateien", "*.*")])
        if path:
            self.baseline_var.set(path)
            self._reset_stats()

    def pick_new(self) -> None:
        path = filedialog.askopenfilename(title="Neuen Export waehlen",
                                          filetypes=[("JSON", "*.json"), ("Alle Dateien", "*.*")])
        if path:
            self.new_var.set(path)
            self._reset_stats()

    def _options(self) -> Options:
        return Options(profile=self.profile_var.get(), update_baseline=self.update_var.get(),
                       first_run=self.first_run_var.get())

    # ------------------------------------------------------------------ #
    # Vorschau
    # ------------------------------------------------------------------ #
    def preview(self):
        baseline = self.baseline_var.get().strip().strip('"')
        new = self.new_var.get().strip().strip('"')
        if baseline and not new:
            return self._preview_shrink(Path(baseline))
        if not baseline or not new:
            self._render([("Bitte Basis-Export und neuen Export wählen.", "warn")])
            self._set_status("Dateien fehlen.")
            return None
        self._set_status("Analysiere ...")
        try:
            plan = analyze(Path(baseline), Path(new), self._options())
        except SessionDeltaError as exc:
            self.plan = None
            self._reset_stats()
            self._render([("Analyse nicht möglich", "error"), ("", "dim"), (str(exc), "dim")])
            self._set_status("Analyse fehlgeschlagen.")
            self.open_button.configure(state="disabled")
            return None
        self.plan = plan
        self._apply_stats(plan)
        self._render(self._details(plan))
        self._set_status("Vorschau berechnet." if not plan.nothing_to_do
                         else "Keine Änderung – nichts zu schreiben.")
        return plan

    def _apply_stats(self, plan) -> None:
        counts = plan.counts
        self.stat_vars["added"].set(str(counts["added"]))
        self.stat_vars["changed"].set(str(counts["changed"]))
        self.stat_vars["removed"].set(str(counts["removed"]))
        self.stat_vars["total"].set(str(len(plan.new_msgs)))
        self._stat_labels["added"].configure(fg=ACCENT if counts["added"] else TEXT_FAINT)
        self._stat_labels["changed"].configure(fg=WARN if counts["changed"] else TEXT_FAINT)
        self._stat_labels["removed"].configure(fg=ERR if counts["removed"] else TEXT_FAINT)
        for code in PROFILE_ORDER:
            self._card_size[code].set(f"{_num(plan.sizes.get(code, 0))} B")
        title = plan.new_doc.get("title") or plan.new_doc.get("session_id") or "unbekannte Sitzung"
        carried = ("" if counts["included"] == counts["added"]
                   else f"  ·  übertragen {counts['included']}")
        self.info_var.set(
            f"{title}  ·  {len(plan.old_msgs)} → {len(plan.new_msgs)} Nachrichten  ·  "
            f"Profil {plan.profile}{carried}"
        )

    def _details(self, plan) -> list[tuple[str, str]]:
        if plan.nothing_to_do:
            return [("Keine Änderung.", "ok"),
                    ("Basis und Export sind identisch – es wird nichts geschrieben.", "dim")]

        lines: list[tuple[str, str]] = [("Delta", "head"), (f"  {plan.delta_path}", "dim")]
        if plan.update_baseline and plan.can_update_baseline:
            lines.append(("  Basis wird ersetzt, Sicherung:", "ok"))
            lines.append((f"  {plan.backup_path.name if plan.backup_path else '-'}", "dim"))
        elif plan.blocked_reason:
            lines.append(("  BASIS BLEIBT UNVERÄNDERT", "warn"))
            lines.append((f"  {plan.blocked_reason}", "dim"))
        else:
            lines.append(("  Basis bleibt unverändert (Option aus).", "dim"))

        if plan.warnings:
            lines += [("", "dim"), ("Hinweise", "head")]
            lines += [(f"  · {warning}", "warn") for warning in plan.warnings]

        if plan.comparison.added:
            lines += [("", "dim"), ("Erste neue Nachrichten", "head")]
            for message in plan.comparison.added[:3]:
                role = message.get("role", "?")
                text = message.get("content")
                if isinstance(text, list):
                    text = " ".join(block.get("text", "") for block in text
                                    if isinstance(block, dict))
                text = (text or "").strip().replace("\n", " ")
                lines.append((f"  {role}: {text[:150]}{' ...' if len(text) > 150 else ''}", "dim"))
        return lines

    # ------------------------------------------------------------------ #
    # Einzel-Export kuerzen (zweites Feld leer)
    # ------------------------------------------------------------------ #
    def _preview_shrink(self, source: Path):
        profile = self.profile_var.get()
        if profile not in SHRINK_PROFILES:
            self.plan = None
            self.shrink_obj = None
            self._reset_stats()
            self._render([("Profil Full kürzt nichts.", "warn"),
                          ("Zum Kürzen eines einzelnen Exports audit oder compact wählen.", "dim")])
            self._set_status("Profil passt nicht zum Kürzen.")
            return None
        self._set_status("Analysiere Einzel-Export ...")
        try:
            sp = shrink_plan(source, profile)
        except SessionDeltaError as exc:
            self.plan = None
            self.shrink_obj = None
            self._reset_stats()
            self._render([("Kürzen nicht möglich", "error"), ("", "dim"), (str(exc), "dim")])
            self._set_status("Kürzen nicht möglich.")
            self.open_button.configure(state="disabled")
            return None
        self.plan = None
        self.shrink_obj = sp
        self._apply_shrink_stats(sp)
        self._render(self._shrink_details(sp))
        self._set_status("Vorschau berechnet (Einzel-Export).")
        return sp

    def _apply_shrink_stats(self, sp) -> None:
        self.stat_vars["added"].set(str(sp.messages_after))
        self.stat_vars["changed"].set("-")
        self.stat_vars["removed"].set(str(sp.dropped_messages))
        self.stat_vars["total"].set(str(sp.messages_before))
        self._stat_labels["added"].configure(fg=ACCENT)
        self._stat_labels["changed"].configure(fg=TEXT_FAINT)
        self._stat_labels["removed"].configure(fg=ERR if sp.dropped_messages else TEXT_FAINT)
        for code in PROFILE_ORDER:
            self._card_size[code].set(f"{_num(sp.sizes.get(code, 0))} B")
        title = sp.out_doc.get("title") or sp.out_doc.get("session_id") or "unbekannte Sitzung"
        self.info_var.set(
            f"{title}  ·  Einzel-Export {sp.messages_before} → {sp.messages_after} Nachrichten  ·  "
            f"Profil {sp.profile}")

    def _shrink_details(self, sp) -> list[tuple[str, str]]:
        return [
            ("Einzel-Export kürzen (kein Vergleich)", "head"),
            ("", "dim"),
            (f"Quelle   {sp.source_path}", "dim"),
            (f"Profil   {sp.profile}", "dim"),
            ("", "dim"),
            (f"{sp.messages_before} → {sp.messages_after} Nachrichten   "
             f"{_num(sp.source_size)} B → {_num(len(sp.out_bytes))} B", "head"),
            ("Das Original bleibt unverändert.", "dim"),
            ("", "dim"),
            (f"WARNUNG  {SHRINK_WARNING}", "warn"),
        ]

    def _confirm_shrink(self, sp) -> bool:
        detail = (f"Quelle   {self._short_path(sp.source_path)}\n"
                  f"Profil   {sp.profile}\n"
                  f"Nachrichten {sp.messages_before} → {sp.messages_after}\n"
                  f"Ordner   {self._short_path(sp.source_path.parent, keep=1)}")
        return _Dialog(
            self.root, "Einzel-Export kürzen?",
            f"{SHRINK_WARNING}\nDas Original bleibt unverändert und wird nicht ersetzt.",
            detail=detail, confirm="Export kürzen", cancel="Abbrechen",
            kind="warning").result

    def _execute_shrink(self, source: Path, confirm: bool = True):
        profile = self.profile_var.get()
        self._set_status("Kürze Einzel-Export ...")
        try:
            sp = shrink_plan(source, profile)
        except SessionDeltaError as exc:
            self._render([("Kürzen nicht möglich", "error"), ("", "dim"), (str(exc), "dim")])
            self._alert("Kürzen nicht möglich", str(exc))
            self._set_status("Kürzen nicht möglich.")
            return None
        self.plan = None
        self.shrink_obj = sp
        self._apply_shrink_stats(sp)
        if confirm and not self._confirm_shrink(sp):
            self._render(self._shrink_details(sp) + [("", "dim"),
                                                     ("Abgebrochen - nichts geschrieben.", "warn")])
            self._set_status("Abgebrochen.")
            return None
        try:
            result = shrink_apply(sp)
        except SessionDeltaError as exc:
            self._render([("Schreiben fehlgeschlagen", "error"), ("", "dim"), (str(exc), "dim")])
            self._alert("Schreiben fehlgeschlagen", str(exc))
            self._set_status("Fehlgeschlagen.")
            return None
        self.result = result
        self._render(self._shrink_result_lines(result))
        self._set_status(f"Fertig: {sp.messages_after} Nachrichten (Profil {sp.profile}).")
        self.open_button.configure(state="normal")
        return result

    def _shrink_result_lines(self, result) -> list[tuple[str, str]]:
        sp = result.plan
        lines = [("Fertig - Einzel-Export gekürzt.", "ok"), ("", "dim"),
                 (f"Export   {result.out_path}", "dim"),
                 (f"Profil   {sp.profile}   verifiziert: {', '.join(result.verified) or '-'}", "dim"),
                 ("", "dim"),
                 (f"{sp.messages_before} → {sp.messages_after} Nachrichten   "
                  f"{_num(sp.source_size)} B → {_num(len(sp.out_bytes))} B", "head"),
                 ("Original unverändert.", "ok"),
                 ("· " + SHRINK_WARNING, "warn")]
        if result.reused:
            lines.append(("Vorhandener gekürzter Export wiederverwendet, nichts überschrieben.", "dim"))
        return lines

    # ------------------------------------------------------------------ #
    # Ausfuehren
    # ------------------------------------------------------------------ #
    @staticmethod
    def _short_path(path: Path, keep: int = 2) -> str:
        parts = path.parts
        if len(parts) <= keep + 1:
            return str(path)
        return "…\\" + "\\".join(parts[-keep:])

    def _confirm_baseline(self, plan) -> bool:
        detail = (f"Basis     {self._short_path(plan.baseline_path)}\n"
                  f"Sicherung {plan.backup_path.name if plan.backup_path else '-'}\n"
                  f"Delta     {plan.delta_path.name if plan.delta_path else '-'}")
        return _Dialog(
            self.root, "Basisdatei ersetzen?",
            f"Die Basis wird durch den neuen Export ersetzt "
            f"({len(plan.old_msgs)} → {len(plan.new_msgs)} Nachrichten). "
            f"Vorher entsteht eine versionierte Sicherung.",
            detail=detail, confirm="Basis ersetzen", cancel="Abbrechen",
            kind="warning").result

    def _alert(self, title: str, text: str, kind: str = "error") -> None:
        _Dialog(self.root, title, text, confirm="Schließen", kind=kind)

    def execute(self, confirm: bool = True):
        baseline = self.baseline_var.get().strip().strip('"')
        new = self.new_var.get().strip().strip('"')
        if baseline and not new:
            return self._execute_shrink(Path(baseline), confirm)
        if not baseline or not new:
            self._render([("Bitte Basis-Export und neuen Export wählen.", "warn")])
            return None
        self._set_status("Prüfe ...")
        try:
            plan = analyze(Path(baseline), Path(new), self._options())
        except SessionDeltaError as exc:
            self._render([("Analyse nicht möglich", "error"), ("", "dim"), (str(exc), "dim")])
            self._alert("Analyse nicht möglich", str(exc))
            return None
        self.plan = plan
        self._apply_stats(plan)

        if plan.nothing_to_do:
            self._render(self._details(plan))
            self._set_status("Keine Änderung.")
            return None

        if plan.update_baseline and plan.can_update_baseline and confirm:
            if not self._confirm_baseline(plan):
                self._render(self._details(plan) + [("", "dim"),
                                                    ("Abgebrochen - nichts geschrieben.", "warn")])
                self._set_status("Abgebrochen.")
                return None

        self._set_status("Schreibe Delta und verifiziere ...")
        try:
            result = apply(plan)
        except SessionDeltaError as exc:
            self._render([("Schreiben fehlgeschlagen", "error"), ("", "dim"), (str(exc), "dim")])
            self._alert("Schreiben fehlgeschlagen", str(exc))
            self._set_status("Fehlgeschlagen.")
            return None

        self.result = result
        self._render(self._result_lines(result))
        self._set_status(f"Fertig: {result.counts['added']} neu, Basis "
                         f"{'aktualisiert' if result.baseline_updated else 'unveraendert'}.")
        self.open_button.configure(state="normal")
        return result

    def _result_lines(self, result) -> list[tuple[str, str]]:
        plan = result.plan
        counts = result.counts
        lines = [("Fertig.", "ok"), ("", "dim"),
                 (f"Delta    {result.delta_path}", "dim"),
                 (f"Profil   {plan.profile}   verifiziert: {', '.join(result.verified) or '-'}", "dim"),
                 ("", "dim"),
                 (f"Neu {counts['added']}   geändert {counts['changed']}   "
                  f"entfernt {counts['removed']}   im Delta {counts['included']}", "head")]
        if result.baseline_updated:
            lines.append((f"Basis ersetzt, Sicherung "
                          f"{result.backup_path.name if result.backup_path else '-'}", "ok"))
        elif result.blocked_reason:
            lines += [("Basis NICHT ersetzt", "warn"), (result.blocked_reason, "dim")]
        else:
            lines.append(("Basis unverändert (Option aus).", "dim"))
        if result.reused_delta:
            lines.append(("Vorhandenes Delta wiederverwendet, nichts überschrieben.", "dim"))
        lines += [(f"· {warning}", "warn") for warning in plan.warnings]
        return lines

    def open_folder(self) -> None:
        target = None
        out = getattr(self.result, "out_path", None) if self.result is not None else None
        if out:
            target = out.parent
        elif self.result and self.result.delta_path:
            target = self.result.delta_path.parent
        elif self.plan and self.plan.delta_path:
            target = self.plan.delta_path.parent
        if target:
            os.startfile(str(target))  # noqa: S606 - Windows-Explorer


# --------------------------------------------------------------------------- #
def _style_scrollbar(root) -> None:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("Dark.Vertical.TScrollbar", width=13, arrowsize=13,
                    background="#3A424C", troughcolor=SURFACE, bordercolor=SURFACE,
                    arrowcolor=TEXT_DIM, darkcolor="#3A424C", lightcolor="#3A424C")
    style.map("Dark.Vertical.TScrollbar", background=[("active", "#4A535E")])


def main() -> int:
    try:
        from ctypes import windll

        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001 - reine Kosmetik
        pass
    root = tk.Tk()
    _style_scrollbar(root)
    app = SessionDeltaApp(root)
    if len(sys.argv) >= 3:
        app.baseline_var.set(sys.argv[1])
        app.new_var.set(sys.argv[2])
        app.preview()
    elif len(sys.argv) == 2:
        app.baseline_var.set(sys.argv[1])
        app.preview()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
